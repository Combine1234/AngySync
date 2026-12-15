"""Run a real host twice without relying on developer accounts, folders or tunnels."""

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
from angysync.host import _exclusive, _read_tunnel


@contextmanager
def running_host(env, root):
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
        command(first, env, "--local", "finish", "1")
    assert not (settings / "host" / "running.json").exists()
    command(first, env, "--local", "map", code=1)
    with running_host(env, first):
        assert command(first, env, "--local", "token") == owner
        board = command(first, env, "--local", "map")
        assert "asset.bin" in board and "Version two" in board and "Beam" in board
        assert "src/home.ts" not in board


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
