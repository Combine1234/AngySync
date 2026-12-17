import asyncio
import json

import pytest
from conftest import auth, claim, inbox, start
from mcp.shared.memory import create_connected_server_and_client_session

from angysync.bridge import Keeper, make_bridge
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


async def claim_many(session, job, paths):
    leases = []
    for offset in range(0, len(paths), 128):
        result = await session.call_tool(
            "claim_files", {"job": job, "paths": paths[offset : offset + 128]}
        )
        assert not result.isError and result.structuredContent["ok"]
        leases.extend(item["id"] for item in result.structuredContent["acquired"])
    assert len(set(leases)) == len(paths)
    return leases


@pytest.mark.parametrize("size", [128, 129, 256, 257])
def test_mcp_release_many_in_one_call(api, team, pair, size):
    a, b = pair
    owner, other = start(api, team[0]), start(api, team[1])
    paths = [f"src/file-{i}.py" for i in range(size)]

    async def scenario():
        async with create_connected_server_and_client_session(make_bridge(a)) as session:
            leases = await claim_many(session, owner, paths)
            if size == 129:
                response = api.post(
                    f"/v1/jobs/{owner}/release",
                    json={"leases": leases},
                    headers=auth(team[0]["token"]),
                )
                assert response.status_code == 422
            result = await session.call_tool("release_files", {"job": owner, "leases": leases})
            assert not result.isError, result.content
            assert result.structuredContent == {"released": size}

    asyncio.run(scenario())
    assert not b.get("/state")["leases"]
    for offset in range(0, size, 128):
        assert b.post(f"/jobs/{other}/claim", paths=paths[offset : offset + 128])["ok"]
    assert {(item["job"], item["path"]) for item in a.get("/state")["leases"]} == {
        (other, path) for path in paths
    }


def test_mcp_release_counts_only_confirmed_own_leases(api, team, pair):
    a, b = pair
    owner, other = start(api, team[0]), start(api, team[1])
    foreign = claim(api, team[1], other, ["other.py"])["acquired"][0]["id"]

    async def scenario():
        async with create_connected_server_and_client_session(make_bridge(a)) as session:
            ids = await claim_many(session, owner, [f"{i}.py" for i in range(130)])
            a.post(f"/jobs/{owner}/release", leases=[ids[0]])
            request = {"job": owner, "leases": [ids[1], *ids, ids[1], foreign]}
            for expected in (129, 0):
                result = await session.call_tool("release_files", request)
                assert not result.isError and result.structuredContent == {"released": expected}

    asyncio.run(scenario())
    assert [item["id"] for item in b.get("/state")["leases"]] == [foreign]


@pytest.mark.parametrize("failure", ["before-commit", "lost-reply", "invalid-count"])
def test_mcp_release_failure_reports_unconfirmed_ids_for_retry(
    api, team, pair, monkeypatch, failure
):
    a, b = pair
    owner, other = start(api, team[0]), start(api, team[1])
    foreign = claim(api, team[1], other, ["other.py"])["acquired"][0]["id"]
    keeper = Keeper(a)
    sent = []
    post = a.post

    def interrupt_second_batch(endpoint, **body):
        if endpoint == f"/jobs/{owner}/release":
            sent.append(body["leases"])
            if len(sent) == 2:
                if failure == "lost-reply":
                    post(endpoint, **body)
                if failure == "invalid-count":
                    return {"released": len(body["leases"]) + 1}
                raise Problem("Connection interrupted")
        return post(endpoint, **body)

    monkeypatch.setattr(a, "post", interrupt_second_batch)

    async def scenario():
        async with create_connected_server_and_client_session(make_bridge(a, keeper)) as session:
            ids = await claim_many(session, owner, [f"{i}.py" for i in range(257)])
            # One stale ID in the confirmed batch must not inflate the count.
            post(f"/jobs/{owner}/release", leases=[ids[0]])
            result = await session.call_tool("release_files", {"job": owner, "leases": ids})
            assert result.isError
            assert sent == [ids[:128], ids[128:256]]
            assert result.structuredContent["released"] == 127
            assert result.structuredContent["error"]
            retry = result.structuredContent["unconfirmed"]
            assert retry == ids[128:] and keeper.ids[owner] == set(retry)
            assert json.loads(result.content[0].text) == result.structuredContent
            still_held = ids[256:] if failure == "lost-reply" else ids[128:]
            assert {item["id"] for item in b.get("/state")["leases"]} == {foreign, *still_held}
            result = await session.call_tool("release_files", {"job": owner, "leases": retry})
            assert not result.isError and result.structuredContent == {"released": len(still_held)}
            assert not keeper.ids[owner]

    asyncio.run(scenario())
    assert [item["id"] for item in b.get("/state")["leases"]] == [foreign]
