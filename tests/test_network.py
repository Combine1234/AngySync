"""Black box checks across isolated folders and processes connected over real TCP."""

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from mcp.server.fastmcp.exceptions import ToolError

from angysync import demo, launcher, server
from angysync.client import Binding, Client, Problem
from angysync.demo import exchange


@pytest.fixture
def live(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    admin = secrets.token_urlsafe(32)
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANGYSYNC_")}
    env.update(
        {
            "ANGYSYNC_ADMIN_KEY": admin,
            "ANGYSYNC_HOME": str(tmp_path / "private"),
            "ANGYSYNC_SERVER": url,
            "PYTHONUTF8": "1",
        }
    )
    server = subprocess.Popen(
        [sys.executable, "-m", "angysync", "serve", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(timeout=1, trust_env=False) as http:
            for _ in range(300):
                if server.poll() is not None:
                    pytest.fail("Provider stopped at startup")
                try:
                    if http.get(url + "/health").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                pytest.fail("Timed out starting provider")
        yield url, env
    finally:
        server.terminate()
        server.wait(timeout=20)


def command(root, env, *args, stdin=None, code=0):
    out = subprocess.run(
        [sys.executable, "-m", "angysync", "--root", str(root), *args],
        input=stdin,
        capture_output=True,
        env=env,
        encoding="utf-8",
        timeout=40,
        check=False,
    )
    assert out.returncode == code, out.stderr
    return out.stdout.strip()


@pytest.mark.parametrize("dashboard", [False, True], ids=["core", "dashboard"])
@pytest.mark.parametrize("error", [Problem, ToolError])
def test_demo_failure_suggests_the_available_client(
    tmp_path, monkeypatch, capsys, dashboard, error
):
    web = tmp_path / "web"
    if dashboard:
        web.mkdir()
        (web / "index.html").write_text("Optional dashboard", encoding="utf-8")
    monkeypatch.setattr(server, "WEB_ROOT", web)
    attempted = threading.Event()

    def run(instance):
        instance.started = True
        assert attempted.wait(timeout=5)

    async def fail(*args):
        attempted.set()
        raise error("private failure detail")

    monkeypatch.setattr(uvicorn.Server, "run", run)
    monkeypatch.setattr(demo, "exchange", fail)
    launcher.run_server(SimpleNamespace(action="demo", port=9123, agents=True))
    messages = [line for line in capsys.readouterr().out.splitlines() if "could not start" in line]
    assert len(messages) == 1
    message = messages[0]
    assert "private failure detail" not in message and "angy_" not in message
    if dashboard:
        assert "tabs" in message and "angysync connect" not in message
    else:
        assert "angysync connect --server http://127.0.0.1:9123" in message
        assert "angysync status" in message and "tab" not in message


@pytest.mark.parametrize("missing", [None, "question", "plan"])
def test_scripted_agent_example(live, tmp_path, monkeypatch, missing):
    url, env = live
    with ExitStack() as stack:

        def connect(token):
            c = Client(Binding(tmp_path, url, token))
            stack.callback(c.close)
            return c

        admin = connect(env["ANGYSYNC_ADMIN_KEY"])
        a = admin.post("/workspaces", name="Demo", display="Mai")
        first = connect(a["token"])
        b = admin.post("/join", invite=first.post("/invites")["invite"], display="Beam")
        if missing:
            post = Client.post

            def interrupted(client, endpoint, **body):
                if missing == "plan" and endpoint.endswith("/answer") and body["via"] == "bridge":
                    raise Problem("Plan reply interrupted")
                result = post(client, endpoint, **body)
                if missing == "question" and endpoint.endswith("/receive"):
                    result["questions"] = []
                return result

            monkeypatch.setattr(Client, "post", interrupted)
            with pytest.raises(Problem, match="The sample"):
                asyncio.run(exchange(url, [a, b], tmp_path, stack))
            return
        asyncio.run(exchange(url, [a, b], tmp_path, stack))
        state = first.get("/state")
        assert len(state["jobs"]) == len(state["leases"]) == 2
        assert not state["demo_agents"]
        activity = first.get("/exchanges/activity")
        assert len(activity["links"]) == 1
        assert [e["kind"] for e in activity["exchanges"]] == ["question", "plan"]
        assert all(e["status"] == "answered" for e in activity["exchanges"])


def test_cli_room_across_real_processes(live, tmp_path):
    url, env = live
    a, b = tmp_path / "gitproject", tmp_path / "plain"
    a.mkdir()
    b.mkdir()
    subprocess.run(["git", "init", "-q", str(a)], check=True)
    command(a, env, "init", "Demo", "--as", "Alice")
    env.pop("ANGYSYNC_ADMIN_KEY")
    invite = command(a, env, "invite")
    command(b, {**env, "ANGYSYNC_INVITE": invite}, "join", "--as", "บี")
    assert "Git working tree" in command(a, env, "status")
    assert "Folder" in command(b, env, "status")
    command(b, env, "chat", stdin="ทดสอบแชต\n/quit\n")
    assert "ทดสอบแชต" in command(a, env, "messages")
    job = command(
        a,
        env,
        "start",
        "Cart",
        "--agent",
        "Codex",
        "--device",
        "Studio",
        "--mode",
        "Build",
        "--model",
        "Test 5",
        "--id-only",
    )
    assert "cli · Studio · Test 5 · Build" in command(b, env, "status")
    command(a, env, "claim", job, "src/cart.py")
    second = command(b, env, "start", "Rounding", "--id-only")
    sent = json.loads(command(a, env, "ask", job, second, "Which precision?"))
    assert json.loads(command(b, env, "receive", second))["questions"][0]["id"] == sent["id"]
    command(b, env, "answer", second, str(sent["id"]), "Two places")
    assert (
        json.loads(command(a, env, "exchanges", "--job", job))["exchanges"][0]["answer"]
        == "Two places"
    )
    assert json.loads(command(b, env, "claim", second, "src/cart.py", code=3))["blocked"]
    assert not json.loads(command(a, env, "inbox"))["conflicts"]
    assert json.loads(command(b, env, "inbox"))["conflicts"][0]["job"] == second
    command(a, env, "finish", job)
    retry = json.loads(command(b, env, "claim", second, "src/cart.py"))
    assert retry["ok"] and retry["acquired"][0]["path"] == "src/cart.py"
    command(b, env, "finish", second)
    data = secrets.token_bytes(12000)
    (a / "fixture.bin").write_bytes(data)
    file = json.loads(command(a, env, "put", "fixture.bin"))
    command(b, env, "get", file["id"], "received.bin")
    assert (b / "received.bin").read_bytes() == data
    assert sorted(p.name for p in b.iterdir()) == ["received.bin"]
    assert not (a / ".angysync").exists()
    assert httpx.get(url + "/openapi.json", trust_env=False).json()["info"]["title"] == "AngySync"


def test_mcp_stdio_and_hook_process(live, tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    _, env = live
    root = tmp_path / "agent"
    root.mkdir()
    command(root, env, "init", "Design", "--as", "Agent")
    env.pop("ANGYSYNC_ADMIN_KEY")
    event = {
        "session_id": "s1",
        "turn_id": "t1",
        "hook_event_name": "UserPromptSubmit",
        "cwd": str(root),
        "prompt": "unshared prompt goes here",
    }
    incoming = command(root, env, "hook", "codex", stdin=json.dumps(event))
    assert "unshared prompt" not in incoming
    job = json.loads(incoming)["hookSpecificOutput"]["additionalContext"].split()[2].rstrip(".")

    async def scenario():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "angysync", "--root", str(root), "mcp"], env=env
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert any(t.name == "claim_files" for t in tools.tools)
            res = await session.call_tool("claim_files", {"job": job, "paths": ["file.py"]})
            assert not res.isError and res.structuredContent["ok"]
            result = await session.call_tool("send_message", {"text": "Schema ready"})
            assert not result.isError

    asyncio.run(scenario())
    assert "Schema ready" in command(root, env, "messages")
    assert "file.py" in command(root, env, "status")
    command(root, env, "hook", "codex", stdin=json.dumps({**event, "hook_event_name": "Stop"}))
    assert "file.py" not in command(root, env, "status")


def test_two_independent_mcp_bridges(live, tmp_path):
    """Two real stdio processes coordinate through the HTTP server without human chat."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    _, env = live
    a, b = tmp_path / "one", tmp_path / "two"
    a.mkdir()
    b.mkdir()
    command(a, env, "init", "Demo", "--as", "Mai")
    env.pop("ANGYSYNC_ADMIN_KEY")
    command(b, {**env, "ANGYSYNC_INVITE": command(a, env, "invite")}, "join", "--as", "Beam")

    def bridge(root, device):
        return stdio_client(
            StdioServerParameters(
                command=sys.executable,
                args=["-m", "angysync", "--root", str(root), "mcp"],
                env={**env, "ANGYSYNC_DEVICE": device},
            )
        )

    async def invoke(session, name, **params):
        value = await session.call_tool(name, params)
        assert not value.isError
        return value.structuredContent

    async def scenario():
        async with (
            bridge(a, "Studio") as (ar, aw),
            ClientSession(ar, aw) as one,
            bridge(b, "Laptop") as (br, bw),
            ClientSession(br, bw) as two,
        ):
            await one.initialize()
            await two.initialize()
            j1 = (await invoke(one, "start_job", title="Build UI", agent="Codex", mode="Build"))[
                "id"
            ]
            j2 = (
                await invoke(two, "start_job", title="Design API", agent="Claude Code", mode="Plan")
            )["id"]
            async with asyncio.timeout(28):
                while True:
                    snapshot = await invoke(one, "workspace_status")
                    if snapshot["exchanges"] and snapshot["exchanges"][0]["status"] == "answered":
                        break
                    await asyncio.sleep(0.4)
            assert [j["device"] for j in snapshot["jobs"]] == ["Studio", "Laptop"]
            assert all(j["bridge"] for j in snapshot["jobs"])
            [intro] = snapshot["exchanges"]
            assert intro["kind"] == "plan" and intro["reply_via"] == "bridge"
            assert all(t in intro["question"] + intro["answer"] for t in ("Build UI", "Design API"))
            assert all(j["signal"]["mcp"] == "online" for j in snapshot["jobs"])
            held = await invoke(two, "claim_files", job=j2, paths=["src/schema.py"])
            blocked = await invoke(one, "claim_files", job=j1, paths=["src/schema.py"])
            lease = blocked["blocked"][0]["lease"]
            assert lease == held["acquired"][0]["id"]
            sent = await invoke(
                one, "ask_agent", job=j1, to=j2, text="What is the identifier?", lease=lease
            )
            incoming = await invoke(two, "agent_inbox", job=j2)
            assert incoming["questions"][0]["id"] == sent["id"]
            assert incoming["file_requests"][0]["question"] == sent["id"]
            await invoke(two, "answer_agent", job=j2, question=sent["id"], text="project_id")
            results = await invoke(one, "agent_inbox", job=j1)
            assert results["exchanges"][0]["answer"] == "project_id"
            assert results["file_requests"][0]["answered"]
            assert (await invoke(one, "room_messages"))["messages"] == []
            await invoke(one, "finish_job", job=j1)
            await invoke(two, "finish_job", job=j2)
            assert (await invoke(one, "workspace_status"))["jobs"] == []

    asyncio.run(scenario())
