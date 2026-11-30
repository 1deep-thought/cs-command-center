"""Votes on success criteria: who counts, what they add up to, and when a vote can be cast."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from api._lib.pov_guest import guest_plan
from api._lib.pov_lock_service import get_plan
from api._lib.pov_votes import VoteIn, build_vote_sql, cast, open_kind, suggested_weights, votes_view
from tests.test_pov_guest import PROSPECT, STAFF, keys_in, seeded

CRITERIA = [
    {"criterion_id": "c1", "weight_pct": 60, "score": 100},
    {"criterion_id": "c2", "weight_pct": 40, "score": 0},
    {"criterion_id": "c3", "weight_pct": 0, "score": None},
]
PEOPLE = [{"stakeholder_id": "s1", "name": "Priya"}, {"stakeholder_id": "s2", "name": "Sam"}]
INVITED = {"s1": "p@acme.example", "s2": "s@acme.example"}


def v(cid, who, kind, value):
    return {"criterion_id": cid, "voter_email": who, "kind": kind, "value": value}


def view(rows, status="locked", criteria=CRITERIA, invited=INVITED):
    return votes_view(status=status, criteria=criteria, stakeholders=PEOPLE, invited=invited, rows=rows)


def test_a_vote_has_a_kind_and_one_of_its_values():
    assert VoteIn(kind="importance", value=3) and VoteIn(kind="outcome", value=50) and VoteIn(kind="outcome", value=None)
    for bad in ({"kind": "importance", "value": 50}, {"kind": "outcome", "value": 3}, {"kind": "mood", "value": 1},
                {"kind": "outcome", "value": 100, "voter_email": "x@y.example"}, {"kind": "outcome"}):
        with pytest.raises(ValidationError):
            VoteIn(**bad)


def test_each_kind_is_open_in_one_status_only():
    assert [open_kind(s) for s in ("draft", "collaborating", "locked", "decided")] == [None, "importance", "outcome", None]
    written = []
    go = lambda status, kind, criterion={"criterion_id": "c1"}: cast(  # noqa: E731
        status=status, criterion=criterion, body=VoteIn(kind=kind, value=3 if kind == "importance" else 100), write=written.append)
    assert go("collaborating", "importance") == "applied" and go("locked", "outcome") == "applied"
    assert go("locked", "importance") == "closed" and go("collaborating", "outcome") == "closed" and go("decided", "outcome") == "closed"
    assert go("locked", "outcome", None) == "not_found"
    assert written == [3, 100]


def test_only_invited_members_votes_on_live_criteria_count_and_once_each():
    rows = [
        v("c1", "p@acme.example", "outcome", 100),
        v("c1", "P@Acme.example ", "outcome", 0),  # an older row for the same vote (rows come newest first)
        v("c1", "gone@acme.example", "outcome", 0),  # no longer invited
        v("deleted", "p@acme.example", "outcome", 0),  # criterion removed
        v("c1", "s@acme.example", "outcome", 75),  # not a value
        v("c2", "s@acme.example", "outcome", 50),
    ]
    out = view(rows)
    assert out["votes"] == [
        {"criterion_id": "c1", "stakeholder_id": "s1", "kind": "outcome", "value": 100},
        {"criterion_id": "c2", "stakeholder_id": "s2", "kind": "outcome", "value": 50},
    ]
    assert out["voters"] == [{"stakeholder_id": "s1", "name": "Priya"}, {"stakeholder_id": "s2", "name": "Sam"}]
    assert "email" not in str(out) and "acme.example" not in str(out)
    assert view(rows, invited={})["votes"] == [] and view(rows, invited={})["members_score"] is None
    # One email on two stakeholder rows is one voter: the lowest id.
    twice = view(rows, invited={"s2": "p@acme.example", "s1": "p@acme.example"})
    assert twice["voters"] == [{"stakeholder_id": "s1", "name": "Priya"}] and {x["stakeholder_id"] for x in twice["votes"]} == {"s1"}


def test_members_score_is_weighted_like_the_recorded_score_and_flags_disagreement():
    rows = [v("c1", "p@acme.example", "outcome", 100), v("c1", "s@acme.example", "outcome", 50), v("c2", "p@acme.example", "outcome", 50)]
    out = view(rows)
    by = {c["criterion_id"]: c for c in out["by_criterion"]}
    assert (by["c1"]["outcome_count"], by["c1"]["outcome_mean"], by["c1"]["differs"]) == (2, 75.0, True)  # recorded 100
    assert (by["c2"]["outcome_mean"], by["c2"]["differs"]) == (50.0, True)  # recorded 0
    assert by["c3"]["outcome_count"] == 0 and by["c3"]["differs"] is False
    assert out["members_score"] == 65.0  # 60% x 75 + 40% x 50; c3 carries no weight, so it needs no vote
    assert view(rows[:2])["members_score"] is None  # c2 carries weight and has no vote yet
    agree = view([v("c1", "p@acme.example", "outcome", 100)])
    assert agree["by_criterion"][0]["differs"] is False


def test_importance_votes_suggest_weights_that_add_up_to_100():
    assert suggested_weights([Decimal(3), Decimal(3), Decimal(3)]) == [34, 33, 33]
    assert suggested_weights([Decimal(3), Decimal(1)]) == [75, 25]
    assert suggested_weights([]) == [] and sum(suggested_weights([Decimal("2.5"), Decimal(1), Decimal("1.5"), Decimal(3)])) == 100
    rows = [v("c1", "p@acme.example", "importance", 3), v("c1", "s@acme.example", "importance", 2), v("c2", "p@acme.example", "importance", 1)]
    partly = view(rows, status="collaborating")
    assert partly["open"] == "importance" and [c["suggested_weight"] for c in partly["by_criterion"]] == [None, None, None]
    full = view([*rows, v("c3", "s@acme.example", "importance", 2)], status="collaborating")
    assert [c["suggested_weight"] for c in full["by_criterion"]] == [46, 18, 36]  # 2.5 : 1 : 2, the spare point to the largest remainder
    assert full["by_criterion"][0]["importance_mean"] == 2.5 and full["members_score"] is None


def test_vote_sql_only_writes_while_that_kind_is_open():
    kw = dict(vote_table="p.d.vote", pov_table="p.d.pov", criterion_table="p.d.criterion")
    save, clear = build_vote_sql(**kw, clear=False), build_vote_sql(**kw, clear=True)
    for sql in (save, clear):
        assert "status = @status" in sql and "@pov_id" in sql and "@email" in sql and "@kind" in sql
    assert save.startswith("MERGE") and "c.deleted_at IS NULL" in save and "@value" in save
    assert clear.startswith("DELETE") and "voter_email = @email" in clear and "@value" not in clear


def test_the_plan_carries_votes_for_staff_and_for_prospects_without_emails():
    repo, sid = seeded("locked")
    crit = next(row for (kind, _), row in repo.items.items() if kind == "criterion")
    repo.write_vote(pov_id="p1", criterion_id=crit["criterion_id"], email=PROSPECT, kind="outcome", value=50)
    plan = get_plan(repo, "p1", STAFF)
    assert plan["votes"]["votes"] == [{"criterion_id": crit["criterion_id"], "stakeholder_id": sid, "kind": "outcome", "value": 50}]
    assert plan["votes"]["members_score"] == 50.0 and plan["votes"]["open"] == "outcome"
    guest = guest_plan(plan, email=PROSPECT, stakeholder_id=sid).model_dump(mode="json")
    assert guest["votes"]["votes"] == plan["votes"]["votes"]
    assert not {"email", "voter_email"} & set(keys_in(guest["votes"])) and PROSPECT not in str(guest["votes"])
    repo.write_vote(pov_id="p1", criterion_id=crit["criterion_id"], email=PROSPECT, kind="outcome", value=None)
    assert get_plan(repo, "p1", STAFF)["votes"]["votes"] == []
