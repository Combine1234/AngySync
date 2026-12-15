import asyncio
import json

import pytest
from conftest import claim, inbox, start

from angysync.bridge import make_bridge
from angysync.client import Binding, Client, Problem, read_binding, save_binding, server_url
from angysync.hooks import handle, patch_paths
from angysync.paths import local_path
from angysync.transfer import fetch, put


@pytest.fixture
def pair(api, team, tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "settings"))
    users = []
    for i, person in enumerate(team[:2]):
        root = tmp_path / f"project-{i}"
        root.mkdir()
        (root / "src").mkdir()
        if i == 0:
            (root / ".git").mkdir()
        binding = Binding(root, "http://localhost:8844", person["token"])
        save_binding(binding)
        users.append(Client(binding, http=api))
    return users


def test_independent_folders_and_no_local_secret(pair, tmp_path):
    for client in pair:
        root = client.binding.root
        assert read_binding(root / "src") == client.binding
        assert local_path(root, "file.py", root / "src") == "src/file.py"
        assert not list(root.glob("**/*angysync*"))
        with pytest.raises(ValueError):
            local_path(root, "../outside")
    with pytest.raises(Problem):
        read_binding(tmp_path)
    assert pair[0].get("/state")["me"] != pair[1].get("/state")["me"]


@pytest.mark.parametrize(
    "url",
    [
        "file:///thing",
        "http://remote.example.org",
        "https://user:password@example.com",
        "https://site.test/path?token=x",
        "http://localhost.evil.test",
    ],
)
def test_url_safety(url):
    with pytest.raises(Problem):
        server_url(url)


def test_hook_registration_and_atomic_patch(api, team, pair):
    a, b = pair
    prompt = {
        "session_id": "fake-session",
        "turn_id": "turn-a",
        "hook_event_name": "UserPromptSubmit",
        "prompt": "not sent: VERY_PRIVATE_PROMPT",
    }

    def run(client, event):
        return handle(client, "codex", {**event, "cwd": str(client.binding.root)})

    run(a, prompt)
    later = {**prompt, "turn_id": "turn-b"}
    run(b, later)
    patch = (
        "*** Begin Patch\n*** Update File: src/main.py\n@@\n-old\n+SECRET_CONTENT\n*** End Patch"
    )
    edit = {
        **later,
        "hook_event_name": "PreToolUse",
        "tool_name": "apply_patch",
        "tool_input": {"command": patch},
    }
    assert "deny" not in json.dumps(run(b, edit))
    blocked = run(
        a,
        {
            **edit,
            "turn_id": "turn-a",
            "tool_input": {
                "command": patch.replace(
                    "*** End Patch", "*** Add File: new.txt\n+ok\n*** End Patch"
                )
            },
        },
    )
    assert blocked["hookSpecificOutput"]["permissionDecision"] == "deny"
    state = a.get("/state")
    assert len(state["leases"]) == 1 and state["leases"][0]["member"] == team[1]["id"]
    assert not inbox(api, team[0])["conflicts"] and inbox(api, team[1])["conflicts"]
    for f in api.app.state.store.root.glob("*.sqlite*"):
        assert (
            b"VERY_PRIVATE_PROMPT" not in f.read_bytes() and b"SECRET_CONTENT" not in f.read_bytes()
        )
    run(b, {**later, "hook_event_name": "Stop"})
    assert not a.get("/state")["leases"]
    assert "deny" in json.dumps(run(a, {**edit, "turn_id": "missing"}))


def test_patch_rename_and_malformed():
    assert patch_paths(
        "*** Begin Patch\n*** Update File: a\n*** Move to: b\n@@\n-a\n+b\n*** End Patch"
    ) == ["a", "b"]
    with pytest.raises(ValueError):
        patch_paths("could not parse")
    with pytest.raises(ValueError):
        patch_paths("*** Begin Patch\n*** Delete File: foo\n*** Bad Command: baz\n*** End Patch")


def test_claude_requires_explicit_job(api, team, pair, monkeypatch):
    a, _ = pair
    data = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Edit",
        "cwd": str(a.binding.root),
        "tool_input": {"file_path": str(a.binding.root / "x")},
    }
    monkeypatch.delenv("ANGYSYNC_JOB", raising=False)
    assert "deny" in json.dumps(handle(a, "claude", data))
    j = start(api, team[0])
    monkeypatch.setenv("ANGYSYNC_JOB", j)
    assert "deny" not in json.dumps(handle(a, "claude", data))
    assert claim(api, team[1], start(api, team[1]), ["x"])["blocked"]


def test_immutable_fetch_and_resume(pair):
    a, b = pair
    f = a.binding.root / "scene.blend"
    f.write_bytes(b"binary-sample" * 1000)
    version = put(a, f, "shared/scene.blend", 0)
    out = b.binding.root / "copy.blend"
    fetch(b, version["id"], out)
    assert out.read_bytes() == f.read_bytes()
    with pytest.raises(Problem):
        fetch(b, version["id"], out)
    assert out.read_bytes() == f.read_bytes()
    with pytest.raises(Problem):
        put(a, f, "shared/scene.blend", 0)


def test_mcp_agent_live_exchange(pair):
    async def scenario():
        bridge = make_bridge(pair[0])
        names = {t.name for t in await bridge.list_tools()}
        assert {
            "start_job",
            "claim_files",
            "room_messages",
            "send_message",
            "finish_job",
            "workspace_status",
        } <= names
        assert not ({"upload", "download", "execute", "join", "invite"} & names)
        job = await bridge.call_tool("start_job", {"title": "Materials", "agent": "Codex"})
        assert "Materials" in str(job)
        job_id = pair[1].get("/state")["jobs"][0]["id"]
        await bridge.call_tool("claim_files", {"job": job_id, "paths": ["scene.blend"]})
        assert pair[1].get("/state")["leases"]
        await bridge.call_tool("send_message", {"text": "Let's agree on version 3."})
        assert pair[1].get("/messages")["messages"][0]["text"].endswith("3.")
        await bridge.call_tool("finish_job", {"job": job_id})
        assert not pair[1].get("/state")["leases"]

    asyncio.run(scenario())
