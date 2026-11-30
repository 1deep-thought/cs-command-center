"""Discovery sessions: the rules, with an in-memory repo."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api._lib.discovery import (
    DEFAULT_MINUTES,
    SESSION_MINUTES,
    STEP_KEYS,
    SessionCreate,
    SessionPatch,
    create_session,
    list_item,
    patch_session,
    read_board,
    remove_session,
)
from api._lib.discovery_sql import build_update

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
STAFF = "dana@delphina.example"


def is_staff(email):
    return email.endswith("@delphina.example")


class FakeDiscovery:
    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.writes = 0
        self.lose_race = False  # someone else saves between our read and our write
        self.lose_next = 0  # ...for this many writes only

    def list_sessions(self):
        return [dict(r) for r in self.rows.values()]

    def get_session(self, session_id):
        row = self.rows.get(session_id)
        return dict(row) if row else None

    def insert_session(self, row):
        if row["session_id"] in self.rows:
            return
        self.writes += 1
        actor = row["actor"]
        self.rows[row["session_id"]] = {
            **{k: v for k, v in row.items() if k != "actor"}, "scheduled_at": None, "held_at": None, "note_count": 0,
            "use_case_count": 0, "version": 1, "last_save_id": row["session_id"], "created_by": actor, "created_at": NOW,
            "updated_by": actor, "updated_at": NOW,
        }

    def update_session(self, session_id, *, base_version, op_id, actor, columns, board):
        row = self.rows.get(session_id)
        if (self.lose_race or self.lose_next > 0) and row:
            row["version"] += 1
            self.lose_next = max(0, self.lose_next - 1)
        if not row or row["version"] != base_version:
            return
        self.writes += 1
        row.update(columns, version=base_version + 1, last_save_id=op_id, updated_by=actor)
        if board is not None:
            row["board"] = board

    def remove_session(self, session_id, *, base_version, op_id, actor):
        row = self.rows.get(session_id)
        if row and row["version"] == base_version:
            del self.rows[session_id]

    # -- the live run
    def live(self, session_id):
        row = self.get_session(session_id)
        if row is None:
            return None
        notes = [dict(n) for n in getattr(self, "notes", []) if n["session_id"] == session_id and not n.get("deleted")]
        return {**row, "notes": notes, "server_time": NOW}

    def participant_sessions(self, email):
        return [dict(r) for r in self.rows.values() if any(p["email"] == email for p in (r["board"] or {}).get("participants", []))]

    def add_note(self, *, session_id, note_id, step, body, email, name, kind):
        notes = self.__dict__.setdefault("notes", [])
        if self.rows.get(session_id, {}).get("status") != "running" or any(n["note_id"] == note_id for n in notes):
            return
        notes.append({"session_id": session_id, "note_id": note_id, "hat": step, "body": body, "author_email": email,
                      "author_name": name, "author_kind": kind, "created_at": NOW})

    def remove_note(self, *, session_id, note_id, email, own_only):
        for n in getattr(self, "notes", []):
            if n["session_id"] == session_id and n["note_id"] == note_id and (not own_only or n["author_email"] == email):
                n["deleted"] = True


def made(repo=None, **fields):
    repo = repo or FakeDiscovery()
    body = SessionCreate(**{"title": "Claims discovery", "account_id": "acct_1", "company_name": "Cedar Ridge Health", **fields})
    return repo, create_session(repo, body, STAFF, prospect_of=lambda pov_id: "Larkspur Logistics" if pov_id == "p1" else None)


def patch(repo, session, **fields):
    body = SessionPatch(base_version=session.version, op_id=uuid4(), **fields)
    return patch_session(repo, session.session_id, body, STAFF, is_staff=is_staff)


def test_the_default_minutes_fill_the_30_minute_session():
    assert sum(DEFAULT_MINUTES.values()) == SESSION_MINUTES and list(DEFAULT_MINUTES) == list(STEP_KEYS)
    assert STEP_KEYS == ("intro", "blue_open", "white", "green", "red", "yellow", "black", "blue_close")


def test_a_session_links_to_a_customer_account_or_to_a_pov_never_both_or_neither():
    for bad in (
        {"title": "x"},
        {"title": "x", "account_id": "a", "company_name": "A", "pov_id": "p1"},
        {"title": "x", "account_id": "a"},  # the account's name is needed
        {"title": "x", "pov_id": "p1", "company_name": "Typed in"},  # a prospect's name comes from its PoV
        {"title": "x", "account_id": "a b", "company_name": "A"},
        {"title": "", "pov_id": "p1"},
        {"title": "x", "pov_id": "p1", "status": "done"},
    ):
        with pytest.raises(ValidationError):
            SessionCreate(**bad)


def test_create_takes_the_company_from_the_account_or_the_pov():
    repo, r = made()
    s = r.session
    assert (r.kind, s.company_name, s.account_id, s.pov_id, s.status, s.facilitator_email) == (
        "applied", "Cedar Ridge Health", "acct_1", None, "planned", STAFF)
    assert s.participants == [] and s.minutes == DEFAULT_MINUTES and s.version == 1
    _, p = made(account_id=None, company_name=None, pov_id="p1")
    assert (p.session.company_name, p.session.pov_id, p.session.account_id) == ("Larkspur Logistics", "p1", None)
    repo2, missing = made(account_id=None, company_name=None, pov_id="nope")
    assert (missing.kind, missing.code) == ("invalid", "pov_not_found") and repo2.writes == 0


def test_a_retried_create_returns_the_session_already_made():
    repo = FakeDiscovery()
    op = uuid4()
    _, first = made(repo, op_id=op)
    _, again = made(repo, op_id=op, title="Typed again")
    assert again.session.session_id == first.session.session_id == str(op) and again.session.title == "Claims discovery"
    assert repo.writes == 1


def test_patch_changes_only_what_was_sent():
    repo, r = made()
    out = patch(repo, r.session, title="Claims reporting discovery", framing_question="Where does reporting cost us most?")
    assert (out.kind, out.session.title, out.session.framing_question, out.session.version) == (
        "applied", "Claims reporting discovery", "Where does reporting cost us most?", 2)
    cleared = patch(repo, out.session, framing_question=None)
    assert cleared.session.framing_question is None and cleared.session.title == "Claims reporting discovery"
    for bad in ({}, {"title": None}, {"participants": None}, {"minutes": None}, {"status": "done"}, {"account_id": "acct_2"},
                {"scheduled_at": datetime(2026, 12, 1)}):
        with pytest.raises(ValidationError):
            SessionPatch(base_version=1, op_id=uuid4(), **bad)


def test_participants_are_customer_people_listed_once_ten_at_most():
    repo, r = made()
    people = [{"email": " Priya@Acme.example ", "name": "Priya Rao"}, {"email": "sam@acme.example", "name": "Sam Lee"}]
    out = patch(repo, r.session, participants=people)
    assert [p.email for p in out.session.participants] == ["priya@acme.example", "sam@acme.example"]
    assert list_item(repo.get_session(out.session.session_id)).participant_count == 2
    staff = patch(repo, out.session, participants=[*people, {"email": "eve@delphina.example", "name": "Eve"}])
    assert (staff.kind, staff.code) == ("invalid", "participant_is_staff")
    for bad in ([people[0], people[0]], [{"email": "nope", "name": "N"}], [{"email": "a@b.example"}],
                [{"email": f"p{i}@acme.example", "name": "P"} for i in range(11)]):
        with pytest.raises(ValidationError):
            SessionPatch(base_version=1, op_id=uuid4(), participants=bad)
    # No way to check an address: refuse new people, but removing someone still works.
    body = SessionPatch(base_version=out.session.version, op_id=uuid4(), participants=[*people, {"email": "new@acme.example", "name": "New"}])
    assert patch_session(repo, out.session.session_id, body, STAFF, is_staff=None).code == "cannot_check_staff"
    body = SessionPatch(base_version=out.session.version, op_id=uuid4(), participants=people[:1])
    assert patch_session(repo, out.session.session_id, body, STAFF, is_staff=None).kind == "applied"


def test_minutes_name_every_step_and_the_facilitator_is_staff():
    repo, r = made()
    out = patch(repo, r.session, minutes={**DEFAULT_MINUTES, "green": 9, "white": 3})
    assert out.session.minutes["green"] == 9 and list(out.session.minutes) == list(STEP_KEYS)
    for bad in ({"green": 7}, {**DEFAULT_MINUTES, "purple": 2}, {**DEFAULT_MINUTES, "green": 0}, {**DEFAULT_MINUTES, "green": 21}):
        with pytest.raises(ValidationError):
            SessionPatch(base_version=1, op_id=uuid4(), minutes=bad)
    assert patch(repo, out.session, facilitator_email="Eve@delphina.example").session.facilitator_email == "eve@delphina.example"
    latest = repo.get_session(out.session.session_id)
    body = SessionPatch(base_version=latest["version"], op_id=uuid4(), facilitator_email="priya@acme.example")
    assert patch_session(repo, latest["session_id"], body, STAFF, is_staff=is_staff).code == "facilitator_not_staff"

    def broken(email):
        raise TimeoutError("lookup failed")

    assert patch_session(repo, latest["session_id"], body, STAFF, is_staff=broken).code == "cannot_check_staff"
    new = SessionPatch(base_version=latest["version"], op_id=uuid4(), participants=[{"email": "new@acme.example", "name": "New"}])
    assert patch_session(repo, latest["session_id"], new, STAFF, is_staff=broken).code == "cannot_check_staff"


def test_long_account_ids_and_company_names_are_accepted():
    body = SessionCreate(title="x", account_id="acct_" + "a" * 64, company_name="C" * 200)
    assert len(body.account_id) == 69
    with pytest.raises(ValidationError):
        SessionCreate(title="x", account_id="acct_" + "a" * 80, company_name="C")


def test_a_stale_save_is_a_conflict_and_a_retry_is_not_applied_twice():
    repo, r = made()
    body = SessionPatch(base_version=1, op_id=uuid4(), title="Mine")
    first = patch_session(repo, r.session.session_id, body, STAFF, is_staff=is_staff)
    again = patch_session(repo, r.session.session_id, body, STAFF, is_staff=is_staff)  # the same request, retried
    assert (first.kind, again.kind, again.session.version, repo.writes) == ("applied", "applied", 2, 2)
    stale = patch_session(repo, r.session.session_id, SessionPatch(base_version=1, op_id=uuid4(), title="Theirs"), STAFF, is_staff=is_staff)
    assert (stale.kind, stale.session.title) == ("conflict", "Mine")
    repo.lose_race = True
    raced = patch(repo, again.session, title="Late")
    assert raced.kind == "conflict" and raced.session.title == "Mine"
    assert patch_session(repo, "nope", body, STAFF, is_staff=is_staff).kind == "not_found"


def test_remove_is_versioned_and_safe_to_repeat():
    repo, r = made()
    sid = r.session.session_id
    assert remove_session(repo, sid, base_version=9, op_id=uuid4(), actor=STAFF).kind == "conflict"
    assert remove_session(repo, sid, base_version=1, op_id=uuid4(), actor=STAFF).kind == "applied" and repo.rows == {}
    assert remove_session(repo, sid, base_version=1, op_id=uuid4(), actor=STAFF).kind == "applied"


def test_a_damaged_board_falls_back_to_defaults():
    for raw in (None, "text", {"participants": "x"}, {"participants": [{"email": "bad"}], "minutes": {"green": "many"}}):
        board = read_board(raw)
        assert board["participants"] == [] and board["minutes"] == DEFAULT_MINUTES
    kept = read_board({"participants": [{"email": "a@b.example", "name": "A"}], "hat": "white", "minutes": DEFAULT_MINUTES})
    assert kept["hat"] == "white" and kept["participants"] == [{"email": "a@b.example", "name": "A"}]  # later slices' keys survive


def test_update_sql_is_versioned_and_takes_column_names_from_code_only():
    sql = build_update("p.d.s", {"title": "x"}, with_board=True)
    assert "title = @v_title" in sql and "board = PARSE_JSON(@board)" in sql
    assert "version = @base_version" in sql and "version = version + 1" in sql and "last_save_id = @op_id" in sql
    assert "board" not in build_update("p.d.s", {"title": "x"}, with_board=False)
    with pytest.raises(ValueError):
        build_update("p.d.s", {"title = 'x' --": "y"}, with_board=False)
