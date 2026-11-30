"""Running a discovery session together: who is in the room, the hats, and the points."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api._lib.discovery import STEP_KEYS, SessionPatch, patch_session
from api._lib.discovery_live import ChoiceIn, NoteIn, RatingIn, RunControl, add_note, control, live_view, my_session, seat, set_choice, set_rating
from api._lib.discovery_sql import build_live, build_note_insert, build_note_remove, participant_sql
from tests.test_discovery import STAFF, is_staff, made

T0 = datetime(2026, 12, 1, 17, 0, tzinfo=timezone.utc)
PRIYA = "priya@acme.example"


def room():
    repo, r = made()
    body = SessionPatch(base_version=1, op_id=uuid4(), participants=[{"email": PRIYA, "name": "Priya Rao"}])
    patch_session(repo, r.session.session_id, body, STAFF, is_staff=is_staff)
    return repo, r.session.session_id


def move(repo, sid, action, step=None, at=T0, version=None):
    version = version or repo.get_session(sid)["version"]
    return control(repo, sid, RunControl(base_version=version, op_id=uuid4(), action=action, step=step), STAFF, now=lambda: at)


def test_staff_and_listed_participants_have_a_seat_nobody_else():
    repo, sid = room()
    row = repo.live(sid)
    assert seat(row, "Dana@Delphina.example", True).can_control is True
    p = seat(row, " Priya@Acme.example ", False)
    assert (p.name, p.kind, p.can_control) == ("Priya Rao", "participant", False)
    assert seat(row, "stranger@acme.example", False) is None


def test_the_hats_move_for_everyone_one_step_per_press():
    repo, sid = room()
    assert move(repo, sid, "goto", "white").code == "not_running" and move(repo, sid, "end").code == "not_running"
    assert move(repo, sid, "start").kind == "applied"
    row = repo.live(sid)
    view = live_view(row, seat(row, PRIYA, False))
    assert (view.status, view.step, view.step_started_at) == ("running", "intro", T0) and repo.get_session(sid)["held_at"] == T0
    assert move(repo, sid, "start").code == "already_started"

    # Two people press "Next" at once: the second is told, and the hat moves once.
    version = repo.get_session(sid)["version"]
    later = T0 + timedelta(minutes=3)
    assert move(repo, sid, "goto", "blue_open", at=later, version=version).kind == "applied"
    assert move(repo, sid, "goto", "white", at=later, version=version).kind == "conflict"
    assert live_view(repo.live(sid), seat(repo.live(sid), STAFF, True)).step == "blue_open"

    retry = RunControl(base_version=repo.get_session(sid)["version"], op_id=uuid4(), action="goto", step="white")
    assert control(repo, sid, retry, STAFF, now=lambda: later).kind == "applied"
    assert control(repo, sid, retry, STAFF, now=lambda: later).kind == "applied"  # the same press, sent twice
    assert live_view(repo.live(sid), seat(repo.live(sid), STAFF, True)).step == "white"

    repo.lose_race = True  # a colleague's press lands between our read and our write
    assert move(repo, sid, "goto", "green").kind == "conflict"
    repo.lose_race = False
    assert live_view(repo.live(sid), seat(repo.live(sid), STAFF, True)).step == "white"

    assert move(repo, sid, "end").kind == "applied"
    done = live_view(repo.live(sid), seat(repo.live(sid), PRIYA, False))
    assert (done.status, done.step) == ("done", None)
    assert move(repo, sid, "reopen").kind == "applied" and repo.live(sid)["status"] == "running"
    assert live_view(repo.live(sid), seat(repo.live(sid), STAFF, True)).step == "white"  # carries on where it stopped
    assert control(repo, "nope", retry, STAFF, now=lambda: T0).kind == "not_found"
    for bad in ({"action": "goto"}, {"action": "goto", "step": "purple"}, {"action": "start", "step": "white"}, {"action": "pause"}):
        with pytest.raises(ValidationError):
            RunControl(base_version=1, op_id=uuid4(), **bad)


def note(step, body="Month-end takes 9 days"):
    return NoteIn(note_id=uuid4(), step=step, body=body)


def post(repo, sid, email, body, staff=False):
    row = repo.live(sid)
    return add_note(row, seat(row, email, staff), body, lambda **n: repo.add_note(session_id=sid, **n))


def test_points_go_under_the_hat_everyone_is_on_and_carry_their_author():
    repo, sid = room()
    assert post(repo, sid, PRIYA, note("intro")) == "not_running"
    move(repo, sid, "start")
    move(repo, sid, "goto", "white")
    first = note("white")
    assert post(repo, sid, PRIYA, first) == "applied" and post(repo, sid, PRIYA, first) == "applied"  # a retry adds nothing
    assert post(repo, sid, STAFF, note("white", "Three source systems"), staff=True) == "applied"
    assert post(repo, sid, PRIYA, note("green")) == "wrong_step" and post(repo, sid, PRIYA, note("intro")) == "wrong_step"
    move(repo, sid, "goto", "green")
    assert post(repo, sid, PRIYA, note("white", "Typed as the hat changed")) == "applied"  # one step of grace

    hers = live_view(repo.live(sid), seat(repo.live(sid), PRIYA, False))
    assert [(n.body, n.author_name, n.author_kind, n.mine) for n in hers.notes] == [
        ("Month-end takes 9 days", "Priya Rao", "participant", True),
        ("Three source systems", "dana", "delphina", False),
        ("Typed as the hat changed", "Priya Rao", "participant", True),
    ]
    assert hers.me.can_control is False and hers.participant_names == ["Priya Rao"] and hers.facilitator_name == "dana"
    text = hers.model_dump_json()
    assert PRIYA not in text and STAFF not in text and "email" not in text  # no addresses reach a screen

    twice = repo.live(sid)
    twice["notes"] = [*twice["notes"], dict(twice["notes"][0])]  # the same point stored twice
    assert len(live_view(twice, seat(twice, PRIYA, False)).notes) == 3

    for bad in ({"step": "white", "body": "  "}, {"step": "purple", "body": "x"}, {"step": "white", "body": "x" * 501},
                {"step": "white", "body": "x", "author_email": STAFF}):
        with pytest.raises(ValidationError):
            NoteIn(note_id=uuid4(), **bad)


def test_a_participant_removes_only_their_own_points_staff_any():
    repo, sid = room()
    move(repo, sid, "start")
    mine, theirs = note("intro", "Mine"), note("intro", "Staff's")
    post(repo, sid, PRIYA, mine)
    post(repo, sid, STAFF, theirs, staff=True)
    repo.remove_note(session_id=sid, note_id=str(theirs.note_id), email=PRIYA, own_only=True)
    assert len(repo.live(sid)["notes"]) == 2
    repo.remove_note(session_id=sid, note_id=str(mine.note_id), email=PRIYA, own_only=True)
    repo.remove_note(session_id=sid, note_id=str(theirs.note_id), email=STAFF, own_only=False)
    assert repo.live(sid)["notes"] == []


def test_a_participants_own_list_carries_no_addresses_or_internal_ids():
    repo, sid = room()
    row = my_session(repo.participant_sessions(PRIYA)[0]).model_dump(mode="json")
    assert set(row) == {"session_id", "title", "company_name", "status", "scheduled_at"} and STAFF not in str(row)
    assert repo.participant_sessions("stranger@acme.example") == []


def test_live_sql_guards():
    insert = build_note_insert("p.d.session", "p.d.note")
    assert "s.status = 'running'" in insert and "NOT EXISTS" in insert and "@note_id" in insert and "s.deleted_at IS NULL" in insert
    assert "author_email = @email" in build_note_remove("p.d.note", own_only=True)
    assert "author_email = @email" not in build_note_remove("p.d.note", own_only=False)
    assert "deleted_at IS NULL" in build_note_remove("p.d.note", own_only=False)
    live = build_live("p.d.session", "p.d.note", "session_id")
    assert "deleted_at IS NULL" in live and "CURRENT_TIMESTAMP() AS server_time" in live and "@session_id" in live
    who = participant_sql("p.d.session")
    assert "LOWER(JSON_VALUE(p, '$.email')) = @email" in who and "s.deleted_at IS NULL" in who
    assert set(STEP_KEYS) >= {"white", "green"}


def ideas_room():
    """A running session on the Green hat with two use cases and one fact."""
    repo, sid = room()
    move(repo, sid, "start")
    move(repo, sid, "goto", "white")
    fact = note("white", "Three source systems")
    post(repo, sid, PRIYA, fact)
    move(repo, sid, "goto", "green")
    a, b = note("green", "Self-serve denial breakdown"), note("green", "Weekly lag report")
    post(repo, sid, PRIYA, a)
    post(repo, sid, STAFF, b, staff=True)
    return repo, sid, str(a.note_id), str(b.note_id), str(fact.note_id)


def view_of(repo, sid, email=PRIYA, staff=False):
    row = repo.live(sid)
    return live_view(row, seat(row, email, staff))


def test_use_cases_are_placed_on_the_2x2_and_taken_forward():
    repo, sid, a, b, fact = ideas_room()
    rate = lambda note_id, value, effort: set_rating(repo, sid, note_id, RatingIn(op_id=uuid4(), value=value, effort=effort), STAFF)  # noqa: E731
    assert rate(a, "high", "low") == "applied" and rate(b, "high", None) == "applied"
    assert rate(fact, "high", "low") == "not_an_idea" and rate(str(uuid4()), "high", "low") == "not_an_idea"
    seen = view_of(repo, sid)  # participants see the outcome too
    assert {k: (v.value, v.effort) for k, v in seen.ratings.items()} == {a: ("high", "low"), b: ("high", None)}
    assert rate(b, None, None) == "applied" and set(view_of(repo, sid).ratings) == {a}

    pick = lambda note_id, **kw: set_choice(repo, sid, note_id, ChoiceIn(op_id=uuid4(), **kw), STAFF)  # noqa: E731
    assert pick(a, chosen=True, owner="Priya Rao", next_step="List the payer fields") == "applied"
    assert pick(b, chosen=True) == "applied"
    assert pick(a, chosen=True, owner="Sam Lee", next_step="List the payer fields") == "applied"  # edited in place
    assert [(c.note_id, c.owner) for c in view_of(repo, sid).chosen] == [(a, "Sam Lee"), (b, None)]
    assert pick(b, chosen=False) == "applied" and pick(fact, chosen=True) == "not_an_idea"
    assert [c.note_id for c in view_of(repo, sid).chosen] == [a]

    # The hat and the board live in one row: rating never undoes a hat change, or the reverse.
    move(repo, sid, "goto", "yellow")
    assert view_of(repo, sid).step == "yellow" and set(view_of(repo, sid).ratings) == {a}
    assert rate(b, "low", "high") == "applied" and view_of(repo, sid).step == "yellow"

    # A use case that is removed drops off the matrix and the list.
    repo.remove_note(session_id=sid, note_id=a, email=STAFF, own_only=False)
    after = view_of(repo, sid)
    assert set(after.ratings) == {b} and after.chosen == []
    text = after.model_dump_json()
    assert PRIYA not in text and STAFF not in text


def test_outcome_saves_are_safe_to_retry_and_ride_out_a_colleagues_save():
    repo, sid, a, b, _ = ideas_room()
    body = RatingIn(op_id=uuid4(), value="high", effort="high")
    writes = repo.writes
    assert set_rating(repo, sid, a, body, STAFF) == "applied" and set_rating(repo, sid, a, body, STAFF) == "applied"
    assert repo.writes == writes + 1
    repo.lose_race = True  # every attempt loses to someone else's save
    assert set_rating(repo, sid, b, RatingIn(op_id=uuid4(), value="low", effort="low"), STAFF) == "busy"
    repo.lose_race = False
    repo.lose_next = 1  # the first attempt loses, the second lands; the earlier rating is kept
    assert set_rating(repo, sid, b, RatingIn(op_id=uuid4(), value="low", effort="low"), STAFF) == "applied"
    assert {k: v.value for k, v in view_of(repo, sid).ratings.items()} == {a: "high", b: "low"}
    assert set_rating(repo, "nope", a, body, STAFF) == "not_found"
    planned, r = made()
    assert set_rating(planned, r.session.session_id, a, RatingIn(op_id=uuid4(), value="low", effort="low"), STAFF) == "not_started"
    for bad in ({"value": "medium", "effort": "low"}, {"value": "high"}, {"value": "high", "effort": "low", "note": "x"}):
        with pytest.raises(ValidationError):
            RatingIn(op_id=uuid4(), **bad)
    with pytest.raises(ValidationError):
        ChoiceIn(op_id=uuid4(), chosen=True, owner="x" * 121)


def test_at_most_ten_use_cases_are_taken_forward_and_a_damaged_board_is_ignored():
    repo, sid, a, b, _ = ideas_room()
    # Choices whose use case was removed long ago do not count toward the limit.
    repo.rows[sid]["board"]["chosen"] = [{"note_id": f"old-{i}"} for i in range(10)]
    assert set_choice(repo, sid, a, ChoiceIn(op_id=uuid4(), chosen=True), STAFF) == "applied"
    assert [c["note_id"] for c in repo.rows[sid]["board"]["chosen"]] == [a]
    for _ in range(10):
        post(repo, sid, STAFF, note("green", "Another idea"), staff=True)
    extra = [n["note_id"] for n in repo.live(sid)["notes"] if n["body"] == "Another idea"]
    for note_id in extra[:9]:
        assert set_choice(repo, sid, note_id, ChoiceIn(op_id=uuid4(), chosen=True), STAFF) == "applied"
    assert set_choice(repo, sid, extra[9], ChoiceIn(op_id=uuid4(), chosen=True), STAFF) == "too_many"
    repo.rows[sid]["board"].update(ratings={a: {"value": "huge"}, b: "nonsense", "gone": {"value": "high"}}, chosen="nonsense")
    seen = view_of(repo, sid)
    assert seen.ratings == {} and seen.chosen == []
