import asyncio
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from conftest import auth, start
from test_pairing import link, redeem

from angysync import device_client, paired
from angysync.bridge import Keeper, make_bridge
from angysync.client import Binding, Client, Problem, config_path, read_binding, save_binding


def test_poll_is_read_only_scoped_and_invalidated(api, team, tmp_path):
    owner, guest, _ = team
    peer = start(api, guest)
    other = start(api, owner)
    grant = redeem(api, link(api, owner)).raise_for_status().json()
    job = grant["id"]
    client = Client(Binding(tmp_path, "http://127.0.0.1", grant["token"]), api)
    keeper = Keeper(client)
    bridge = make_bridge(client, keeper, paired_job=job)
    tools = {tool.name: tool for tool in asyncio.run(bridge.list_tools())}
    schema = tools["report_progress"].inputSchema
    assert "title" in schema["required"]
    assert schema["properties"]["title"]["type"] == "string"
    assert "title" not in schema["properties"]["title"]

    def call(name, **args):
        blocks, data = asyncio.run(bridge.call_tool(name, args))
        assert blocks[0].text == json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        return data

    def poll(cursor=""):
        return call("check_updates", cursor=cursor)

    assert call("workspace_status")["paired_job"] == job
    overview = call("workspace_status", overview=True)
    assert overview["paired_job"] == job and "exchanges" not in overview
    assert {row["id"] for row in overview["jobs"]} == {job, peer, other}
    first = poll()
    assert first["changed"] and not first["share_prompts"]
    assert poll(first["cursor"]) == {"changed": False, "cursor": first["cursor"]}
    incoming = (
        api.post(
            f"/v1/jobs/{peer}/ask", headers=auth(guest["token"]), json={"to": job, "text": "Ready?"}
        )
        .raise_for_status()
        .json()
    )
    changed = poll(first["cursor"])
    assert changed["changed"] and changed["questions"] == 1
    assert not poll(changed["cursor"])["changed"]
    assert client.get("/exchanges", question=incoming["id"])["exchanges"][0]["received"] is None
    assert call("agent_inbox", job=job)["questions"][0]["id"] == incoming["id"]
    call("answer_agent", job=job, question=incoming["id"], text="Yes")
    answered = poll(changed["cursor"])
    assert answered["changed"] and answered["questions"] == 0
    api.post(
        "/v1/flow/preferences", headers=auth(owner["token"]), json={"enabled": True}
    ).raise_for_status()
    consent = poll(answered["cursor"])
    assert consent["changed"] and consent["share_prompts"]
    call("claim_files", job=job, paths=["README.md"])
    keeper.active[job] = 0
    assert poll(consent["cursor"])["leases"] == 1
    assert call("agent_inbox", job=job, wait=0) == {"questions": []}
    assert keeper.active[job] == 0
    headers = auth(grant["token"])
    assert api.get(f"/v1/jobs/{other}/updates", headers=headers).status_code == 403
    client.post(f"/jobs/{job}/finish")
    assert api.get(f"/v1/jobs/{job}/updates", headers=headers).status_code == 401


def test_mismatch_preserves_unused_link(api, team):
    owner = team[0]
    code = link(api, owner)
    response = api.post("/v1/agent-pair", json={"code": code, "room": "0" * 24})
    assert response.status_code == 409
    assert api.post("/v1/agent-pair", json={"code": code, "room": owner["room"]}).status_code == 201


def test_hidden_pairing_guide_uses_pinned_launcher(api):
    from angysync.pairing import PACKAGE

    assert len(PACKAGE.rsplit("@", 1)[-1]) == 40
    guide = api.get("/connect/codex").text
    assert f"uvx --from {PACKAGE} angysync pair --codex\n" in guide
    assert "ORIGINAL_FULL_URL" not in guide


