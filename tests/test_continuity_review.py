"""Regression checks for concurrent edits, lifecycle boundaries and selection privacy."""

import os

import pytest
from conftest import auth, workspace
from test_continuity import brief, decide, propose
from test_continuity_client import setup
from test_continuity_devices import enroll, refresh
from test_continuity_drafts import FILES, accept, act, build, device, put, show
from test_continuity_git import git, seed
from test_files import append, commit, upload

from angysync.client import Binding, Problem, save_binding
from angysync.device_client import context_message
from angysync.draft_checkout import install_set, staged_set, verify_destination
from angysync.draft_client import DraftWatcher
from angysync.draft_rules import as_source, checksum
from angysync.flow_text import WITHHELD, shared_text


def test_receiver_must_finish_installing_before_the_brief_says_ready(
    api, team, monkeypatch, tmp_path
):
    from angysync import draft_client

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))
    sender = device(api, team[0])
    receiver = setup(api, tmp_path / "receiving", team[1])
    task = put(api, sender, build(api, sender).json(), FILES).raise_for_status().json()
    paused = act(api, sender, task, "pause").raise_for_status().json()
    act(api, receiver, paused, "take").raise_for_status()
    watcher = DraftWatcher(receiver["client"], receiver["job"])
    seen = []

    def delayed_install(*args):
        held = show(api, receiver)
        assert held["holder"] == receiver["job"] and held["warning"] == "installing"
        assert "installing" in context_message(brief(api, team[1]))
        assert not (receiver["root"] / "src/api.py").exists()
        assert act(api, receiver, held, "publish", goal=0).status_code == 409
        assert act(api, receiver, held, "pause").status_code == 409
        seen.append(held["batch"])
        install_set(*args)

    monkeypatch.setattr(draft_client, "install_set", delayed_install)
    assert watcher.tick(force=True)["status"] == "accepted"
    assert seen == [paused["batch"]]
    assert not show(api, receiver)["warning"]
    for name, content in FILES.items():
        assert (receiver["root"] / name).read_bytes() == content
    (receiver["root"] / "src/api.py").write_bytes(b"def upload(): return True")
    assert watcher.tick(force=True)["status"] == "saved"
    assert show(api, receiver)["batch"] != paused["batch"]


@pytest.mark.parametrize("endpoint", ["accept", "ready"])
def test_interrupted_install_confirmation_recovers_without_replacing_edits(
    api, team, monkeypatch, tmp_path, endpoint
):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))
    a = device(api, team[0])
    b = setup(api, tmp_path / "receiver", team[1])
    task = put(api, a, build(api, a).json(), FILES).raise_for_status().json()
    paused = act(api, a, task, "pause").raise_for_status().json()
    act(api, b, paused, "take").raise_for_status()
    client = b["client"]
    original_post = client.post

    def disconnect(path, **payload):
        if endpoint == "ready" and path.endswith("/warning"):
            raise Problem("Connection interrupted during confirmation")
        result = original_post(path, **payload)
        if endpoint == "accept" and path.endswith("/accept"):
            raise Problem("Connection interrupted during acceptance")
        return result

    receiving = b["root"] / "src/api.py"
    with monkeypatch.context() as patch:
        patch.setattr(client, "post", disconnect)
        with pytest.raises(Problem, match="interrupted"):
            DraftWatcher(client, b["job"]).tick(force=True)
    waiting = show(api, b)
    assert waiting["holder"] == b["job"] and waiting["warning"] == "installing"
    assert act(api, b, waiting, "publish", goal=0).status_code == 409
    resumed = act(api, b, waiting, "resume").raise_for_status().json()
    assert resumed["warning"] == "installing"
    if endpoint == "ready":
        assert receiving.read_bytes() == FILES["src/api.py"]
        receiving.write_bytes(b"def upload(): return 42")
    else:
        assert not receiving.exists()
    watcher = DraftWatcher(client, b["job"])
    watcher.tick(force=True)
    assert not show(api, b)["warning"]
    assert (b["root"] / "src/test_api.py").read_bytes() == FILES["src/test_api.py"]
    if endpoint == "ready":
        assert receiving.read_bytes() == b"def upload(): return 42"
        assert show(api, b)["batch"] != paused["batch"]
    else:
        assert receiving.read_bytes() == FILES["src/api.py"]
        assert show(api, b)["batch"] == paused["batch"]


