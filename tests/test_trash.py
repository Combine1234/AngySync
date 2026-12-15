"""Shared file trash moves a complete version history and keeps the storage bill intact."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from conftest import auth, claim, start, workspace
from test_files import publish, upload
from test_pairing import link, redeem


def move(api, user, file):
    return api.post("/v1/files/" + file["id"] + "/trash", headers=auth(user["token"]))


def trash(api, user):
    return api.get("/v1/trash", headers=auth(user["token"])).raise_for_status().json()["files"]


def files(api, user, **params):
    return (
        api.get("/v1/files", params=params, headers=auth(user["token"])).raise_for_status().json()
    )


def test_hosted_storage_and_flow_follow_the_whole_trash_lifecycle(api, team):
    owner, member, _ = team
    api.app.state.store.hosted = True
    api.app.state.store.quota = 8
    version = publish(api, owner, b"12345678")
    headers = auth(owner["token"])

    def event():
        response = api.get("/v1/flow", headers=auth(member["token"]), params={"kind": "file"})
        (item,) = response.raise_for_status().json()["events"]
        return item

    original = event()
    assert original["file_id"] == version["id"]
    entry = "/v1/trash/" + move(api, owner, version).raise_for_status().json()["id"]
    hidden = event()
    assert hidden["id"] == original["id"] and hidden["file_id"] is hidden["path"] is None
    assert files(api, member)["storage"]["used"] == 8
    assert (
        api.post(
            "/v1/uploads", headers=headers, json={"path": "new.txt", "size": 1, "sha256": "a" * 64}
        ).status_code
        == 413
    )
    api.post(entry + "/restore", headers=headers).raise_for_status()
    assert event() == original
    new_entry = "/v1/trash/" + move(api, owner, version).raise_for_status().json()["id"]
    api.delete(new_entry, headers=headers).raise_for_status()
    assert event()["file_id"] is None
    assert files(api, member)["storage"]["used"] == 0


def test_recover_full_history_without_reusing_stale_confirmations(api, team):
    owner, user, _ = team
    v1 = publish(api, user, b"first")
    v2 = publish(api, user, b"second", base=1)
    assert move(api, owner, v1).status_code == 409
    assert files(api, user)["files"][0]["can_manage"]
    moved = move(api, user, v2).raise_for_status().json()
    assert not files(api, owner)["files"]
    assert not files(api, user, path="ART/map.blend")["files"]
    assert files(api, owner)["trash_count"] == 1
    assert files(api, owner)["storage"]["used"] == 11
    for v in (v1, v2):
        assert api.get("/v1/files/" + v["id"], headers=auth(owner["token"])).status_code == 404
    (item,) = trash(api, owner)
    assert item["id"] == moved["id"] and item["can_manage"]
    assert item["versions"] == 2 and item["size"] == 11 and item["deleted_by"] == user["display"]
    stale = "/v1/trash/" + item["id"]
    api.post(stale + "/restore", headers=auth(user["token"])).raise_for_status()
    assert not trash(api, user)
    assert [f["id"] for f in files(api, owner, path=v2["path"])["files"]] == [v2["id"], v1["id"]]
    assert api.get("/v1/files/" + v1["id"], headers=auth(user["token"])).content == b"first"
    again = move(api, user, v2).raise_for_status().json()
    assert again["id"] != item["id"]
    assert api.delete(stale, headers=auth(owner["token"])).status_code == 404
    api.delete("/v1/trash/" + again["id"], headers=auth(user["token"])).raise_for_status()
    assert not trash(api, owner)
    assert files(api, owner)["storage"]["used"] == 0
    for v in (v1, v2):
        assert not (api.app.state.store.objects / v["id"]).exists()


def test_trash_requires_all_versions_or_owner_and_project_membership(api, team):
    owner, user, peer = team
    outside = workspace(api, "Other")
    paired = redeem(api, link(api, owner)).json()
    publish(api, peer, b"old")
    changed = publish(api, user, b"mixed", base=1)
    assert not files(api, user)["files"][0]["can_manage"]
    assert move(api, user, changed).status_code == 403
    assert move(api, outside, changed).status_code == 404
    assert move(api, paired, changed).status_code == 403
    assert api.get("/v1/trash", headers=auth(paired["token"])).status_code == 403
    claim(api, peer, start(api, peer), [changed["path"]])
    assert move(api, owner, changed).status_code == 409
    job = api.get("/v1/state", headers=auth(peer["token"])).json()["leases"][0]["job"]
    api.post(f"/v1/jobs/{job}/finish", headers=auth(peer["token"])).raise_for_status()
    entry = move(api, owner, changed).raise_for_status().json()
    path = "/v1/trash/" + entry["id"]
    assert not trash(api, outside)
    assert not trash(api, user)[0]["can_manage"]
    for who, code in [(outside, 404), (user, 403), (peer, 403), (paired, 403)]:
        assert api.post(path + "/restore", headers=auth(who["token"])).status_code == code
        assert api.delete(path, headers=auth(who["token"])).status_code == code
    assert api.delete("/v1/trash/" + changed["id"], headers=auth(owner["token"])).status_code == 404
    assert len(trash(api, owner)) == 1


def test_restore_conflict_quota_and_overlapping_upload(api, team):
    owner, user, _ = team
    store = api.app.state.store
    store.quota = 8
    first = publish(api, owner, b"data")
    pending = upload(api, user, b"x", base=1)
    assert move(api, owner, first).status_code == 409
    api.delete("/v1/uploads/" + pending["id"], headers=auth(user["token"])).raise_for_status()
    path = "/v1/trash/" + move(api, owner, first).raise_for_status().json()["id"]
    assert (
        api.post(
            "/v1/uploads",
            headers=auth(owner["token"]),
            json={"path": "test", "size": 5, "sha256": "b" * 64},
        ).status_code
        == 413
    )
    second = publish(api, user, b"new!")
    assert api.post(path + "/restore", headers=auth(owner["token"])).status_code == 409
    assert files(api, user)["files"][0]["id"] == second["id"]
    move(api, user, second).raise_for_status()
    assert len(trash(api, owner)) == 2
    api.post(path + "/restore", headers=auth(owner["token"])).raise_for_status()
    assert files(api, owner)["files"][0]["id"] == first["id"]
    assert trash(api, owner)[0]["size"] == 4


def test_locked_object_can_be_retried_but_never_half_restored(api, team, monkeypatch):
    owner = team[0]
    publish(api, owner, b"one")
    second = publish(api, owner, b"two", base=1)
    path = "/v1/trash/" + move(api, owner, second).raise_for_status().json()["id"]
    unlink = Path.unlink

    def locked(self, **kwargs):
        if self.name == second["id"]:
            raise PermissionError("read in progress")
        return unlink(self, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", locked)
        assert api.delete(path, headers=auth(owner["token"])).status_code == 409
        assert trash(api, owner)[0]["purging"]
        assert api.post(path + "/restore", headers=auth(owner["token"])).status_code == 409
    api.delete(path, headers=auth(owner["token"])).raise_for_status()
    assert not trash(api, owner)


def test_restore_and_purge_cannot_both_win(api, team):
    owner = team[0]
    data = publish(api, owner, b"original")
    path = "/v1/trash/" + move(api, owner, data).raise_for_status().json()["id"]
    with ThreadPoolExecutor(2) as pool:
        restore = pool.submit(api.post, path + "/restore", headers=auth(owner["token"]))
        purge = pool.submit(api.delete, path, headers=auth(owner["token"]))
        assert restore.result().is_success != purge.result().is_success
    obj = api.app.state.store.objects / data["id"]
    assert obj.exists() == bool(files(api, owner)["files"]) == restore.result().is_success