def test_hidden_input_does_not_fall_back_to_echo(monkeypatch):
    monkeypatch.setattr(paired.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    with pytest.raises(Problem, match="interactive terminal"):
        paired._hidden("Private value")


def test_question_wait_wakes_on_commit_and_respects_scope(api, team, tmp_path, monkeypatch):
    from angysync import exchanges

    owner, guest, _ = team
    sender = start(api, guest)
    other = start(api, owner)
    grant = redeem(api, link(api, owner)).raise_for_status().json()
    job = grant["id"]
    headers = auth(grant["token"])
    url = f"/v1/jobs/{job}/questions"
    assert api.get(f"/v1/jobs/{other}/questions", headers=headers).status_code == 403
    assert api.get(url, headers=headers, params={"wait": 21}).status_code == 422
    started = threading.Event()
    original = exchanges._pending

    def mark_read(*args):
        result = original(*args)
        started.set()
        return result

    monkeypatch.setattr(exchanges, "_pending", mark_read)
    client = Client(Binding(tmp_path, "http://127.0.0.1", grant["token"]), api)
    bridge = make_bridge(client, paired_job=job)
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(asyncio.run, bridge.call_tool("agent_inbox", {"job": job, "wait": 5}))
        assert started.wait(3)
        question = (
            api.post(
                f"/v1/jobs/{sender}/ask",
                headers=auth(guest["token"]),
                json={"to": job, "text": "Ready for review?"},
            )
            .raise_for_status()
            .json()
        )
        result = waiting.result(timeout=4)[1]
    assert list(result) == ["questions"]
    assert [q["id"] for q in result["questions"]] == [question["id"]]
    assert not api.app.state.store._waiters
    assert client.get("/exchanges", question=question["id"])["exchanges"][0]["received"] is None
    assert client.get(f"/jobs/{job}/questions", after=question["id"]) == {"questions": []}
    client.post(f"/jobs/{job}/answer", question=question["id"], text="Ready")
    assert client.get(f"/jobs/{job}/questions") == {"questions": []}
    client.post(f"/jobs/{job}/finish")
    assert api.get(url, headers=headers).status_code == 401
    assert not api.app.state.store._waiters


def test_protected_local_credentials_and_preflight(tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "settings"))
    root = tmp_path / "project"
    root.mkdir()
    server = "https://example.org"
    value = "synthetic-credential"
    save_binding(Binding(root, server, value), room="a" * 24)
    path = config_path(root)
    assert read_binding(root).token == value
    if os.name == "nt":
        assert value not in path.read_text() and "dpapi" in path.read_text()
    else:
        assert path.stat().st_mode & 0o077 == 0
    assert device_client.expected_room(root, server) == "a" * 24
    with pytest.raises(Problem, match="mismatch"):
        device_client.expected_room(root, "https://other.example.org")
    record = paired._file(root)
    record.parent.mkdir()
    record.write_text(
        json.dumps({"server": server, "room": "b" * 24, "token": value, "job": "c" * 24})
    )
    with pytest.raises(Problem, match="mismatch"):
        device_client.check_member_binding(root)
    diagnosis = paired.doctor(root)
    assert diagnosis["local_check"] == "workspace_mismatch"
    assert value not in json.dumps(diagnosis)
    assert server not in json.dumps(diagnosis)


def test_private_prompts_stay_local():
    from angysync.flow_text import WITHHELD, prompt_text, shared_text

    for prompt in (
        "[private] personal context",
        "DATABASE_PASSWORD=example",
        "postgresql://demo:example@localhost/demo",
        '{"access_token": "example"}',
    ):
        assert shared_text(prompt) == WITHHELD
    fenced = "Review this code\n```py\nprint(1)\n```"
    assert shared_text(fenced) == fenced
    assert prompt_text(fenced) == WITHHELD
    assert shared_text("Review the database migration") == "Review the database migration"


def test_review_requires_confirmation(api, team, tmp_path, monkeypatch):
    owner = team[0]
    grant = redeem(api, link(api, owner)).json()
    binding = Binding(tmp_path, "http://localhost", grant["token"])
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "settings"))
    path = paired._file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "server": binding.server,
                "token": binding.token,
                "job": grant["id"],
                "room": owner["room"],
            }
        )
    )
    monkeypatch.setattr(paired, "Client", lambda b: Client(b, api))
    monkeypatch.setattr(paired, "_hidden", lambda _: "Publish this summary")
    args = SimpleNamespace(action="agent", operation="share-prompt")
    with pytest.raises(Problem, match="off"):
        paired.paired_command(tmp_path, args)
    headers = auth(owner["token"])
    api.post("/v1/flow/preferences", headers=headers, json={"enabled": True}).raise_for_status()
    for confirmation, count in [("", 0), ("SHARE", 1)]:
        monkeypatch.setattr("builtins.input", lambda _, reply=confirmation: reply)
        paired.paired_command(tmp_path, args)
        events = api.get("/v1/flow?kind=prompt", headers=headers).json()["events"]
        assert len(events) == count


def test_missing_install_revision_uses_local_interpreter(monkeypatch, tmp_path):
    from angysync import tracking

    monkeypatch.setattr(paired.sys, "prefix", str(tmp_path / "archive-v0" / "uvx"))
    monkeypatch.setattr(paired.shutil, "which", lambda _: "uvx")
    monkeypatch.setattr(tracking, "_cached_package", lambda package: package)
    launcher = paired._mcp_config(tmp_path)
    assert launcher["command"] == paired.sys.executable
    assert launcher["args"][:3] == ["-I", "-m", "angysync"]


