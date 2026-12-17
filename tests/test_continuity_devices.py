"""Device approval is independent of ending an agent turn or doing work."""

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from conftest import auth
from test_pairing import link, redeem

from angysync.bridge import Keeper
from angysync.store import digest, issue


def enroll(api, member, folders=None):
    agent = redeem(api, link(api, member)).raise_for_status().json()
    secret = issue("device")
    headers = auth(agent["token"])
    room = api.get("/v1/state", headers=headers).json()["room"]["id"]
    pending = (
        api.post(
            f"/v1/jobs/{agent['id']}/devices",
            headers=headers,
            json={
                "room": room,
                "name": "Desk",
                "folders": folders or ["src"],
                "proof": digest(secret),
                "fingerprint": "a" * 64,
            },
        )
        .raise_for_status()
        .json()
    )
    assert secret not in str(pending)
    return agent, secret, pending["id"], room


def refresh(api, device, secret, room, fingerprint="a" * 64):
    next_key = issue("device")
    result = api.post(
        "/v1/devices/resume",
        json={
            "device": device,
            "secret": secret,
            "proof": digest(next_key),
            "room": room,
            "fingerprint": fingerprint,
        },
    )
    return result, next_key


def test_no_inherited_trust_or_task(api, team):
    owner, guest, _ = team
    agent, key, device, room = enroll(api, owner)
    member = auth(owner["token"])
    address = "/v1/devices/" + device
    assert refresh(api, device, key, room)[0].status_code == 401
    assert api.post(address + "/approve", headers=auth(agent["token"])).status_code == 403
    assert api.post(address + "/approve", headers=auth(guest["token"])).status_code == 404
    api.post(address + "/approve", headers=member).raise_for_status()
    api.post(f"/v1/jobs/{agent['id']}/finish", headers=auth(agent["token"])).raise_for_status()
    old = api.app.state.store.clock()
    api.app.state.store.clock = lambda: old + 86401
    assert refresh(api, device, key, room, "b" * 64)[0].status_code == 401
    assert refresh(api, device, key, "c" * 24)[0].status_code == 401
    response, next_key = refresh(api, device, key, room)
    new = response.raise_for_status().json()
    assert new["id"] != agent["id"] and new["room"] == room
    assert refresh(api, device, key, room)[0].status_code == 401
    assert api.get("/v1/state", headers=auth(new["token"])).json()["leases"] == []
    assert api.get("/v1/files", headers=auth(new["token"])).status_code == 403
    api.delete(address, headers=member).raise_for_status()
    assert api.get("/v1/state", headers=auth(new["token"])).status_code == 401
    assert refresh(api, device, next_key, room)[0].status_code == 401


@pytest.mark.parametrize("lost", ["age", "membership"])
def test_grant_expiry(api, team, lost):
    owner, guest, _ = team
    _, key, device, room = enroll(api, guest)
    api.post("/v1/devices/" + device + "/approve", headers=auth(guest["token"])).raise_for_status()
    if lost == "age":
        old = api.app.state.store.clock()
        api.app.state.store.clock = lambda: old + 31 * 86400
    else:
        api.delete("/v1/members/" + guest["id"], headers=auth(owner["token"])).raise_for_status()
    assert refresh(api, device, key, room)[0].status_code == 401


def test_idle_bridge_keeps_presence_but_drops_stale_leases():
    class Clock:
        now = 0

        def __init__(self):
            self.beats = []
            self.sync = []

        def wait(self, step):
            self.now += step
            return self.now > 3700

        def is_set(self):
            return False

        def post(self, path, **body):
            if path.endswith("/sync"):
                self.sync.append(self.now)
                return {"requests": [], "reserved": 0}
            self.beats.append((self.now, body["leases"]))
            return {"renewed": body["leases"]}

    timer = Clock()
    keeper = Keeper(timer)
    keeper.stop = timer
    with patch("angysync.bridge.time.monotonic", side_effect=lambda: timer.now):
        keeper.touch("example", ["file"])
        keeper.run()
    assert timer.sync[-1] > 3680 and timer.beats[-1][0] > 3680
    assert any(ids for _, ids in timer.beats)
    assert not any(ids for when, ids in timer.beats if when >= 300)


@pytest.mark.skipif(os.name != "nt", reason="Windows volume serial representation")
def test_windows_folder_identity_survives_a_runtime_change(tmp_path, monkeypatch):
    from angysync.device_client import folder_id

    src = tmp_path / "src"
    src.mkdir()
    expected = folder_id(tmp_path, ["src"])
    original = Path.stat

    def alternate_runtime(path, *, follow_symlinks=True):
        current = original(path, follow_symlinks=follow_symlinks)
        if not follow_symlinks or path != src:
            return current
        # On Windows Python 3.11 exposed only the low 32 bits of st_dev.
        serial = current.st_dev
        other = serial & 0xFFFFFFFF if serial > 0xFFFFFFFF else serial | (1 << 40)
        return SimpleNamespace(st_mode=current.st_mode, st_dev=other, st_ino=current.st_ino)

    with monkeypatch.context() as changes:
        changes.setattr(Path, "stat", alternate_runtime)
        assert folder_id(tmp_path, ["src"]) == expected
    src.rename(tmp_path / "old")
    src.mkdir()
    assert folder_id(tmp_path, ["src"]) != expected


def test_local_registration_does_not_follow_swapped_directories(api, team, tmp_path, monkeypatch):
    import json

    from angysync.client import Binding, Client, Problem, private_write
    from angysync.device_client import remember, resolve_device
    from angysync.paired import _file

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "config"))
    root = tmp_path / "work"
    src = root / "src"
    src.mkdir(parents=True)
    owner = team[0]
    job = redeem(api, link(api, owner)).json()
    client = Client(Binding(root, "http://localhost", job["token"]), api)
    private_write(
        _file(root),
        json.dumps(
            {
                "client": "codex",
                "server": "http://localhost",
                "token": job["token"],
                "job": job["id"],
            }
        ),
    )
    info = remember(client, job["id"], "Desk", ["src"])
    assert str(root) not in str(info)
    api.post(
        "/v1/devices/" + info["id"] + "/approve", headers=auth(owner["token"])
    ).raise_for_status()
    client.post("/jobs/" + job["id"] + "/finish")
    binding, task = resolve_device(root, http=api)
    assert task != job["id"] and binding.token != job["token"]
    assert not list(root.glob("*.json"))
    src.rename(root / "renamed")
    src.mkdir()
    with pytest.raises(Problem, match="folder"):
        resolve_device(root, http=api)
