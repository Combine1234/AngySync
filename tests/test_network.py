"""Black box checks across isolated folders and processes connected over real TCP."""

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time

import httpx
import pytest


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
    job = command(a, env, "start", "Cart", "--id-only")
    command(a, env, "claim", job, "src/cart.py")
    second = command(b, env, "start", "Rounding", "--id-only")
    assert json.loads(command(b, env, "claim", second, "src/cart.py", code=3))["blocked"]
    assert not json.loads(command(a, env, "inbox"))["conflicts"]
    assert json.loads(command(b, env, "inbox"))["conflicts"][0]["job"] == second
    command(a, env, "finish", job)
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
