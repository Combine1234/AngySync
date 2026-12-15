from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import ADMIN, auth, invite, workspace
from fastapi.testclient import TestClient
from test_files import publish
from test_projects import create

from angysync.server import create_app
from angysync.store import HOSTED_BYTES


@pytest.fixture
def hosted(tmp_path):
    (tmp_path / "hosted.enabled").touch()
    with TestClient(create_app(tmp_path, ADMIN)) as client:
        yield client, workspace(client), workspace(client, "Guest", "Pim")


def test_hosted_limits_cannot_be_raced_or_reset_with_project_key(hosted, tmp_path):
    api, owner, _ = hosted
    headers = auth(owner["token"])

    def add(i):
        return api.post("/v1/projects", headers=headers, json={"name": f"Team {i}"})

    with ThreadPoolExecutor(6) as pool:
        responses = list(pool.map(add, range(6)))
    assert sorted(r.status_code for r in responses) == [201, 201, 409, 409, 409, 409]
    child = next(r.json() for r in responses if r.status_code == 201)
    assert (
        api.post("/v1/projects", headers=auth(child["token"]), json={"name": "No slot"}).status_code
        == 403
    )
    assert api.post("/v1/projects/" + child["room"] + "/leave", headers=headers).status_code == 409
    with TestClient(create_app(tmp_path, ADMIN)) as again:
        data = again.get("/v1/projects", headers=headers).json()
        assert data["slots"] == {"used": 3, "max": 3, "primary": True, "bytes": 2_000_000_000}
        assert len(data["projects"]) == 3


def test_join_limits_preserve_invite_and_release_a_slot(hosted):
    api, owner, guest = hosted
    headers = auth(guest["token"])
    mine = create(api, guest, "Mine")
    third = create(api, owner, "Third")

    def join_into(code):
        return api.post(
            "/v1/projects/join", headers=headers, json={"display": "Sun", "invite": code}
        )

    membership = join_into(invite(api, owner)).json()
    pending = invite(api, third)
    assert join_into(pending).status_code == 409
    for unsafe in [mine, guest]:
        assert (
            api.post("/v1/projects/" + unsafe["room"] + "/leave", headers=headers).status_code
            == 409
        )
    assert api.post("/v1/projects/" + owner["room"] + "/leave", headers=headers).is_success
    assert api.get("/v1/state", headers=auth(membership["token"])).status_code == 401
    assert join_into(pending).status_code == 201


def test_independent_storage_accounts_for_versions_and_full_reservations(hosted):
    api, owner, _ = hosted
    child = create(api, owner, "Child")
    store = api.app.state.store
    assert store.quota == HOSTED_BYTES == 2_000_000_000

    def reserve(user, size, filename):
        return api.post(
            "/v1/uploads",
            headers=auth(user["token"]),
            json={"path": filename, "size": size, "sha256": "0" * 64},
        )

    assert reserve(owner, HOSTED_BYTES + 1, "too-big").status_code == 413
    store.quota = 8
    publish(api, owner, b"abc")
    publish(api, child, b"12345678")
    assert reserve(child, 1, "more").status_code == 413

    def start_upload(i):
        return reserve(owner, 5, f"other-{i}")

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(start_upload, [0, 1]))
    assert sorted(r.status_code for r in results) == [200, 413]
    usage = api.get("/v1/state", headers=auth(owner["token"])).json()["storage"]
    assert usage == {"used": 3, "reserved": 5, "quota": 8}
    uid = next(r.json()["id"] for r in results if r.is_success)
    assert api.delete("/v1/uploads/" + uid, headers=auth(owner["token"])).is_success
    assert reserve(owner, 5, "reclaimed").is_success