@pytest.mark.parametrize("failure", ["protection", "write"])
def test_failed_credential_save_closes_only_new_job(api, team, tmp_path, monkeypatch, failure):
    owner = team[0]
    existing = start(api, owner)
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "settings"))
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setattr(paired, "Client", lambda binding: Client(binding, api))

    def fail(*args):
        raise OSError("credential unavailable")

    monkeypatch.setattr(paired, "protect" if failure == "protection" else "private_write", fail)
    args = SimpleNamespace(
        link="https://example.org/connect/codex#" + link(api, owner),
        device=None,
        mode=None,
        model=None,
    )
    with pytest.raises(OSError, match="credential unavailable"):
        paired.pair(root, args)
    assert not paired._file(root).exists()
    state = api.get("/v1/state", headers=auth(owner["token"])).raise_for_status().json()
    assert [job["id"] for job in state["jobs"]] == [existing]


def test_wait_rechecks_revocation_before_delivering(api, team, monkeypatch):
    from angysync import exchanges

    owner, guest, _ = team
    grant = redeem(api, link(api, guest)).raise_for_status().json()
    store = api.app.state.store
    job = grant["id"]
    started = threading.Event()
    original = exchanges._pending

    def mark_read(*args):
        result = original(*args)
        started.set()
        return result

    monkeypatch.setattr(exchanges, "_pending", mark_read)
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(
            api.get, f"/v1/jobs/{job}/questions", headers=auth(grant["token"]), params={"wait": 8}
        )
        assert started.wait(3)
        api.delete("/v1/members/" + guest["id"], headers=auth(owner["token"])).raise_for_status()
        # Even without a notification the wait must reauthorize on the next read.
        assert waiting.result(timeout=6).status_code == 401
    assert not store._waiters


def test_update_cursor_flags_a_due_master_goal_without_writing(api, team):
    from test_continuity import brief, decide, propose

    owner, guest, _ = team
    proposal = propose(api, owner).raise_for_status().json()["id"]
    decide(api, owner, proposal, "vote").raise_for_status()
    decide(api, owner, proposal, "yes").raise_for_status()
    decide(api, guest, proposal, "yes").raise_for_status()
    store = api.app.state.store
    now = store.clock() + 86390
    store.clock = lambda: now
    grant = redeem(api, link(api, owner)).raise_for_status().json()

    def poll(cursor=""):
        return (
            api.get(
                f"/v1/jobs/{grant['id']}/updates",
                headers=auth(grant["token"]),
                params={"cursor": cursor},
            )
            .raise_for_status()
            .json()
        )

    before = poll()
    assert not poll(before["cursor"])["changed"]
    now += 15
    assert poll(before["cursor"])["changed"]
    with store.db() as db:
        state = db.execute("SELECT state FROM goal_proposals WHERE id=?", (proposal,)).fetchone()[0]
    assert state == "voting"
    assert brief(api, grant)["goal"]["version"] == 1


def test_update_cursor_ignores_renewals_but_detects_expiry_and_replacement(api, team, monkeypatch):
    owner = team[0]
    store = api.app.state.store
    now = store.clock()
    monkeypatch.setattr(store, "clock", lambda: now)
    grant = redeem(api, link(api, owner)).raise_for_status().json()
    headers = auth(grant["token"])
    job = grant["id"]
    base = f"/v1/jobs/{job}/"

    def claim():
        return (
            api.post(base + "claim", headers=headers, json={"paths": ["src"]})
            .raise_for_status()
            .json()["acquired"][0]
        )

    def poll(cursor=""):
        return (
            api.get(base + "updates", params={"cursor": cursor}, headers=headers)
            .raise_for_status()
            .json()
        )

    item = claim()
    before = poll()
    for _ in range(4):
        now += 15
        result = (
            api.post(base + "heartbeat", headers=headers, json={"leases": [item["id"]]})
            .raise_for_status()
            .json()
        )
        assert result["renewed"] == [item["id"]] and result["expires"] > item["expires"]
        assert not poll(before["cursor"])["changed"]
    now += 121
    expired = poll(before["cursor"])
    assert expired["changed"] and expired["leases"] == 0
    replacement = claim()
    assert item["id"] != replacement["id"]
    assert poll(before["cursor"])["changed"]
    assert poll(expired["cursor"])["changed"]


def test_doctor_uses_paired_root_from_child_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))
    root = tmp_path / "project"
    child = root / "src" / "nested"
    child.mkdir(parents=True)
    path = paired._file(root)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"server": "https://example.org", "room": "a" * 24}))
    (root / ".codex").mkdir()
    (root / ".codex" / "config.toml").write_text('[mcp_servers.angysync]\ncommand = "angysync"\n')
    assert paired.doctor(child)["project_mcp"]
    assert paired.doctor(child) == paired.doctor(root)
    # A nested pairing starts a different project, even without an MCP entry.
    paired._file(child).write_text(json.dumps({"server": "https://example.org", "room": "b" * 24}))
    assert not paired.doctor(child)["project_mcp"]
