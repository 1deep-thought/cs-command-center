"""Prospect users over HTTP: the guest router is the only door, and it opens only their own PoV."""

import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from api._lib.auth import require_delphina, require_user
from api._lib.auth_core import Principal
from api.index import PUBLIC_PATHS, app
from api.pov_guest_routes import get_guest_repo
from api.pov_item_routes import get_item_repo
from api.pov_routes import get_staff_check
from tests.routes import api_routes
from tests.test_pov_guest import PRIVATE_KEYS, PROSPECT, STAFF, keys_in, seeded

GUEST = "/api/py/guest"
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


@pytest.fixture(autouse=True)
def _clear():
    yield
    app.dependency_overrides.clear()


def as_prospect(repo, email=PROSPECT):
    app.dependency_overrides[require_user] = lambda: Principal(email=email, is_admin=False, kind="prospect")
    app.dependency_overrides[get_guest_repo] = lambda: repo
    return TestClient(app)


# ------------------------------------------------------------------ the only door


def test_an_invited_prospect_is_refused_by_every_route_outside_the_guest_router(monkeypatch):
    """Real auth, with a valid token for someone who is invited to a PoV but is not staff."""
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client-123")
    for name in ("AUTH_DEV_EMAIL", "VERCEL", "VERCEL_ENV"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        "api._lib.auth._verify_google_token",
        lambda token, client_id: {"iss": "accounts.google.com", "aud": client_id, "email_verified": True, "email": PROSPECT},
    )
    monkeypatch.setattr("api._lib.auth._lookup_vendor_user", lambda email: None)
    monkeypatch.setattr("api._lib.auth._is_invited", lambda email: True)
    client = TestClient(app, raise_server_exceptions=False)
    headers = {"Authorization": "Bearer a-valid-token"}

    checked, failures = 0, []
    for path, item in app.openapi()["paths"].items():
        if path in PUBLIC_PATHS or path.startswith(GUEST):
            continue
        for method in set(item) & HTTP_METHODS:
            checked += 1
            status = client.request(method.upper(), re.sub(r"\{[^}]+\}", "x", path), headers=headers).status_code
            if status != 403:
                failures.append(f"{method.upper()} {path} -> {status}")
    assert checked >= 25 and failures == []
    # ...and the same person does get through the guest door.
    assert client.get(f"{GUEST}/me", headers=headers).json() == {"email": PROSPECT, "kind": "prospect", "is_admin": False}