def test_brief_never_marks_hidden_changes_read(api, team):
    owner = team[0]
    for n in range(15):
        propose(api, owner, title=f"Approach {n}").raise_for_status()
    first = brief(api, owner)
    assert len(first["changes"]) == 12
    api.post(
        "/v1/brief/seen", json={"through": first["cursor"]}, headers=auth(owner["token"])
    ).raise_for_status()
    second = brief(api, owner)
    assert len(second["changes"]) >= 3
    assert {e["id"] for e in first["changes"]}.isdisjoint(e["id"] for e in second["changes"])
    assert first["more_changes"] and not second["more_changes"]


def test_ballot_removal_after_close_cannot_modify_the_result(api, team):
    owner, yes, _ = team
    uid = propose(api, owner).json()["id"]
    decide(api, owner, uid, "vote").raise_for_status()
    for voter in (owner, yes):
        decide(api, voter, uid, "yes").raise_for_status()
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now + 90000
    api.delete("/v1/members/" + yes["id"], headers=auth(owner["token"])).raise_for_status()
    assert brief(api, owner)["goal"]["id"] == uid


def test_removing_last_abstention_settles_before_another_removal(api, team):
    owner, yes, abstain = team
    uid = propose(api, owner).json()["id"]
    decide(api, owner, uid, "vote").raise_for_status()
    decide(api, owner, uid, "no").raise_for_status()
    decide(api, yes, uid, "yes").raise_for_status()
    api.delete("/v1/members/" + abstain["id"], headers=auth(owner["token"])).raise_for_status()
    with api.app.state.store.db() as db:
        assert (
            db.execute("SELECT state FROM goal_proposals WHERE id=?", (uid,)).fetchone()[0]
            == "rejected"
        )


@pytest.mark.parametrize("action,expected", [("finish", 200), ("disconnect", 401)])
def test_member_finishing_and_disconnecting_are_separate(api, team, action, expected):
    owner = team[0]
    agent, key, uid, room = enroll(api, owner)
    member = auth(owner["token"])
    api.post(f"/v1/devices/{uid}/approve", headers=member).raise_for_status()
    if action == "disconnect":
        assert (
            api.post(f"/v1/jobs/{agent['id']}/disconnect", headers=auth(agent["token"])).status_code
            == 403
        )
    api.post(f"/v1/jobs/{agent['id']}/{action}", headers=member).raise_for_status()
    assert api.get("/v1/state", headers=auth(agent["token"])).status_code == 401
    assert refresh(api, uid, key, room)[0].status_code == expected


@pytest.mark.parametrize("race", [False, True])
def test_no_adoption_on_stale_studio_base(api, team, race):
    first, second = [device(api, member) for member in team[:2]]
    task = put(api, first, build(api, first).json(), FILES).raise_for_status().json()
    paused = act(api, first, task, "pause").raise_for_status().json()
    if race:
        act(api, second, paused, "take").raise_for_status()
    data = b"Published by a third person"
    uid = upload(api, team[2], data, path="src/api.py")["id"]
    append(api, team[2], uid, data).raise_for_status()
    commit(api, team[2], uid).raise_for_status()
    response = accept(api, second, paused) if race else act(api, second, paused, "take")
    assert response.status_code == 409
    assert act(api, first, paused, "resume").status_code == 409
    assert show(api, first)["holder"] == first["job"]
    assert not api.get("/v1/state", headers=first["member"]).json()["leases"]


