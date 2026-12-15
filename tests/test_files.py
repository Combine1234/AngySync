import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import auth, claim, start, workspace

from angysync.store import CHUNK_BYTES


def upload(api, user, data, path="art/map.blend", base=0):
    result = api.post(
        "/v1/uploads",
        headers=auth(user["token"]),
        json={
            "path": path,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "base": base,
            "revision": "a12bc34",
        },
    )
    assert result.is_success, result.text
    return result.json()


def append(api, user, uid, data, offset=0):
    return api.patch(
        "/v1/uploads/" + uid,
        headers={
            **auth(user["token"]),
            "Upload-Offset": str(offset),
            "Content-Type": "application/octet-stream",
        },
        content=data,
    )


def commit(api, user, uid):
    return api.post("/v1/uploads/" + uid + "/complete", headers=auth(user["token"]))


def publish(api, user, data, base=0):
    uid = upload(api, user, data, base=base)["id"]
    if data:
        append(api, user, uid, data).raise_for_status()
    result = commit(api, user, uid)
    assert result.status_code == 200, result.text
    return result.json()


def test_resumable_upload_and_private_range_read(api, team):
    a, b, _ = team
    stranger = workspace(api, "Elsewhere")
    data = b"first and second"
    up = upload(api, a, data)
    assert up["offset"] == 0
    uid = up["id"]
    assert append(api, b, uid, b"q").status_code == 404
    assert append(api, a, uid, data[:4]).json()["offset"] == 4
    assert upload(api, a, data)["offset"] == 4
    assert commit(api, a, uid).status_code == 409
    assert not api.get("/v1/files", headers=auth(b["token"])).json()["files"]
    assert append(api, a, uid, b"x", 3).status_code == 409
    assert append(api, a, uid, data[4:], 4).json()["offset"] == len(data)
    file = commit(api, a, uid).json()
    assert file["version"] == 1 and file["revision"] == "a12bc34"
    assert commit(api, a, uid).json()["id"] == file["id"]
    path = "/v1/files/" + file["id"]
    assert api.get(path, headers=auth(stranger["token"])).status_code == 404
    assert api.get(path, headers=auth(b["token"])).content == data
    partial = api.get(path, headers={**auth(b["token"]), "Range": "bytes=4-"})
    assert partial.status_code == 206 and partial.content == data[4:]
    assert "attachment" in partial.headers["content-disposition"]


def test_integrity_quota_and_cancellation(api, team):
    a, b, _ = team
    api.app.state.store.quota = 8
    uid = upload(api, a, b"abc123")["id"]
    assert append(api, a, uid, b"x" * 9).status_code == 413
    assert append(api, a, uid, b"abc456").is_success
    assert commit(api, a, uid).status_code == 422
    assert (
        api.post(
            "/v1/uploads",
            headers=auth(b["token"]),
            json={"size": 3, "path": "other", "sha256": "a" * 64},
        ).status_code
        == 413
    )
    assert api.delete("/v1/uploads/" + uid, headers=auth(b["token"])).status_code == 404
    assert api.delete("/v1/uploads/" + uid, headers=auth(a["token"])).is_success
    assert publish(api, b, b"12345678")["size"] == 8
    assert api.get("/v1/state", headers=auth(a["token"])).json()["storage"] == {
        "quota": 8,
        "used": 8,
        "reserved": 0,
    }


def test_concurrent_versions_do_not_overwrite(api, team):
    a, b, _ = team
    first = publish(api, a, b"original")
    uploads = [
        (u, upload(api, u, data, base=1)["id"], data) for u, data in [(a, b"one"), (b, b"two")]
    ]
    for u, uid, data in uploads:
        append(api, u, uid, data).raise_for_status()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda item: commit(api, item[0], item[1]), uploads))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert api.get("/v1/files/" + first["id"], headers=auth(a["token"])).content == b"original"
    history = api.get(
        "/v1/files", params={"path": "art/MAP.blend"}, headers=auth(b["token"])
    ).json()["files"]
    assert [f["version"] for f in history] == [2, 1]
    assert len(api.get("/v1/files", headers=auth(a["token"])).json()["files"]) == 1


def test_reservations_protect_explicit_publication(api, team):
    a, b, _ = team
    up = upload(api, a, b"test")
    append(api, a, up["id"], b"test").raise_for_status()
    claim(api, b, start(api, b), ["ART/map.blend"])
    assert commit(api, a, up["id"]).status_code == 409


def test_cleanup_expired_upload_and_chunk_limit(api, team):
    a, b, _ = team
    uid = upload(api, a, b"x")["id"]
    assert append(api, a, uid, b"x" * (CHUNK_BYTES + 1)).status_code == 413
    append(api, a, uid, b"x").raise_for_status()
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now + 86401
    assert commit(api, a, uid).status_code == 404
    assert publish(api, b, b"")["version"] == 1
    assert not (store.objects / uid).exists()
    assert api.get("/v1/state", headers=auth(b["token"])).json()["storage"]["reserved"] == 0


@pytest.mark.parametrize("path", ["../escape", ".git/config", "/tmp/file", "model:bad"])
def test_server_rejects_bad_paths(api, team, path):
    assert (
        api.post(
            "/v1/uploads",
            headers=auth(team[0]["token"]),
            json={"size": 1, "path": path, "sha256": "a" * 64},
        ).status_code
        == 422
    )
