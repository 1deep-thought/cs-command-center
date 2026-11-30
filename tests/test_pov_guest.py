"""Prospect users: who is let in, what they are shown, and what they may change."""

from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api._lib.auth_core import AuthError, VendorUserRow, authenticate, authenticate_user
from api._lib.pov_guest import (
    GuestCriterionCreate,
    GuestCriterionPatch,
    GuestPainPointCreate,
    GuestPainPointPatch,
    access_sql,
    guest_plan,
    invite,
    invited_stakeholders,
)
from api._lib.pov_item_service import create_item
from api._lib.pov_item_specs import CRITERION, MILESTONE, PAIN_POINT, STAKEHOLDER
from api._lib.pov_items import CriterionCreate, MilestoneCreate, PainPointCreate, StakeholderCreate
from api._lib.pov_lock_service import get_plan
from tests.test_pov_items import FakeItems

PROSPECT, STAFF = "priya@acme.example", "dana@delphina.example"
PART_OF = {"pain_point": "pain_points", "stakeholder": "stakeholders", "criterion": "criteria", "milestone": "milestones"}


class FakeGuest(FakeItems):
    """FakeItems plus what the plan read and the guest routes need."""

    def plan_parts(self, pov_id):
        parts = {name: [] for name in PART_OF.values()}
        for (kind, _), row in self.items.items():
            parts[PART_OF[kind]].append(row)
        return {**parts, "links": [], "sponsor_agreed_seq": None, "members": list(self.members), "votes": list(getattr(self, "votes", []))}

    def write_vote(self, *, pov_id, criterion_id, email, kind, value):
        rows = [v for v in getattr(self, "votes", []) if (v["criterion_id"], v["voter_email"], v["kind"]) != (criterion_id, email, kind)]
        if value is not None:
            rows.append({"criterion_id": criterion_id, "voter_email": email, "kind": kind, "value": value})
        self.votes = rows

    def guest_access(self, pov_id, email):
        if pov_id != "p1" or self.pov.status == "draft":
            return None
        live = invited_stakeholders(self.members, self.plan_parts(pov_id)["stakeholders"])
        for sid, invited in live.items():
            if invited == email:
                row = self.items[("stakeholder", sid)]
                return {"pov_id": "p1", "stakeholder_id": sid, "name": row["name"], "status": self.pov.status}
        return None

    def guest_povs(self, email):
        p = self.pov
        mine = self.guest_access("p1", email)
        return [dict(pov_id=p.pov_id, title=p.title, prospect_name=p.prospect_name, status=p.status, decision=p.decision, updated_at=p.updated_at)] if mine else []


def seeded(status="collaborating"):
    """A plan with one invited prospect (Priya), a second stakeholder, and items from both sides."""
    repo = FakeGuest()
    sid = create_item(repo, STAKEHOLDER, "p1", StakeholderCreate(name="Priya Rao", email=PROSPECT, roles=["champion"]), STAFF).item["stakeholder_id"]
    create_item(repo, STAKEHOLDER, "p1", StakeholderCreate(name="Sam Lee", email="sam@acme.example", roles=["sponsor"]), STAFF)
    create_item(repo, PAIN_POINT, "p1", PainPointCreate(title="Slow close", value_low_minor=100, value_high_minor=200), STAFF)
    create_item(repo, PAIN_POINT, "p1", PainPointCreate(title="Mine"), PROSPECT)
    create_item(repo, CRITERION, "p1", CriterionCreate(statement="Close in 3 days", weight_pct=100), STAFF)
    create_item(repo, MILESTONE, "p1", MilestoneCreate(kind="kickoff", due_date=date(2027, 1, 4)), STAFF)
    create_item(repo, MILESTONE, "p1", MilestoneCreate(kind="decision", due_date=date(2027, 2, 1)), STAFF)
    repo.members = [{"email": PROSPECT, "role": "prospect", "stakeholder_id": sid}, {"email": STAFF, "role": "ae", "stakeholder_id": None}]
    repo.pov = repo.pov.model_copy(update={"status": status})
    return repo, sid


# ------------------------------------------------------------------ who is let in


