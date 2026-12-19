"""One-use agent links and a project-local, task-only stdio bridge."""

import asyncio
import json
import tomllib
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import auth, start
from test_network import command, live  # noqa: F401

from angysync.bridge import make_bridge
from angysync.client import Binding, Client, Problem
from angysync.paired import configure_codex, parse_link
from angysync.pairing import LINK_TTL, SESSION_TTL


def link(api, person):
    return (
        api.post("/v1/agent-links", headers=auth(person["token"])).raise_for_status().json()["code"]
    )


def redeem(api, code):
    return api.post("/v1/agent-pair", json={"code": code, "agent": "Codex", "mode": "Plan"})


def test_link_preview_expiry_rotation_and_single_redeemer(api, team):
    a, b, _ = team
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now
    old = link(api, a)
    new = link(api, a)
    assert redeem(api, old).status_code == 403
    assert api.delete("/v1/agent-links", headers=auth(a["token"])).is_success
    assert redeem(api, new).status_code == 403
    old = link(api, b)
    now += LINK_TTL
    assert redeem(api, old).status_code == 403
    code = link(api, a)
    res = api.get("/connect/codex#" + code)
    assert res.status_code == 200 and code not in res.text and "angysync pair" in res.text
    assert res.headers["cache-control"] == "private, no-store"
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: redeem(api, code), range(2)))
    assert sorted(x.status_code for x in results) == [201, 403]
    ok = next(x.json() for x in results if x.status_code == 201)
    assert ok["token"].startswith("agent_")
    assert api.get("/v1/state", headers=auth(ok["token"])).json()["role"] == "agent"
    now += SESSION_TTL
    assert api.get("/v1/state", headers=auth(ok["token"])).status_code == 401


def test_scoped_agent_progress_questions_and_revocation(api, team, tmp_path):
    owner, guest, _ = team
    other = start(api, owner)
    peer = start(api, guest)
    agent = redeem(api, link(api, owner)).raise_for_status().json()
    job = agent["id"]
    headers = auth(agent["token"])
    for method, path, body in [
        ("POST", "/agent-links", {}),
        ("DELETE", "/agent-links", {}),
        ("POST", "/invites", {}),
        ("GET", "/inbox", None),
        ("GET", "/messages", None),
        ("GET", "/files", None),
        ("POST", "/jobs", {"title": "No"}),
        ("GET", "/uploads", None),
        ("DELETE", "/members/" + guest["id"], None),
        ("POST", f"/jobs/{other}/finish", {}),
        ("POST", f"/jobs/{peer}/receive", {}),
        ("POST", f"/jobs/{other}/plan", {"role": "role", "title": "Oops"}),
        ("GET", "/inbox?job=" + other, None),
    ]:
        assert api.request(method, "/v1" + path, headers=headers, json=body).status_code == 403, (
            path
        )
    client = Client(Binding(tmp_path, "http://127.0.0.1", agent["token"]), api)
    client.post(f"/jobs/{job}/plan", role="Dev", title="API", mode="Build", model="Example")
    assert client.get("/state")["jobs"][-1]["mode"] == "Build"
    client.post(f"/jobs/{job}/claim", paths=["assets/scene.blend"])
    incoming = api.post(
        f"/v1/jobs/{peer}/ask", headers=auth(guest["token"]), json={"to": job, "text": "When?"}
    ).json()
    assert client.post(f"/jobs/{job}/receive")["questions"][0]["id"] == incoming["id"]
    client.post(f"/jobs/{job}/answer", question=incoming["id"], text="Now")
    assert client.get("/exchanges")["exchanges"][0]["answer"] == "Now"
    bridge = make_bridge(client, paired_job=job)
    tools = {x.name for x in asyncio.run(bridge.list_tools())}
    assert {"report_progress", "agent_inbox", "ask_agent", "answer_agent", "claim_files"} <= tools
    assert not tools.intersection(
        {"room_messages", "send_message", "start_job", "offer_handoff", "shared_files"}
    )
    assert asyncio.run(bridge.call_tool("workspace_status", {}))[1]["paired_job"] == job
    asyncio.run(bridge.call_tool("report_progress", {"title": "Finishing the API"}))
    assert "Finishing" in client.get("/state")["jobs"][-1]["title"]
    assert api.post(f"/v1/jobs/{job}/finish", headers=auth(owner["token"])).is_success
    assert api.get("/v1/state", headers=headers).status_code == 401
    issued = link(api, guest)
    guest_agent = redeem(api, issued).json()
    unused = link(api, guest)
    api.delete("/v1/members/" + guest["id"], headers=auth(owner["token"])).raise_for_status()
    assert api.get("/v1/state", headers=auth(guest_agent["token"])).status_code == 401
    assert redeem(api, unused).status_code == 403


