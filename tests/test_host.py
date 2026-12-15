"""Run a real host twice without relying on developer accounts, folders or tunnels."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from test_network import command

from angysync.board import render
from angysync.client import Problem
from angysync.host import _exclusive, _owner, _read_tunnel, rotate_owner


@contextmanager
def running_host(env, root, *, port=None):
    if port is None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "angysync",
            "host",
            "--port",
            str(port),
            "--name",
            "Pilot",
            "--as",
            "Mai",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
    )
    try:
        with httpx.Client(timeout=1, trust_env=False) as http:
            for _ in range(200):
                if process.poll() is not None:
                    pytest.fail("Local host failed to start")
                try:
                    res = http.get(url + "/health")
                    if res.is_success and res.json().get("instance"):
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                pytest.fail("Local host unavailable")
            assert http.get(url + "/v1/state").status_code == 401
            yield url
        command(root, env, "host", "--stop")
        logs = process.communicate(timeout=15)[0]
        assert process.returncode == 0
        assert not any(s in logs for s in ("angy_", "join_", "internal_"))
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)


def test_immediate_host_restart_after_keep_alive(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANGYSYNC_")}
    env.update(ANGYSYNC_HOME=str(tmp_path / "settings"), PYTHONUTF8="1")
    with httpx.Client(trust_env=False) as client:
        with running_host(env, tmp_path) as url:
            port = int(url.rsplit(":", 1)[1])
            with pytest.raises(OSError), socket.create_server(("127.0.0.1", port)):
                pytest.fail("An active listener must remain exclusive")
            # Keep a connection open until shutdown so the host closes first.
            previous = client.get(url + "/health").json()["instance"]
        with running_host(env, tmp_path, port=port) as restarted:
            assert restarted == url
            assert client.get(url + "/health").json()["instance"] != previous


def test_local_host_rejoin_and_public_link(tmp_path):
    settings = tmp_path / "settings"
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANGYSYNC_")}
    env.update(ANGYSYNC_HOME=str(settings), PYTHONUTF8="1")
    first = tmp_path / "first"
    friend = tmp_path / "second"
    first.mkdir()
    friend.mkdir()
    with running_host(env, first) as url:
        owner = command(first, env, "--local", "token")
        assert owner.startswith("angy_")
        assert not list(first.iterdir())
        link = command(first, env, "--local", "invite", "--link")
        assert link.startswith(url + "/#invite=join_")
        command(friend, {**env, "ANGYSYNC_INVITE": link}, "join", "--as", "Beam")
        with pytest.raises(Problem):
            with _exclusive(settings / "host"):
                pytest.fail("Second host should be refused")
        command(first, env, "--local", "start", "Design", "--agent", "Codex", "--device", "Studio")
        command(friend, env, "start", "API", "--agent", "Claude")
        command(first, env, "--local", "claim", "1", "src/home.ts")
        q = json.loads(command(first, env, "--local", "ask", "1", "2", "What version?"))
        command(friend, env, "answer", "2", str(q["id"]), "Version two")
        board = command(first, env, "--local", "map")
        for term in ("Mai", "Beam", "Studio → Codex", "src/home.ts", "Claude", "Version two"):
            assert term in board
        assert owner not in board
        assert not list(friend.iterdir())
        (friend / "asset.bin").write_bytes(b"shared test")
        command(friend, env, "put", "asset.bin")
        command(first, env, "--local", "leave", code=1)
        command(first, env, "--local", "plan", "1", "Final draft", "--mode", "Review")
        command(first, env, "--local", "finish", "1")
        updates = json.loads(command(first, env, "--local", "activity", "--job", "1"))["updates"]
        assert [u["kind"] for u in updates] == ["finished", "progress", "started"]
        assert updates[1]["mode"] == "Review"
        assert "Version two" in command(first, env, "--local", "exchanges", "--job", "1")
    assert not (settings / "host" / "running.json").exists()
    command(first, env, "--local", "map", code=1)
    with running_host(env, first):
        assert command(first, env, "--local", "token") == owner
        board = command(first, env, "--local", "map")
        assert "asset.bin" in board and "Version two" in board and "Beam" in board
        assert "src/home.ts" not in board


def test_owner_rotation_preserves_members_and_jobs(tmp_path):
    settings = tmp_path / "settings"
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANGYSYNC_")}
    env.update(ANGYSYNC_HOME=str(settings), PYTHONUTF8="1")
    base = tmp_path / "work"
    base.mkdir()
    with running_host(env, base) as url:
        old = command(base, env, "--local", "token")
        link = command(base, env, "--local", "invite", "--link")
        command(base, {**env, "ANGYSYNC_INVITE": link}, "join", "--as", "Peer")
        command(base, env, "--local", "start", "Verify new login")
        result = command(base, env, "host", "--rotate-owner")
        assert "angy_" not in result
        with httpx.Client(base_url=url, trust_env=False) as client:
            assert (
                client.get("/v1/state", headers={"Authorization": "Bearer " + old}).status_code
                == 401
            )
        new = command(base, env, "--local", "token")
        assert old != new
        assert "Verify new login" in command(base, env, "--local", "map")
        assert "Verify new login" in command(base, env, "map")
    with running_host(env, base):
        assert new == command(base, env, "--local", "token")
        assert "Peer" in command(base, env, "--local", "map")


def test_running_mcp_follows_local_owner_rotation(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = {k: v for k, v in os.environ.items() if not k.startswith("ANGYSYNC_")}
    env.update(ANGYSYNC_HOME=str(tmp_path / "settings"), PYTHONUTF8="1")

    async def scenario():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "angysync", "--root", str(tmp_path), "--local", "mcp"],
            env=env,
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            original = await session.call_tool("workspace_status", {})
            assert not original.isError and original.structuredContent["role"] == "owner"
            await asyncio.to_thread(command, tmp_path, env, "host", "--rotate-owner")
            created = await session.call_tool("start_job", {"title": "After rotation"})
            assert not created.isError
            current = await session.call_tool("workspace_status", {})
            assert not current.isError and current.structuredContent["role"] == "owner"
            assert original.structuredContent["me"] == current.structuredContent["me"]
            assert [j["id"] for j in current.structuredContent["jobs"]] == [
                created.structuredContent["id"]
            ]

    with running_host(env, tmp_path):
        asyncio.run(scenario())


def test_owner_matches_key_across_rooms_and_interrupted_rotation(tmp_path):
    from angysync.client import private_write
    from angysync.room import add_member
    from angysync.store import Store, digest, issue

    store = Store(tmp_path / "data", "test-only")
    with store.db(write=True) as db:
        db.execute("INSERT INTO rooms(id,name,created) VALUES('a','Other',1),('b','Primary',2)")
        other = add_member(db, "a", "Another owner", "owner")
        owner = add_member(db, "b", "My name", "owner")
    key = tmp_path / "owner.key"
    pending = tmp_path / "owner.pending"
    private_write(key, owner["token"])
    private_write(pending, issue("angy"))
    assert _owner(store, tmp_path, "unused", "unused") == "Primary"
    assert not pending.exists() and key.read_text() == owner["token"]
    rotate_owner(tmp_path)
    changed = key.read_text()
    assert changed != owner["token"]
    private_write(pending, changed)
    private_write(key, owner["token"])
    assert _owner(store, tmp_path, "unused", "unused") == "Primary"
    assert not pending.exists() and key.read_text() == changed
    private_write(key, issue("angy"))
    with pytest.raises(Problem, match="does not match"):
        rotate_owner(tmp_path)
    with store.db() as db:
        assert set(row[0] for row in db.execute("SELECT digest FROM members")) == {
            digest(other["token"]),
            digest(changed),
        }


def test_rotation_updates_only_this_owners_linked_project_keys(tmp_path):
    from fastapi.testclient import TestClient

    from angysync.server import create_app

    app = create_app(tmp_path / "data", "test-only")
    _owner(app.state.store, tmp_path, "Main", "Mai")
    key = tmp_path / "owner.key"

    def headers(token):
        return {"Authorization": "Bearer " + token}

    with TestClient(app) as api:
        home = headers(key.read_text())
        project = api.post("/v1/projects", json={"name": "Assets"}, headers=home).json()
        old = headers(project["token"])
        child = api.post("/v1/projects", json={"name": "Textures"}, headers=old).json()
        rotate_owner(tmp_path)
        for previous in [home, old, headers(child["token"])]:
            assert api.get("/v1/state", headers=previous).status_code == 401
        current = headers(key.read_text())
        for item in [project, child]:
            opened = api.post("/v1/projects/" + item["room"] + "/open", headers=current).json()
            assert opened["id"] == item["id"] and opened["token"] != item["token"]
            current = headers(opened["token"])
            assert api.get("/v1/state", headers=current).is_success


def test_tunnel_registration_and_closed_stream(capsys):
    for named, url in [
        (None, "https://dry-run.trycloudflare.com"),
        ("https://workspace.example", "https://workspace.example"),
    ]:
        store = SimpleNamespace(public_url=None)

        def lines(store=store, url=url):
            yield "private output with TOKEN_GOES_HERE\n"
            yield " | https://dry-run.trycloudflare.com  |\n"
            assert store.public_url is None
            yield "INF Registered tunnel connection\n"
            assert store.public_url == url

        _read_tunnel(store, SimpleNamespace(stdout=lines()), named)
        assert store.public_url is None
        stdout = capsys.readouterr().out
        assert url in stdout and "TOKEN_GOES_HERE" not in stdout


def test_terminal_render_boundaries():
    info = {
        "room": {"name": "First"},
        "members": [],
        "jobs": [],
        "leases": [],
        "storage": {"used": 0, "quota": 0},
    }
    rows = render(info, [], [], 24)
    assert all(len(text) <= 24 for _, text in rows)
    info["room"]["name"] = "x\x1b[2J"
    with pytest.raises(ValueError):
        render(info, [], [], 80)