@pytest.mark.parametrize(
    "line",
    [
        'DB_PASSWORD = "example-value"',
        '"AWS_SECRET_ACCESS_KEY": "example-value"',
        "CLIENT_SECRET: example-value",
        'GITHUB_TOKEN="example-value"',
        "export MY_APP_API_KEY=example-value",
        "SERVICE_PRIVATE_KEY: example-value",
    ],
)
def test_credential_identifiers_are_withheld_before_sync_or_flow(line):
    with pytest.raises(ValueError, match="Sensitive"):
        as_source(line.encode())
    assert shared_text(line) == WITHHELD


def test_running_watcher_rejects_nested_project_change(api, team, tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "credentials"))
    a = setup(api, tmp_path / "a", team[0])
    watcher = DraftWatcher(a["client"], a["job"])
    build(api, a, paths=["src/api.py"]).raise_for_status()
    (a["root"] / "src/api.py").write_bytes(b"original")
    assert watcher.tick(force=True)["status"] == "saved"
    original = show(api, a)["batch"]
    other = workspace(api, "Second", "Person")
    binding = Binding(a["root"] / "src", "http://localhost", other["token"])
    save_binding(binding, room=other["room"], name=other["name"])
    (a["root"] / "src/api.py").write_bytes(b"new file in other project")
    with pytest.raises(Problem, match=r"mismatch|project"):
        watcher.tick(force=True)
    assert show(api, a)["batch"] == original


def handoff(name="src/api.py", commit=None):
    data = b"new data\n"
    return dict(
        id="a" * 24,
        batch="b" * 24,
        git=commit,
        paths={name: {"sha256": None}},
        files=[dict(path=name, size=len(data), sha256=checksum(data))],
    ), data


@pytest.mark.parametrize("edit", ["deleted", "staged", "staged_late", "deleted_late"])
def test_receiver_local_index_and_deletions_survive(tmp_path, monkeypatch, edit):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "credentials"))
    root = tmp_path / "checkout"
    (root / "src").mkdir(parents=True)
    task, data = handoff(commit=seed(root))
    path = root / "src/api.py"
    original = path.read_bytes()

    def change():
        if edit.startswith("deleted"):
            path.unlink()
        else:
            path.write_bytes(b"uncommitted\n")
            git(root, "add", "src/api.py")
            path.write_bytes(original)

    if edit.endswith("_late"):
        folder, originals = staged_set(root, task, ["src"], lambda sha: data)
        change()
        with pytest.raises(Problem):
            install_set(root, task, folder, originals)
    else:
        change()
        with pytest.raises(Problem):
            staged_set(root, task, ["src"], lambda sha: data)
    if edit.startswith("deleted"):
        assert not path.exists()
    else:
        assert path.read_bytes() == original
        assert git(root, "show", ":src/api.py") == b"uncommitted"


def test_clean_windows_line_endings_without_executing_filters(tmp_path):
    (tmp_path / "src").mkdir()
    seed(tmp_path)
    (tmp_path / ".gitattributes").write_bytes(b"*.py text eol=crlf\n")
    git(tmp_path, "add", ".gitattributes")
    git(tmp_path, "commit", "-qm", "windows endings")
    original = b"clean baseline\r\n"
    (tmp_path / "src/api.py").write_bytes(original)
    head = git(tmp_path, "rev-parse", "HEAD").decode()
    assert verify_destination(tmp_path, "src/api.py", {"sha256": None}, "other", head) == original
    (tmp_path / "src/api.py").write_bytes(b"local change\r\n")
    with pytest.raises(Problem):
        verify_destination(tmp_path, "src/api.py", {"sha256": None}, "other", head)


def test_failed_flush_never_leaves_a_partial_new_destination(tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "credentials"))
    root = tmp_path / "checkout"
    (root / "src").mkdir(parents=True)
    task, data = handoff()
    folder, originals = staged_set(root, task, ["src"], lambda sha: data)

    def full(_fd):
        raise OSError("simulated disk full")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", full)
        with pytest.raises(OSError):
            install_set(root, task, folder, originals)
    assert not list((root / "src").iterdir())
    install_set(root, task, folder, originals)
    assert (root / "src/api.py").read_bytes() == data
