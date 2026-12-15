import pytest
from fastapi.testclient import TestClient

from angysync.server import create_app

ADMIN = "operator-key-for-tests-only"


def auth(token):
    return {"Authorization": "Bearer " + token}


def workspace(api, name="Studio", owner="Mai"):
    r = api.post("/v1/workspaces", headers=auth(ADMIN), json={"name": name, "display": owner})
    assert r.status_code == 201, r.text
    return r.json()


def invite(api, owner):
    r = api.post("/v1/invites", headers=auth(owner["token"]))
    assert r.status_code == 201, r.text
    return r.json()["invite"]


def join(api, code, display):
    r = api.post("/v1/join", json={"invite": code, "display": display})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(tmp_path / "data", ADMIN)) as client:
        yield client


@pytest.fixture
def team(api):
    owner = workspace(api)
    guest = join(api, invite(api, owner), "Bee")
    other = join(api, invite(api, owner), "Cee")
    return owner, guest, other


def start(api, user, title="Design", **extra):
    r = api.post("/v1/jobs", headers=auth(user["token"]), json={"title": title, **extra})
    assert r.is_success, r.text
    return r.json()["id"]


def claim(api, user, job, paths, **extra):
    r = api.post(
        f"/v1/jobs/{job}/claim", headers=auth(user["token"]), json={"paths": paths, **extra}
    )
    assert r.is_success, r.text
    return r.json()


def inbox(api, user):
    r = api.get("/v1/inbox", headers=auth(user["token"]))
    assert r.is_success, r.text
    return r.json()