def test_access_needs_a_live_invitation_and_an_active_stakeholder_with_the_same_email():
    members = [{"email": "P@acme.example", "role": "prospect", "stakeholder_id": "s1"}]
    person = {"stakeholder_id": "s1", "email": "p@acme.example", "is_active": True}
    assert invited_stakeholders(members, [person]) == {"s1": "p@acme.example"}
    assert invited_stakeholders(members, [{**person, "is_active": False}]) == {}  # marked as left
    assert invited_stakeholders(members, [{**person, "email": "other@acme.example"}]) == {}  # email changed
    assert invited_stakeholders(members, [{**person, "email": None}]) == {}
    assert invited_stakeholders(members, []) == {}  # stakeholder deleted
    assert invited_stakeholders([{**members[0], "role": "ae"}], [person]) == {}  # staff rows never count


def test_access_sql_states_every_condition():
    sql = access_sql("m", "s", "p", one_pov=True)
    for needed in (
        "m.role = 'prospect'", "m.removed_at IS NULL", "s.deleted_at IS NULL", "s.is_active = TRUE",
        "LOWER(s.email) = @email", "LOWER(m.email) = @email", "p.deleted_at IS NULL",
        "p.status IN ('collaborating', 'locked', 'decided')", "m.pov_id = @pov_id",
        "s.stakeholder_id = m.stakeholder_id",
    ):
        assert needed in sql
    assert "'draft'" not in sql and "@pov_id" not in access_sql("m", "s", "p", one_pov=False)


ENV = {"GOOGLE_OAUTH_CLIENT_ID": "client-1"}


def claims(email):
    return lambda token, client_id: {"iss": "accounts.google.com", "aud": client_id, "email_verified": True, "email": email}


def user(email, *, staff=None, invited=False, lookups=None):
    def is_invited(e):
        if lookups is not None:
            lookups.append(e)
        return invited

    return authenticate_user(
        "Bearer t", ENV, verify_token=claims(email), lookup_vendor_user=lambda e: staff, is_invited=is_invited
    )


def test_an_invited_prospect_is_let_in_as_a_prospect_and_never_as_admin():
    p = user("Priya@Acme.example", invited=True)
    assert (p.email, p.kind, p.is_admin) == ("priya@acme.example", "prospect", False)


def test_someone_not_invited_is_turned_away():
    with pytest.raises(AuthError) as err:
        user("stranger@example.com")
    assert (err.value.status, err.value.code) == (403, "not_invited")
    with pytest.raises(AuthError) as err:  # a vendor_user row that is not Delphina is no help
        user("x@example.com", staff=VendorUserRow(email="x@example.com", is_delphina=False, is_admin=True))
    assert err.value.code == "not_invited"


def test_staff_stay_staff_and_are_never_looked_up_as_prospects():
    lookups = []
    p = user("dana@delphina.example", staff=VendorUserRow(email="dana@delphina.example", is_delphina=True, is_admin=True), invited=True, lookups=lookups)
    assert (p.kind, p.is_admin) == ("delphina", True) and lookups == []


def test_a_failed_invitation_lookup_lets_nobody_in():
    def boom(email):
        raise RuntimeError("warehouse down")

    with pytest.raises(AuthError) as err:
        authenticate_user("Bearer t", ENV, verify_token=claims("p@acme.example"), lookup_vendor_user=lambda e: None, is_invited=boom)
    assert err.value.status == 503


def test_the_staff_only_check_still_refuses_an_invited_prospect():
    with pytest.raises(AuthError) as err:
        authenticate("Bearer t", ENV, verify_token=claims(PROSPECT), lookup_vendor_user=lambda e: None)
    assert (err.value.status, err.value.code) == (403, "not_delphina")


# ------------------------------------------------------------------ what they are shown

PRIVATE_KEYS = {
    "email", "owner_email", "account_id", "created_by", "updated_by", "verified_by", "verified_at", "created_at",
    "se_hours", "ae_hours", "days", "hourly_value_minor", "readiness", "access", "members", "prospect_domain", "version_of_pov",
}


