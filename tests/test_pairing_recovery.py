"""A failed pairing leaves nothing behind, and a paired agent can use the edit guard."""

import importlib.metadata
import json
import sys
import tomllib
from types import SimpleNamespace

import httpx
import pytest
from conftest import auth, claim, start, workspace
from test_network import command, live  # noqa: F401
from test_pairing import link, redeem

from angysync import paired
from angysync.client import Binding, Client, Problem, save_binding
from angysync.hooks import handle

COMMIT = "a" * 40


def jobs(api, person):
    return api.get("/v1/state", headers=auth(person["token"])).raise_for_status().json()["jobs"]


class Host:
    """The in-process provider, optionally as released before the room check existed."""

    def __init__(self, api, *, old=False):
        self.api, self.old, self.rooms = api, old, []

    def request(self, method, url, **kwargs):
        body = kwargs.get("json") or {}
        if url.endswith("/agent-pair"):
            self.rooms.append(body.get("room"))
            if self.old and "room" in body:
                detail = "body.room: Extra inputs are not permitted"
                return httpx.Response(422, json={"detail": detail})
        return self.api.request(method, url, **kwargs)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))
    root = tmp_path / "project"
    root.mkdir()
    return root


def pair(monkeypatch, host, root, code, client="claude"):
    monkeypatch.setattr(paired, "Client", lambda binding: Client(binding, http=host))
    args = SimpleNamespace(
        link=f"https://work.example/connect/{client}#{code}",
        device=None,
        mode=None,
        model=None,
        codex=False,
        flow=False,
    )
    return paired.pair(root, args)


def bind(root, person):
    binding = Binding(root, "https://work.example", person["token"])
    save_binding(binding, room=person["room"], name=person["name"])


def test_server_keeps_the_link_when_the_folder_expects_another_workspace(api, team):
    other = workspace(api, "Second", "Person")
    code = link(api, team[0])
    body = {"code": code, "agent": "Codex", "room": other["room"]}
    refused = api.post("/v1/agent-pair", json=body)
    assert refused.status_code == 409 and "different workspace" in refused.json()["detail"]
    assert not jobs(api, team[0])
    assert api.post("/v1/agent-pair", json={**body, "room": team[0]["room"]}).is_success


def test_mismatched_folder_does_not_spend_the_link(api, team, folder, monkeypatch, tmp_path):
    bind(folder, workspace(api, "Second", "Person"))
    code = link(api, team[0])
    with pytest.raises(Problem, match="different workspace"):
        pair(monkeypatch, Host(api), folder, code)
    assert not jobs(api, team[0]) and not paired._file(folder).exists()
    right = tmp_path / "right"
    right.mkdir()
    pair(monkeypatch, Host(api), right, code)
    assert len(jobs(api, team[0])) == 1


def test_mismatch_on_an_older_host_leaves_no_task_or_local_grant(api, team, folder, monkeypatch):
    bind(folder, workspace(api, "Second", "Person"))
    host = Host(api, old=True)
    with pytest.raises(Problem, match="mismatch"):
        pair(monkeypatch, host, folder, link(api, team[0]))
    assert len(host.rooms) == 2 and host.rooms[1] is None
    assert not jobs(api, team[0]) and not paired._file(folder).exists()


@pytest.mark.parametrize("old", [False, True])
def test_matching_folder_pairs_on_both_hosts(api, team, folder, monkeypatch, old):
    bind(folder, team[0])
    pair(monkeypatch, Host(api, old=old), folder, link(api, team[0]))
    assert paired._file(folder).is_file() and len(jobs(api, team[0])) == 1


def test_already_paired_message_offers_a_way_out(api, team, folder, monkeypatch):
    pair(monkeypatch, Host(api), folder, link(api, team[0]))
    with pytest.raises(Problem, match="agent forget"):
        pair(monkeypatch, Host(api), folder, link(api, team[0]))


