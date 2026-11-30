"""Discovery HTTP contract, with an in-memory repo behind the real FastAPI app."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from api._lib.auth import require_delphina
from api._lib.auth_core import Principal
from api.discovery_routes import get_discovery_repo
from api.index import app
from api.pov_routes import get_staff_check
from tests.test_discovery import STAFF, FakeDiscovery, is_staff
from tests.test_pov_lock import pov

URL = "/api/py/discovery"


class Repo(FakeDiscovery):
    def get(self, pov_id):  # the PoV read behind "link to a PoV"
        return pov("collaborating") if pov_id == "p1" else None


@pytest.fixture(autouse=True)
def _clear():
    yield
    app.dependency_overrides.clear()


def client(repo, email=STAFF):
    app.dependency_overrides[require_delphina] = lambda: Principal(email=email, is_admin=False)
    app.dependency_overrides[get_discovery_repo] = lambda: repo
    app.dependency_overrides[get_staff_check] = lambda: is_staff
    return TestClient(app)


def test_create_list_read_change_and_remove_a_session():
    repo = Repo()
    c = client(repo)
    made = c.post(URL, json={"title": "Claims discovery", "account_id": "acct_1", "company_name": "Cedar Ridge Health"})
    assert made.status_code == 201
    s = made.json()
    assert (s["company_name"], s["status"], s["facilitator_email"], s["version"], s["participants"]) == (
        "Cedar Ridge Health", "planned", STAFF, 1, [])
    assert "board" not in s and "last_save_id" not in s
    linked = c.post(URL, json={"title": "Routing discovery", "pov_id": "p1"})
    assert linked.status_code == 201 and linked.json()["pov_id"] == "p1" and linked.json()["company_name"]
    assert c.post(URL, json={"title": "x", "pov_id": "nope"}).json() == {"detail": "pov_not_found"}
    assert c.post(URL, json={"title": "x"}).status_code == 422

    rows = c.get(URL).json()
    assert {r["title"] for r in rows} == {"Claims discovery", "Routing discovery"} and rows[0]["participant_count"] == 0
    one = f"{URL}/{s['session_id']}"
    assert c.get(one).json()["title"] == "Claims discovery" and c.get(f"{URL}/nope").status_code == 404

    # Anyone at Delphina can change a session, not only whoever made it.
    other = client(repo, email="eve@delphina.example")
    body = {"base_version": 1, "op_id": str(uuid4()), "participants": [{"email": "Priya@acme.example", "name": "Priya Rao"}]}
    changed = other.patch(one, json=body)
    assert changed.status_code == 200 and changed.json()["participants"] == [{"email": "priya@acme.example", "name": "Priya Rao"}]
    assert changed.json()["version"] == 2 and other.patch(one, json=body).json()["version"] == 2  # a retry
    stale = other.patch(one, json={"base_version": 1, "op_id": str(uuid4()), "title": "Late"})
    assert stale.status_code == 409 and stale.json()["code"] == "version_conflict" and stale.json()["current"]["version"] == 2
    staff = other.patch(one, json={"base_version": 2, "op_id": str(uuid4()), "participants": [{"email": STAFF, "name": "Dana"}]})
    assert (staff.status_code, staff.json()["detail"]) == (422, "participant_is_staff")
    assert other.patch(one, json={"base_version": 2, "op_id": str(uuid4()), "account_id": "acct_2"}).status_code == 422
    assert other.patch(f"{URL}/nope", json={"base_version": 1, "op_id": str(uuid4()), "title": "x"}).status_code == 404

    gone = other.delete(one, params={"base_version": 2, "op_id": str(uuid4())})
    assert gone.status_code == 204 and c.get(one).status_code == 404
    assert other.delete(one, params={"base_version": 2, "op_id": str(uuid4())}).status_code == 204


def test_discovery_is_for_delphina_staff_only(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client-123")
    for name in ("AUTH_DEV_EMAIL", "VERCEL", "VERCEL_ENV"):
        monkeypatch.delenv(name, raising=False)
    app.dependency_overrides[get_discovery_repo] = lambda: Repo()
    anonymous = TestClient(app)
    assert anonymous.get(URL).status_code == 401 and anonymous.post(URL, json={"title": "x", "pov_id": "p1"}).status_code == 401


# ------------------------------------------------------------------ the live run

from api._lib.auth import require_user  # noqa: E402

LIVE = "/api/py/guest/discovery"
PRIYA = "priya@acme.example"


def as_user(repo, email, kind):
    """A signed-in person on the routes everyone in the room uses."""
    who = Principal(email=email, is_admin=False, kind=kind)
    app.dependency_overrides[require_user] = lambda: who
    if kind == "delphina":
        app.dependency_overrides[require_delphina] = lambda: who
    else:
        app.dependency_overrides.pop(require_delphina, None)  # the real check: a participant is not staff
    app.dependency_overrides[get_discovery_repo] = lambda: repo
    app.dependency_overrides[get_staff_check] = lambda: is_staff
    return TestClient(app)


def test_a_session_runs_with_staff_moving_the_hats_and_everyone_adding_points(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client-123")
    for name in ("AUTH_DEV_EMAIL", "VERCEL", "VERCEL_ENV"):
        monkeypatch.delenv(name, raising=False)
    repo = Repo()
    staff = as_user(repo, STAFF, "delphina")
    sid = staff.post(URL, json={"title": "Claims discovery", "pov_id": "p1"}).json()["session_id"]
    one = f"{URL}/{sid}"
    staff.patch(one, json={"base_version": 1, "op_id": str(uuid4()), "participants": [{"email": PRIYA, "name": "Priya Rao"}]})

    def press(action, step=None, version=None):
        body = {"base_version": version or repo.get_session(sid)["version"], "op_id": str(uuid4()), "action": action}
        return staff.post(f"{one}/run", json={**body, "step": step} if step else body)

    assert press("goto", "white").json() == {"detail": "not_running"}
    assert press("start").status_code == 204
    assert press("goto", "white", version=1).json() == {"detail": "version_conflict"}
    assert press("goto", "white").status_code == 204
    assert staff.post(f"{one}/run", json={"base_version": 1, "op_id": str(uuid4()), "action": "goto"}).status_code == 422

    # The participant sees the hat, adds a point, and never sees an email address.
    priya = as_user(repo, PRIYA, "prospect")
    mine = priya.get(LIVE)
    assert [s["session_id"] for s in mine.json()] == [sid] and set(mine.json()[0]) == {"session_id", "title", "company_name", "status", "scheduled_at"}
    assert "email" not in mine.text and STAFF not in mine.text and PRIYA not in mine.text
    seen = priya.get(f"{LIVE}/{sid}/live").json()
    assert (seen["status"], seen["step"], seen["me"]) == ("running", "white", {"name": "Priya Rao", "kind": "participant", "can_control": False})
    note_id = str(uuid4())
    add = {"note_id": note_id, "step": "white", "body": "Month-end close takes 9 days"}
    assert priya.post(f"{LIVE}/{sid}/notes", json=add).status_code == 201
    assert priya.post(f"{LIVE}/{sid}/notes", json=add).status_code == 201  # a retry adds nothing
    assert priya.post(f"{LIVE}/{sid}/notes", json={**add, "note_id": str(uuid4()), "step": "black"}).json() == {"detail": "wrong_step"}
    assert priya.post(f"{LIVE}/{sid}/notes", json={**add, "author_name": "Someone else"}).status_code == 422
    live = priya.get(f"{LIVE}/{sid}/live").json()
    assert [(n["body"], n["author_name"], n["mine"]) for n in live["notes"]] == [("Month-end close takes 9 days", "Priya Rao", True)]
    assert PRIYA not in str(live) and STAFF not in str(live)

    # No staff sign-in on the request: no hat controls, no staff pages. (That a signed-in
    # non-staff person gets 403 from require_delphina is covered in test_auth_core.) No other session.
    assert priya.post(f"{one}/run", json={"base_version": 9, "op_id": str(uuid4()), "action": "end"}).status_code == 401
    assert priya.get(one).status_code == 401 and priya.get(URL).status_code == 401
    assert priya.get(f"{LIVE}/nope/live").status_code == 404
    stranger = as_user(repo, "stranger@acme.example", "prospect")
    assert stranger.get(f"{LIVE}/{sid}/live").status_code == 404 and stranger.get(LIVE).json() == []
    assert stranger.post(f"{LIVE}/{sid}/notes", json={**add, "note_id": str(uuid4())}).status_code == 404
    assert stranger.delete(f"{LIVE}/{sid}/notes/{note_id}").status_code == 404

    # Staff see the same room, can remove any point, and end the session.
    staff = as_user(repo, STAFF, "delphina")
    room = staff.get(f"{LIVE}/{sid}/live").json()
    assert room["me"]["can_control"] is True and room["notes"][0]["mine"] is False
    assert staff.delete(f"{LIVE}/{sid}/notes/{note_id}").status_code == 204
    assert staff.get(f"{LIVE}/{sid}/live").json()["notes"] == []
    # The outcome: staff place a use case on the 2x2 and take it forward; participants see it.
    press("goto", "green")
    idea = str(uuid4())
    assert staff.post(f"{LIVE}/{sid}/notes", json={"note_id": idea, "step": "green", "body": "Self-serve denial breakdown"}).status_code == 201
    rating, choice = f"{one}/ideas/{idea}/rating", f"{one}/ideas/{idea}/choice"
    assert staff.post(rating, json={"op_id": str(uuid4()), "value": "high", "effort": "low"}).status_code == 204
    assert staff.post(choice, json={"op_id": str(uuid4()), "chosen": True, "owner": "Priya Rao", "next_step": "List the fields"}).status_code == 204
    assert staff.post(rating, json={"op_id": str(uuid4()), "value": "medium", "effort": "low"}).status_code == 422
    assert staff.post(f"{one}/ideas/{uuid4()}/rating", json={"op_id": str(uuid4()), "value": "high", "effort": "low"}).json() == {"detail": "not_an_idea"}
    assert staff.post(f"{URL}/nope/ideas/{idea}/rating", json={"op_id": str(uuid4()), "value": "high", "effort": "low"}).status_code == 404
    priya = as_user(repo, PRIYA, "prospect")
    seen = priya.get(f"{LIVE}/{sid}/live").json()
    assert seen["ratings"] == {idea: {"value": "high", "effort": "low"}}
    assert seen["chosen"] == [{"note_id": idea, "owner": "Priya Rao", "next_step": "List the fields"}]
    assert priya.post(rating, json={"op_id": str(uuid4()), "value": "low", "effort": "low"}).status_code == 401  # staff only
    assert priya.post(choice, json={"op_id": str(uuid4()), "chosen": False}).status_code == 401
    staff = as_user(repo, STAFF, "delphina")

    assert press("end").status_code == 204
    assert staff.post(rating, json={"op_id": str(uuid4()), "value": "high", "effort": "high"}).status_code == 204  # still editable once done
    assert staff.post(f"{LIVE}/{sid}/notes", json={**add, "note_id": str(uuid4())}).json() == {"detail": "not_running"}


def test_every_live_route_about_one_session_checks_the_callers_seat():
    from tests.routes import api_routes

    def guarded(dependant):
        return any(getattr(d.call, "guards_discovery_session", False) or guarded(d) for d in dependant.dependencies)

    seen = 0
    for route in api_routes(app.routes):
        if route.path.startswith(LIVE) and "{session_id}" in route.path:
            seen += 1
            assert guarded(route.dependant), route.path
    assert seen >= 3
