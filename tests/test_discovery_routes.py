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
