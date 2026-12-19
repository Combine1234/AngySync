"""No device or asynchronous writer inherits more authority on retries."""

import json

import pytest
from conftest import auth, workspace
from test_continuity_client import setup
from test_continuity_devices import enroll, refresh
from test_continuity_drafts import FILES, act, build, device, manifest, put, show
from test_pairing import link, redeem

from angysync.client import Binding, Client, Problem, save_binding
from angysync.paired import _file


def test_room_removal_rejects_delayed_batches_and_restoring_does_not_restore_device(api, team):
    owner = team[0]
    user, key, uid, room = enroll(api, owner)
    human = auth(owner["token"])
    api.post("/v1/devices/" + uid + "/approve", headers=human).raise_for_status()
    a = dict(agent=auth(user["token"]), job=user["id"], member=human)
    task = put(api, a, build(api, a).json(), FILES).raise_for_status().json()
    unused = link(api, owner)
    store = api.app.state.store
    with store.db(write=True) as db:
        db.execute(
            "INSERT INTO workspace_trash VALUES(?,?,?,?)",
            (room, owner["id"], store.clock(), store.clock() + 3600),
        )
    assert api.get("/v1/brief", headers=human).status_code == 410
    assert api.get("/v1/brief", headers=a["agent"]).status_code == 401
    assert refresh(api, uid, key, room)[0].status_code == 401
    with store.db(write=True) as db:
        db.execute("DELETE FROM workspace_trash WHERE room=?", (room,))
    assert refresh(api, uid, key, room)[0].status_code == 401
    assert redeem(api, unused).status_code == 403
    assert show(api, a)["state"] == "paused" and not show(api, a)["reserved"]
    assert (
        api.post(
            f"/v1/jobs/{a['job']}/drafts/{task['id']}/batch",
            headers=a["agent"],
            json={"revision": task["revision"], "files": manifest(FILES)},
        ).status_code
        == 401
    )


def test_real_workspace_trash_restores_draft_and_purges_device_and_content(api, team):
    from test_continuity import decide, propose
    from test_workspace_trash import action, remove

    from angysync.workspace_trash import RETENTION, sweep

    owner = team[0]
    person = device(api, owner)
    goal = propose(api, owner, title="Review upload").raise_for_status().json()
    decide(api, owner, goal["id"], "approve").raise_for_status()
    draft = put(api, person, build(api, person).json(), FILES).raise_for_status().json()
    remove(api, owner, owner)
    assert api.get("/v1/brief", headers=person["agent"]).status_code == 401
    action(api, owner, owner, "restore").raise_for_status()
    restored = api.get("/v1/brief", headers=person["member"]).raise_for_status().json()
    assert restored["goal"]["title"] == "Review upload" and not restored["devices"]
    assert restored["drafts"][0]["batch"] == draft["batch"]
    assert restored["drafts"][0]["state"] == "paused"
    remove(api, owner, owner)
    store = api.app.state.store
    after = store.clock() + RETENTION + 1
    store.clock = lambda: after
    sweep(store)
    with store.db() as db:
        for table in (
            "rooms",
            "workspace_drafts",
            "draft_blobs",
            "trusted_devices",
            "goal_proposals",
        ):
            key = "id" if table == "rooms" else "room"
            assert not db.execute(
                f"SELECT 1 FROM {table} WHERE {key}=?", (owner["room"],)
            ).fetchone()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_selected_job_is_required_even_for_its_own_member(api, team):
    a = device(api, team[0])
    selected = build(api, a).raise_for_status().json()
    url = f"/v1/jobs/{a['job']}/drafts"
    assert api.get(url, headers=a["member"]).status_code == 403
    assert (
        api.post(
            url + "/" + selected["id"] + "/batch",
            headers=a["member"],
            json={"revision": selected["revision"], "files": manifest(FILES)},
        ).status_code
        == 403
    )
    assert show(api, a)["batch"] is None


def test_another_room_with_the_same_name_cannot_receive_a_local_edit(
    api, team, tmp_path, monkeypatch
):
    from angysync.device_client import check_member_binding, verify_client

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "secret"))
    first = setup(api, tmp_path / "project", team[0])
    second = workspace(api, "Studio", "Mai")
    binding = Binding(first["root"], "http://localhost", second["token"])
    save_binding(binding, room=second["room"], name=second["name"])
    with pytest.raises(Problem, match="mismatch"):
        check_member_binding(first["root"])
    with pytest.raises(Problem, match="mismatch"):
        verify_client(first["client"], first["job"])
    assert not api.get("/v1/state", headers=auth(second["token"])).json()["leases"]