@pytest.fixture
def uvx(tmp_path, monkeypatch):
    source = {"url": paired.PACKAGE[4:], "vcs_info": {"vcs": "git", "commit_id": COMMIT}}
    installed = SimpleNamespace(read_text=lambda name: json.dumps(source))
    monkeypatch.setattr(importlib.metadata, "distribution", lambda package: installed)
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "archive-v0" / "uvx"))
    monkeypatch.setattr(paired.shutil, "which", lambda name: name)
    return source["vcs_info"]


def test_mcp_settings_pin_the_installed_commit_and_follow_an_upgrade(tmp_path, uvx):
    target = tmp_path / ".codex" / "config.toml"
    target.parent.mkdir()
    target.write_text('[mcp_servers.other]\ncommand = "example"\n', encoding="utf-8")

    def configured():
        paired.configure_codex(tmp_path, paired._mcp_config(tmp_path))
        servers = tomllib.loads(target.read_text(encoding="utf-8"))["mcp_servers"]
        assert servers["other"] == {"command": "example"}
        return servers["angysync"]["args"][1]

    assert configured() == f"{paired.PACKAGE}@{COMMIT}"
    uvx["commit_id"] = "b" * 40
    assert configured() == f"{paired.PACKAGE}@{'b' * 40}"
    with pytest.raises(Problem):
        paired.configure_codex(tmp_path, {"command": "something-else"})


def test_unpinned_entry_from_an_earlier_release_is_pinned(tmp_path, uvx):
    config = paired._mcp_config(tmp_path)
    earlier = {**config, "args": [config["args"][0], paired.PACKAGE, *config["args"][2:]]}
    paired.configure_codex(tmp_path, earlier)
    paired.configure_codex(tmp_path, config)
    text = (tmp_path / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert tomllib.loads(text)["mcp_servers"]["angysync"] == config


def test_paired_codex_guard_uses_its_own_task_for_the_whole_session(api, team, folder):
    grant = redeem(api, link(api, team[0])).json()
    client = Client(Binding(folder, "http://localhost", grant["token"]), http=api)
    turn = {"session_id": "s", "turn_id": "t", "cwd": str(folder), "prompt": "private"}

    def run(hook, **extra):
        return handle(
            client, "codex", {**turn, "hook_event_name": hook, **extra}, paired_job=grant["id"]
        )

    def edit(name):
        patch = f"*** Begin Patch\n*** Update File: {name}\n@@\n-a\n+b\n*** End Patch"
        return run("PreToolUse", tool_name="apply_patch", tool_input={"command": patch})

    assert grant["id"] in json.dumps(run("UserPromptSubmit"))
    claim(api, team[1], start(api, team[1]), ["docs"])
    assert "deny" not in json.dumps(edit("src/a.py"))
    assert "Busy" in json.dumps(edit("docs/guide.md"))
    run("Stop")
    state = client.get("/state")
    assert [lease["path"] for lease in state["leases"] if lease["job"] == grant["id"]] == [
        "src/a.py"
    ]


def test_claude_guard_works_after_pairing_by_link(live, tmp_path):  # noqa: F811
    url, env = live
    admin = Client(Binding(tmp_path, url, env["ANGYSYNC_ADMIN_KEY"]))
    person = admin.post("/workspaces", name="Friends", display="Mai")
    owner = Client(Binding(tmp_path, url, person["token"]))
    root = tmp_path / "project"
    root.mkdir()
    try:
        command(root, env, "pair", url + "/connect/claude#" + owner.post("/agent-links")["code"])
        busy = owner.post("/jobs", title="Other")["id"]
        owner.post(f"/jobs/{busy}/claim", paths=["busy.py"])

        def edit(name):
            event = {
                "hook_event_name": "PreToolUse",
                "tool_name": "Edit",
                "cwd": str(root),
                "tool_input": {"file_path": str(root / name)},
            }
            return command(root, env, "hook", "claude", stdin=json.dumps(event))

        assert "reserved the listed files" in edit("free.py")
        assert "Busy files" in edit("busy.py")
        assert {lease["path"] for lease in owner.get("/state")["leases"]} == {"busy.py", "free.py"}
    finally:
        owner.close()
        admin.close()