def test_someone_who_is_not_invited_gets_nothing_from_the_guest_router(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client-123")
    for name in ("AUTH_DEV_EMAIL", "VERCEL", "VERCEL_ENV"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        "api._lib.auth._verify_google_token",
        lambda token, client_id: {"iss": "accounts.google.com", "aud": client_id, "email_verified": True, "email": "stranger@example.com"},
    )
    monkeypatch.setattr("api._lib.auth._lookup_vendor_user", lambda email: None)
    monkeypatch.setattr("api._lib.auth._is_invited", lambda email: False)
    r = TestClient(app, raise_server_exceptions=False).get(f"{GUEST}/me", headers={"Authorization": "Bearer t"})
    assert (r.status_code, r.json()["detail"]) == (403, "not_invited")


def _guarded(dependant) -> bool:
    return any(getattr(d.call, "guards_guest_pov", False) or _guarded(d) for d in dependant.dependencies)


def test_every_guest_route_about_a_pov_checks_the_caller_is_on_it():
    seen, unguarded = 0, []
    for route in api_routes(app.routes):
        if route.path.startswith(GUEST) and "{pov_id}" in route.path:
            seen += 1
            if not _guarded(route.dependant):
                unguarded.append(route.path)
    assert seen >= 7 and unguarded == []


# ------------------------------------------------------------------ their own PoV, and only that


def test_a_prospect_reads_their_plan_without_the_private_fields():
    repo, _ = seeded()
    c = as_prospect(repo)
    assert [p["pov_id"] for p in c.get(f"{GUEST}/povs").json()] == ["p1"]
    plan = c.get(f"{GUEST}/povs/p1/plan")
    assert plan.status_code == 200
    body = plan.json()
    assert PRIVATE_KEYS.isdisjoint(set(keys_in(body))) and "sam@acme.example" not in plan.text
    assert body["can_edit"] is True and body["pov"]["title"] == "t"


def test_a_plan_they_are_not_on_does_not_exist_for_them():
    repo, sid = seeded()
    assert as_prospect(repo).get(f"{GUEST}/povs/other/plan").status_code == 404
    assert as_prospect(repo, email="someone.else@acme.example").get(f"{GUEST}/povs/p1/plan").status_code == 404
    assert as_prospect(repo, email="someone.else@acme.example").get(f"{GUEST}/povs").json() == []
    # Access ends with the invitation, with the stakeholder being marked as left, and on a draft.
    repo.members = []
    assert as_prospect(repo).get(f"{GUEST}/povs/p1/plan").status_code == 404
    repo, sid = seeded()
    repo.items[("stakeholder", sid)]["is_active"] = False
    assert as_prospect(repo).post(f"{GUEST}/povs/p1/pain-points", json={"title": "x"}).status_code == 404
    draft, _ = seeded("draft")
    assert as_prospect(draft).get(f"{GUEST}/povs/p1/plan").status_code == 404


def test_delphina_staff_do_not_use_the_guest_plan_routes():
    repo, _ = seeded()
    app.dependency_overrides[require_user] = lambda: Principal(email=STAFF, is_admin=True)
    app.dependency_overrides[get_guest_repo] = lambda: repo
    c = TestClient(app)
    assert c.get(f"{GUEST}/povs/p1/plan").status_code == 404 and c.get(f"{GUEST}/povs").json() == []
    assert c.get(f"{GUEST}/me").json() == {"email": STAFF, "kind": "delphina", "is_admin": True}


def test_a_prospect_adds_and_edits_pain_points_and_criteria_but_nothing_that_is_delphinas():
    repo, _ = seeded()
    c = as_prospect(repo)
    made = c.post(f"{GUEST}/povs/p1/pain-points", json={"title": "Month-end takes 9 days", "op_id": str(uuid4())})
    assert made.status_code == 201
    pain = made.json()
    assert (pain["raised_by"], pain["mine"], pain["verified"]) == ("Priya Rao", True, False) and "created_by" not in pain
    assert repo.kinds[-1] == "prospect"

    crit = c.post(f"{GUEST}/povs/p1/criteria", json={"statement": "Close in 3 days", "target_value": 3, "unit": "days"}).json()
    assert crit["weight_pct"] == 0 and crit["mine"] is True
    url = f"{GUEST}/povs/p1/criteria/{crit['criterion_id']}"
    patch = lambda **fields: c.patch(url, json={"base_version": 1, "op_id": str(uuid4()), **fields})  # noqa: E731
    assert patch(weight_pct=100).status_code == 422
    assert patch(score=100).status_code == 422
    assert patch(scorer_id="s1").status_code == 422
    assert repo.items[("criterion", crit["criterion_id"])]["weight_pct"] == 0
    assert patch(statement="Close in 2 days").json()["statement"] == "Close in 2 days"
    # Stakeholders, milestones, status and the team have no guest route at all.
    assert c.post(f"{GUEST}/povs/p1/stakeholders", json={"name": "x"}).status_code == 404
    assert c.post(f"{GUEST}/povs/p1/transitions", json={"to": "locked", "op_id": str(uuid4())}).status_code == 404


def test_a_prospect_removes_only_what_they_added():
    repo, _ = seeded()
    c = as_prospect(repo)
    theirs = next(v for (k, _), v in repo.items.items() if k == "pain_point" and v["title"] == "Mine")
    delphinas = next(v for (k, _), v in repo.items.items() if k == "pain_point" and v["title"] == "Slow close")
    params = {"base_version": 1, "op_id": str(uuid4())}
    r = c.delete(f"{GUEST}/povs/p1/pain-points/{delphinas['pain_point_id']}", params=params)
    assert (r.status_code, r.json()["detail"]) == (403, "not_yours")
    assert c.delete(f"{GUEST}/povs/p1/pain-points/{theirs['pain_point_id']}", params=params).status_code == 204
    assert c.delete(f"{GUEST}/povs/p1/pain-points/nope", params=params).status_code == 404


def test_a_bad_body_is_a_422_and_a_verified_value_is_delphinas():
    repo, _ = seeded()
    c = as_prospect(repo)
    theirs = next(v for (k, _), v in repo.items.items() if k == "pain_point" and v["created_by"] == PROSPECT)
    url = f"{GUEST}/povs/p1/pain-points/{theirs['pain_point_id']}"
    op = lambda: {"base_version": 1, "op_id": str(uuid4())}  # noqa: E731
    assert c.patch(url, json=op()).status_code == 422  # nothing to change
    assert c.patch(url, json={**op(), "title": None}).status_code == 422
    assert c.post(f"{GUEST}/povs/p1/pain-points", json={"title": "x", "value_low_minor": 5}).status_code == 422
    crit = next(v for (k, _), v in repo.items.items() if k == "criterion")
    assert c.patch(f"{GUEST}/povs/p1/criteria/{crit['criterion_id']}", json={**op(), "statement": None}).status_code == 422
    verified = next(v for (k, _), v in repo.items.items() if k == "pain_point" and v["created_by"] != PROSPECT)
    verified.update(value_source="verified", verified_by=STAFF)
    r = c.patch(f"{GUEST}/povs/p1/pain-points/{verified['pain_point_id']}", json={**op(), "value_low_minor": 1, "value_high_minor": 2})
    assert (r.status_code, r.json()["detail"]) == (422, "value_is_verified") and verified["value_source"] == "verified"
    assert c.patch(f"{GUEST}/povs/p1/pain-points/{verified['pain_point_id']}", json={**op(), "description": "More"}).status_code == 200


def test_after_lock_a_prospect_changes_nothing():
    repo, _ = seeded("locked")
    c = as_prospect(repo)
    crit = next(v for (k, _), v in repo.items.items() if k == "criterion")
    r = c.patch(f"{GUEST}/povs/p1/criteria/{crit['criterion_id']}", json={"base_version": 1, "op_id": str(uuid4()), "statement": "Easier"})
    assert r.status_code == 409 and r.json()["code"] == "plan_frozen" and "created_by" not in (r.json()["current"] or {})
    assert c.post(f"{GUEST}/povs/p1/pain-points", json={"title": "Late idea"}).status_code == 409
    theirs = next(v for (k, _), v in repo.items.items() if k == "pain_point" and v["created_by"] == PROSPECT)
    gone = c.delete(f"{GUEST}/povs/p1/pain-points/{theirs['pain_point_id']}", params={"base_version": 1, "op_id": str(uuid4())})
    assert gone.status_code == 409 and ("pain_point", theirs["pain_point_id"]) in repo.items
    assert c.get(f"{GUEST}/povs/p1/plan").json()["can_edit"] is False


def test_a_member_votes_on_importance_before_lock_and_on_the_outcome_after():
    repo, sid = seeded()
    c = as_prospect(repo)
    crit = next(v for (k, _), v in repo.items.items() if k == "criterion")
    url = f"{GUEST}/povs/p1/criteria/{crit['criterion_id']}/vote"
    assert c.post(url, json={"kind": "importance", "value": 3}).status_code == 204
    assert c.post(url, json={"kind": "importance", "value": 2}).status_code == 204  # changed their mind
    early = c.post(url, json={"kind": "outcome", "value": 100})
    assert early.status_code == 409 and early.json()["code"] == "voting_closed"
    assert c.post(url, json={"kind": "importance", "value": 7}).status_code == 422
    assert c.post(url, json={"kind": "importance", "value": 3, "voter_email": STAFF}).status_code == 422
    assert c.post(f"{GUEST}/povs/p1/criteria/nope/vote", json={"kind": "importance", "value": 3}).status_code == 404
    assert c.post(f"{GUEST}/povs/p2/criteria/{crit['criterion_id']}/vote", json={"kind": "importance", "value": 3}).status_code == 404
    votes = c.get(f"{GUEST}/povs/p1/plan").json()["votes"]
    assert votes["votes"] == [{"criterion_id": crit["criterion_id"], "stakeholder_id": sid, "kind": "importance", "value": 2}]
    assert votes["open"] == "importance" and PROSPECT not in str(votes)

    repo.pov = repo.pov.model_copy(update={"status": "locked"})
    assert c.post(url, json={"kind": "importance", "value": 1}).status_code == 409
    assert c.post(url, json={"kind": "outcome", "value": 50}).status_code == 204
    assert c.get(f"{GUEST}/povs/p1/plan").json()["votes"]["members_score"] == 50.0
    assert c.post(url, json={"kind": "outcome", "value": None}).status_code == 204  # taken back
    assert [v["kind"] for v in c.get(f"{GUEST}/povs/p1/plan").json()["votes"]["votes"]] == ["importance"]
    repo.pov = repo.pov.model_copy(update={"status": "decided"})
    assert c.post(url, json={"kind": "outcome", "value": 100}).status_code == 409


def test_delphina_staff_cannot_vote():
    repo, _ = seeded()
    app.dependency_overrides[require_user] = lambda: Principal(email=STAFF, is_admin=True)
    app.dependency_overrides[get_guest_repo] = lambda: repo
    crit = next(v for (k, _), v in repo.items.items() if k == "criterion")
    r = TestClient(app).post(f"{GUEST}/povs/p1/criteria/{crit['criterion_id']}/vote", json={"kind": "importance", "value": 3})
    assert r.status_code == 404 and not getattr(repo, "votes", [])


# ------------------------------------------------------------------ inviting (staff routes)


def test_an_editor_invites_a_stakeholder_and_takes_the_access_away_again():
    repo, sid = seeded()
    repo.members = [m for m in repo.members if m["role"] != "prospect"]  # nobody invited yet
    app.dependency_overrides[require_delphina] = lambda: Principal(email=STAFF, is_admin=False)  # the assigned AE
    app.dependency_overrides[get_item_repo] = lambda: repo
    app.dependency_overrides[get_staff_check] = lambda: (lambda email: email.endswith("@delphina.example"))
    c = TestClient(app)
    url = f"/api/py/pov/p1/stakeholders/{sid}/access"
    assert c.post(url, json={"op_id": str(uuid4())}).status_code == 204
    assert {"email": PROSPECT, "role": "prospect", "stakeholder_id": sid} in repo.members
    assert c.post(url, json={"op_id": str(uuid4())}).status_code == 204 and len([m for m in repo.members if m["role"] == "prospect"]) == 1
    assert repo.guest_access("p1", PROSPECT) is not None
    assert c.delete(url, params={"op_id": str(uuid4())}).status_code == 204
    assert repo.guest_access("p1", PROSPECT) is None
    assert c.post("/api/py/pov/p1/stakeholders/nope/access", json={"op_id": str(uuid4())}).status_code == 404

    # Someone not on the plan's team cannot invite anyone.
    app.dependency_overrides[require_delphina] = lambda: Principal(email="colleague@delphina.example", is_admin=False)
    assert TestClient(app).post(url, json={"op_id": str(uuid4())}).status_code == 403