def test_lost_rotation_response_survives_another_interruption(api, team, tmp_path, monkeypatch):
    from angysync.device_client import resolve_device

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "secret"))
    a = setup(api, tmp_path / "project", team[0])
    a["client"].post("/jobs/" + a["job"] + "/finish")
    send = Client.post

    def lose(client, path, **data):
        if path == "/devices/resume":
            send(client, path, **data)
            raise Problem("Offline")
        return send(client, path, **data)

    with monkeypatch.context() as patch:
        patch.setattr(Client, "post", lose)
        with pytest.raises(Problem, match="Offline"):
            resolve_device(a["root"], http=api)
        patch.setattr(
            Client, "post", lambda *args, **kwargs: (_ for _ in ()).throw(Problem("Offline"))
        )
        with pytest.raises(Problem, match="Offline"):
            resolve_device(a["root"], http=api)
    binding, job = resolve_device(a["root"], http=api)
    assert job != a["job"] and binding.token
    data = json.loads(_file(a["root"]).read_text("utf8"))
    assert "pending" not in data["device_grant"]


def test_late_receiver_cannot_hide_a_running_upload(api, team):
    user = device(api, team[0])
    task = put(api, user, build(api, user).json(), FILES).raise_for_status().json()
    another = device(api, team[1])
    partial = {**FILES, "src/api.py": b"new", "src/test_api.py": b"new test"}
    assert put(api, user, task, partial, complete=False).status_code == 409
    now = api.app.state.store.clock()
    api.app.state.store.clock = lambda: now + 121
    late = show(api, another)
    assert late["batch"] == task["batch"] and late["pending"] == 1
    act(api, another, late, "take").raise_for_status()
    assert show(api, user)["transferring"] and show(api, user)["pending"] == 1


def test_map_and_brief_share_presence_separate_from_activity(api, team):
    a = device(api, team[0])
    store = api.app.state.store
    now = store.clock()
    api.post(f"/v1/jobs/{a['job']}/sync", headers=a["agent"]).raise_for_status()
    seen = None
    for delta, status in [(1, "online"), (44, "online"), (46, "late"), (91, "offline")]:
        store.clock = lambda delta=delta: now + delta
        api.post(
            f"/v1/jobs/{a['job']}/heartbeat", headers=a["agent"], json={"leases": []}
        ).raise_for_status()
        job = api.get("/v1/state", headers=a["member"]).json()["jobs"][0]
        brief = api.get("/v1/brief", headers=a["member"]).json()["active"][0]
        assert job["connection"] == brief["connection"] == status
        assert job["last_activity"] == brief["last_activity"]
        if seen is not None:
            assert job["last_activity"] == seen
        seen = job["last_activity"]
    assert seen is not None


def test_approval_explicitly_selects_the_installed_client(tmp_path, monkeypatch):
    import sys

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))

    from angysync.tracking import configure_flow

    project = tmp_path / "checkout"
    project.mkdir()
    folder = tmp_path / "virtual environment"
    folder.mkdir()
    interpreter = folder / "python.exe"
    interpreter.touch()
    import os

    (folder / ("angysync.exe" if os.name == "nt" else "angysync")).touch()
    monkeypatch.setattr(sys, "executable", str(interpreter))
    monkeypatch.setattr(sys, "prefix", str(folder))
    path = project / configure_flow(project, "codex")
    config = json.loads(path.read_text(encoding="utf8"))
    cmd = config["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
    assert str(interpreter) in cmd and "-I -m angysync flow-hook codex" in cmd
    configure_flow(project, "codex", remove=True)
    assert "flow-hook" not in path.read_text(encoding="utf8")


def test_bridge_tolerates_an_offline_reopen_and_does_not_reassign(tmp_path, monkeypatch, api, team):
    from angysync.device_client import resolve_device

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "credentials"))
    a = setup(api, tmp_path / "original", team[0])
    before = _file(a["root"]).read_bytes()

    def unavailable(*args, **kwargs):
        raise Problem("Could not reach the provider")

    with monkeypatch.context() as patch:
        patch.setattr(Client, "get", unavailable)
        binding, job = resolve_device(a["root"], http=api, offline_start=True)
        assert job == a["job"] and binding.token
    assert _file(a["root"]).read_bytes() == before
    assert not api.get("/v1/state", headers=a["member"]).json()["leases"]
