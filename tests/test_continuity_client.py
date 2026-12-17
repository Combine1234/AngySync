"""Two actual folder trees, one in-process server, independent agent grants."""

import json
import subprocess

import pytest
from conftest import auth
from test_continuity_drafts import act, build, show
from test_pairing import link, redeem

from angysync.client import Binding, Client, Problem, private_write
from angysync.device_client import remember, verify_client
from angysync.paired import _file


def setup(api, root, member):
    root.mkdir()
    (root / "src").mkdir()
    agent = redeem(api, link(api, member)).json()
    client = Client(Binding(root, "http://localhost", agent["token"]), api)
    private_write(
        _file(root),
        json.dumps(
            {
                "job": agent["id"],
                "server": "http://localhost",
                "token": agent["token"],
                "client": "codex",
            }
        ),
    )
    verify_client(client, agent["id"])
    grant = remember(client, agent["id"], "Laptop", ["src"])
    headers = auth(member["token"])
    api.post(f"/v1/devices/{grant['id']}/approve", headers=headers).raise_for_status()
    return {
        "job": agent["id"],
        "member": headers,
        "agent": client.headers,
        "client": client,
        "root": root,
    }


def test_watcher_and_receiver(api, team, monkeypatch, tmp_path):
    from angysync.draft_client import DraftWatcher

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))
    a, b = [setup(api, tmp_path / f"computer{i}", m) for i, m in enumerate(team[:2])]
    sender = DraftWatcher(a["client"], a["job"])
    receiver = DraftWatcher(b["client"], b["job"])
    (a["root"] / "src/api.py").write_text("x=1")
    (a["root"] / "src/test_api.py").write_text("assert x")
    (a["root"] / "src/other.py").write_text("not selected")
    build(api, a).raise_for_status()
    assert sender.tick()["status"] == "settling"
    assert sender.tick(force=True)["status"] == "saved"
    task = show(api, a)
    assert len(task["files"]) == 2 and task["batch"]
    (a["root"] / "src/api.py").write_text("x=42")
    assert sender.tick(force=True)["status"] == "saved"
    task = show(api, b)
    act(api, a, task, "pause").raise_for_status()
    act(api, b, show(api, b), "take").raise_for_status()
    arriving = b["root"] / "src/api.py"
    arriving.write_text("local work")
    with pytest.raises(Problem):
        receiver.tick(force=True)
    assert arriving.read_text() == "local work"
    assert show(api, a)["holder"] == a["job"]
    arriving.rename(arriving.with_name("local.py"))
    assert receiver.tick(force=True)["status"] == "accepted"
    assert arriving.read_text() == "x=42"
    assert (b["root"] / "src/test_api.py").read_text() == "assert x"
    assert not (b["root"] / "src/other.py").exists()
    (a["root"] / "src/api.py").write_text("x=0")
    assert sender.tick(force=True)["status"] == "idle"
    assert arriving.read_text() == "x=42"
    assert (a["root"] / "src/api.py").read_text() == "x=0"
    (b["root"] / "src/api.py").write_text("x=43")
    assert receiver.tick(force=True)["status"] == "saved"
    ready = show(api, b)
    assert len(act(api, b, ready, "publish", goal=0).json()["published"]) == 2


def test_watcher_filters_private_changes_and_links(api, team, monkeypatch, tmp_path):
    from angysync.draft_client import DraftWatcher

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))
    a = setup(api, tmp_path / "folder", team[0])
    root = a["root"]
    watcher = DraftWatcher(a["client"], a["job"])
    selected = root / "src/api.py"
    build(api, a, paths=["src/api.py"]).raise_for_status()
    selected.write_text('password="never-send-this-secret"')
    with pytest.raises(Problem):
        watcher.tick(force=True)
    assert not show(api, a)["batch"]
    selected.write_text("public")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("src/api.py\n")
    with pytest.raises(Problem):
        watcher.tick(force=True)
    (root / ".gitignore").write_text("")
    other = tmp_path / "external.txt"
    other.write_text("external")
    selected.unlink()
    selected.hardlink_to(other)
    with pytest.raises(Problem):
        watcher.tick(force=True)
    assert not show(api, a)["batch"]
    assert "external" not in str(show(api, a))