def keys_in(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from keys_in(v)
    elif isinstance(value, list):
        for v in value:
            yield from keys_in(v)


def test_the_prospects_copy_of_a_plan_has_none_of_the_private_fields():
    repo, sid = seeded()
    full = get_plan(repo, "p1", PROSPECT)
    shown = guest_plan(full, email=PROSPECT, stakeholder_id=sid).model_dump(mode="json")
    assert PRIVATE_KEYS.isdisjoint(set(keys_in(shown)))
    text = str(shown)
    assert "sam@acme.example" not in text and PROSPECT not in text  # no stakeholder emails at all
    assert shown["team"] == {"ae": STAFF, "se": None}  # their Delphina contact is the one address shown
    assert shown["investment"] == {"total_minor": (40 + 12) * 15000, "currency": "USD"}  # the total, not the hours


def test_the_copy_says_what_is_theirs_and_whether_they_can_still_edit():
    repo, sid = seeded()
    shown = guest_plan(get_plan(repo, "p1", PROSPECT), email=PROSPECT, stakeholder_id=sid)
    assert {p.title: p.mine for p in shown.pain_points} == {"Slow close": False, "Mine": True}
    assert [s.me for s in shown.stakeholders] == [True, False] and shown.can_edit
    locked, sid = seeded("locked")
    assert not guest_plan(get_plan(locked, "p1", PROSPECT), email=PROSPECT, stakeholder_id=sid).can_edit


def test_a_field_added_to_the_staff_view_does_not_reach_prospects_by_itself():
    repo, sid = seeded()
    full = get_plan(repo, "p1", PROSPECT)
    full["pain_points"][0]["internal_margin_note"] = "secret"
    full["secret_top_level"] = "secret"
    assert "secret" not in str(guest_plan(full, email=PROSPECT, stakeholder_id=sid).model_dump())


# ------------------------------------------------------------------ what they may change


@pytest.mark.parametrize(
    ("model", "base", "forbidden"),
    [
        (GuestPainPointCreate, {"title": "x"}, {"raised_by": "someone else"}),
        (GuestPainPointPatch, {"base_version": 1, "op_id": str(uuid4()), "title": "x"}, {"value_source": "verified"}),
        (GuestCriterionCreate, {"statement": "x"}, {"weight_pct": 100}),
        (GuestCriterionCreate, {"statement": "x"}, {"scorer_id": "s1"}),
        (GuestCriterionPatch, {"base_version": 1, "op_id": str(uuid4()), "statement": "x"}, {"weight_pct": 50}),
        (GuestCriterionPatch, {"base_version": 1, "op_id": str(uuid4()), "statement": "x"}, {"score": 100}),
        (GuestCriterionPatch, {"base_version": 1, "op_id": str(uuid4()), "statement": "x"}, {"evidence_source": "telemetry"}),
    ],
)
def test_fields_that_are_delphinas_are_refused_not_ignored(model, base, forbidden):
    assert model(**base)
    with pytest.raises(ValidationError):
        model(**base, **forbidden)


def test_guest_requests_become_plain_staff_requests_with_safe_defaults():
    created = GuestCriterionCreate(statement="Close in 3 days", target_value=3, unit="days").as_staff()
    assert (created.weight_pct, created.scorer_id, created.evidence_source) == (0, None, None)
    pain = GuestPainPointCreate(title="Slow close").as_staff(raised_by="Priya Rao")
    assert pain.raised_by == "Priya Rao"
    patch = GuestPainPointPatch(base_version=2, op_id=uuid4(), value_low_minor=1, value_high_minor=2).as_staff()
    assert patch.changes() == {"value_low_minor": 1, "value_high_minor": 2}
    with pytest.raises(ValidationError):
        GuestCriterionPatch(base_version=1, op_id=uuid4())  # nothing to change


# ------------------------------------------------------------------ inviting


def test_invite_needs_an_active_stakeholder_with_an_email_who_is_not_staff():
    written = []
    go = lambda stakeholder, **kw: invite(  # noqa: E731
        stakeholder=stakeholder, already_invited=kw.get("already", False),
        is_staff=kw.get("is_staff", lambda e: e.endswith("@delphina.example")), write=written.append,
    )
    person = {"stakeholder_id": "s1", "email": " Priya@Acme.example ", "is_active": True}
    assert go(person).kind == "applied" and written == ["priya@acme.example"]
    assert go(person, already=True).kind == "applied" and len(written) == 1  # a second click writes nothing
    assert go(None).kind == "not_found"
    assert go({**person, "email": None}).code == "stakeholder_has_no_email"
    assert go({**person, "is_active": False}).code == "stakeholder_left"
    assert go({**person, "email": "dana@delphina.example"}).code == "is_delphina_staff"
    assert go(person, is_staff=None).code == "cannot_check_staff"
    assert len(written) == 1


def test_prospect_writes_are_logged_as_the_prospects():
    repo, _ = seeded()
    create_item(repo, PAIN_POINT, "p1", GuestPainPointCreate(title="From the customer").as_staff("Priya Rao"), PROSPECT, actor_kind="prospect")
    assert repo.kinds[-1] == "prospect" and repo.kinds[0] == "delphina"