def test_no_private_config_or_remote_plain_http(tmp_path):
    with pytest.raises(Problem):
        parse_link("http://public.example/connect/codex#pair_" + "x" * 43)
    with pytest.raises(Problem):
        parse_link("https://public.example/?auth=bad#pair_" + "x" * 43)
    path = tmp_path / ".codex" / "config.toml"
    path.parent.mkdir()
    path.write_text('[mcp_servers.other]\ncommand="example"\n', encoding="utf-8")
    config = {"command": "angysync", "args": ["agent", "mcp"]}
    configure_codex(tmp_path, config)
    configure_codex(tmp_path, config)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["mcp_servers"]["other"]["command"] == "example"
    assert data["mcp_servers"]["angysync"] == config
    with pytest.raises(Problem):
        configure_codex(tmp_path, {"command": "something-else"})


def test_pair_cli(live, tmp_path):  # noqa: F811
    url, env = live
    admin = Client(Binding(tmp_path, url, env["ANGYSYNC_ADMIN_KEY"]))
    owner = Client(
        Binding(tmp_path, url, admin.post("/workspaces", name="Friends", display="Mai")["token"])
    )
    try:
        root = tmp_path / "project"
        root.mkdir()
        code = owner.post("/agent-links")["code"]
        message = command(root, env, "pair", url + "/connect/codex#" + code, "--codex")
        assert "Project MCP configured" in message and code not in message
        assert "agent_" not in message
        config = (root / ".codex" / "config.toml").read_text(encoding="utf-8")
        assert "agent_" not in config and code not in config and "angy_" not in config
        assert not list(root.glob("*.json"))
        status = json.loads(command(root, env, "agent", "status"))
        assert status["role"] == "agent" and status["jobs"][0]["agent"] == "Codex"
        command(root, env, "agent", "plan", "Build API", "--mode", "Build")
        work = json.loads(command(root, env, "agent", "activity", "--search", "API"))
        assert work["updates"][0]["mode"] == "Build"
        command(root, env, "agent", "claim", "api.py")
        peer = owner.post("/jobs", title="UI", agent="Gemini")
        assigned = json.loads(
            command(root, env, "agent", "assign", str(peer["seq"]), "Test sign-in", "--ref", "qa")
        )
        task = assigned["assignments"][0]
        assert task["recipient"] == peer["id"] and task["sender"] == status["paired_job"]
        assert json.loads(command(root, env, "agent", "assignments", "--active"))[
            "assignments"
        ] == [task]
        cancelled = json.loads(
            command(
                root, env, "agent", "assignment", str(task["id"]), "cancelled", "--revision", "1"
            )
        )
        assert cancelled["status"] == "cancelled"
        lease = owner.post("/jobs/" + peer["id"] + "/claim", paths=["other.py"])["acquired"][0]
        denied = json.loads(command(root, env, "agent", "claim", "other.py", code=3))
        assert denied["blocked"][0]["lease"] == lease["id"]
        sent = json.loads(
            command(root, env, "agent", "ask", str(peer["seq"]), "Ready?", "--lease", lease["id"])
        )
        owner.post("/jobs/" + peer["id"] + "/answer", question=sent["id"], text="Yes")
        result = json.loads(command(root, env, "agent", "receive"))
        assert result["exchanges"][0]["answer"] == "Yes" and result["file_requests"][0]["answered"]
        owner.post("/jobs/" + peer["id"] + "/release", leases=[lease["id"]])
        assert "Ready?" in command(root, env, "agent", "exchanges", "--search", "Yes")
        pending = owner.post("/jobs/" + peer["id"] + "/ask", to=status["paired_job"], text="Next?")
        command(root, env, "agent", "finish")
        assert not owner.get("/state")["leases"]
        command(root, env, "agent", "status", code=1)
        new_link = owner.post("/agent-links")["code"]
        command(root, env, "pair", url + "/connect/claude#" + new_link)
        available = json.loads(command(root, env, "agent", "receive"))["available"]
        assert available[0]["id"] == pending["id"]
        resumed = json.loads(command(root, env, "agent", "continue", str(pending["id"])))
        command(root, env, "agent", "answer", str(resumed["id"]), "Done")
        assert owner.get("/exchanges", question=resumed["id"])["exchanges"][0]["answer"] == "Done"
        command(root, env, "agent", "finish")
    finally:
        owner.close()
        admin.close()


def test_project_agent_bridge_after_finish_has_no_member_tools(monkeypatch):
    from mcp.server.fastmcp import FastMCP

    from angysync.paired import run_agent_bridge

    def inspect(server, transport):
        assert transport == "stdio"
        assert [tool.name for tool in asyncio.run(server.list_tools())] == ["workspace_status"]
        state = asyncio.run(server.call_tool("workspace_status", {}))[1]
        assert state["connection"] == "needs_pairing" and not state["share_prompts"]

    monkeypatch.setattr(FastMCP, "run", inspect)
    run_agent_bridge(None)


def test_windows_console_wrapper_uses_the_installed_executable(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from angysync import paired

    launcher = tmp_path / "angysync.exe"
    launcher.touch()
    monkeypatch.setattr(
        paired, "sys", SimpleNamespace(platform="win32", argv=[str(launcher.with_suffix(""))])
    )
    assert paired._mcp_config(tmp_path) == {
        "command": str(launcher),
        "args": ["--root", str(tmp_path), "agent", "mcp"],
    }
