"""Black box test of a project MCP server and another developer's CLI watcher."""

import asyncio
import json
import subprocess
import sys
import time
import tomllib
from contextlib import contextmanager

import httpx
import pytest
from conftest import auth, invite, join
from test_continuity import decide, propose
from test_continuity_drafts import FILES, act, build, show
from test_continuity_git import git
from test_network import command, live  # noqa: F401
from test_pairing import link


def station(api, person, env, root, kind):
    (root / "src").mkdir(parents=True)
    env = {**env, "ANGYSYNC_HOME": str(root.parent / (kind + "-private"))}
    env.pop("ANGYSYNC_ADMIN_KEY")
    url = str(api.base_url)
    code = link(api, person)
    flags = ["--codex"] if kind == "codex" else []
    response = command(root, env, "pair", url + "/connect/" + kind + "#" + code, "--flow", *flags)
    assert "Flow hooks configured" in response and code not in response
    args = ["agent", "remember", "--device", kind.capitalize(), "--folder", "src"]
    preview = json.loads(command(root, env, *args))
    assert preview["folders"] == ["src"]
    person_headers = auth(person["token"])
    assert not api.get("/v1/brief", headers=person_headers).json()["devices"]
    request = json.loads(command(root, env, *args, "--confirm"))
    api.post("/v1/devices/" + request["id"] + "/approve", headers=person_headers).raise_for_status()
    status = json.loads(command(root, env, "agent", "status"))
    assert status["brief"]["goal"]["title"] == "Upload demo"
    assert status["brief"]["devices"] == [] and not status["leases"]
    return dict(member=person_headers, root=root, env=env, job=status["paired_job"])


def wait_until(fetch, timeout=35):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fetch()
        if value:
            return value
        time.sleep(0.25)
    pytest.fail("Timed out waiting for the paired client")


@contextmanager
def watching(station):
    process = subprocess.Popen(
        [sys.executable, "-m", "angysync", "--root", str(station["root"]), "agent", "watch"],
        env=station["env"],
        stdout=subprocess.DEVNULL,
    )
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=20)


async def send(api, a):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    config = tomllib.loads((a["root"] / ".codex" / "config.toml").read_text("utf-8"))[
        "mcp_servers"
    ]["angysync"]
    # Exercise the actual generated venv launcher when running in an editable environment.
    # Avoid reaching out to the public repository in standalone test runners.
    if config["args"][0] == "--from":
        config = {
            "command": sys.executable,
            "args": ["-m", "angysync", "--root", str(a["root"]), "agent", "mcp"],
        }
    params = StdioServerParameters(command=config["command"], args=config["args"], env=a["env"])
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()

        async def call(name, **body):
            res = await session.call_tool(name, body)
            assert not res.isError, res.content
            return res.structuredContent or json.loads(res.content[0].text)

        state = await call("workspace_status")
        assert state["paired_job"] == a["job"] and state["brief"]["goal"]["title"] == "Upload demo"
        assert not state["share_prompts"] and not state["leases"]
        assert next(j for j in state["jobs"] if j["id"] == a["job"])["signal"]["mcp"] == "online"
        for name, data in FILES.items():
            (a["root"] / name).write_bytes(data)
        (a["root"] / "src" / "extra.py").write_text("Unselected")
        build(api, a).raise_for_status()
        await asyncio.to_thread(wait_until, lambda: show(api, a)["batch"])
        ready = show(api, a)
        assert ready["pending"] == 0 and len(ready["files"]) == 2
        await call(
            "draft_note",
            draft=ready["id"],
            revision=ready["revision"],
            batch=ready["batch"],
            note="Retry the broken connection",
            outcome="failed",
        )
        paused = act(api, a, ready, "pause").raise_for_status().json()
        assert paused["reported_by"] == "agent" and paused["outcome"] == "failed"
        await call("finish_job", job=a["job"])
        return paused


@pytest.mark.parametrize("use_git", [False, True], ids=["plain", "git"])
def test_network_mcp_to_cli_and_remembered_restart(live, tmp_path, use_git):  # noqa: F811
    url, env = live
    with httpx.Client(base_url=url, trust_env=False) as api:
        owner = (
            api.post(
                "/v1/workspaces",
                headers=auth(env["ANGYSYNC_ADMIN_KEY"]),
                json={"name": "Demo", "display": "Mai"},
            )
            .raise_for_status()
            .json()
        )
        friend = join(api, invite(api, owner), "Bee")
        proposal = propose(api, owner, title="Upload demo").raise_for_status().json()
        decide(api, owner, proposal["id"], "approve").raise_for_status()
        a = station(api, owner, env, tmp_path / "first project", "codex")
        b = station(api, friend, env, tmp_path / "second project", "claude")
        if use_git:
            # In the real stdio worker a Git subprocess must never attach to
            # the pipe that carries MCP requests, including on Windows.
            for name, content in FILES.items():
                (a["root"] / name).write_bytes(content)
            git(a["root"], "init", "-q")
            git(a["root"], "add", *FILES)
            git(a["root"], "commit", "-qm", "Base")
            original = git(a["root"], "rev-parse", "HEAD")
            git(b["root"], "init", "-q")
            git(b["root"], "fetch", "-q", str(a["root"]), "HEAD")
            git(b["root"], "checkout", "-q", "--detach", "FETCH_HEAD")
        event = {
            "cwd": str(a["root"]),
            "hook_event_name": "UserPromptSubmit",
            "prompt": "Not for the workspace",
        }
        hook = command(a["root"], a["env"], "flow-hook", "codex", stdin=json.dumps(event))
        assert "Upload demo" in hook and event["prompt"] not in hook
        paused = asyncio.run(send(api, a))
        assert not api.get("/v1/files", headers=b["member"]).json()["files"]
        assert event["prompt"] not in api.get("/v1/brief", headers=b["member"]).text
        refreshed = command(a["root"], a["env"], "flow-hook", "codex", stdin=json.dumps(event))
        assert "Upload demo" in refreshed and "Retry the broken connection" in refreshed
        assert event["prompt"] not in refreshed
        again = json.loads(command(a["root"], a["env"], "agent", "status"))
        assert again["paired_job"] != a["job"] and not again["leases"]
        assert again["brief"]["drafts"][0]["state"] == "paused"
        with watching(b) as worker:
            act(api, b, paused, "take").raise_for_status()

            def installed():
                item = show(api, b)
                return item["holder"] == b["job"] and not item["warning"]

            wait_until(installed)

            def watcher_online():
                jobs = api.get("/v1/state", headers=b["member"]).raise_for_status().json()["jobs"]
                active = next(j for j in jobs if j["id"] == b["job"])
                assert active["signal"]["mcp"] == "unknown"
                return active["signal"]["watch"] == "online"

            wait_until(watcher_online)
            assert worker.poll() is None
            for name, data in FILES.items():
                assert (b["root"] / name).read_bytes() == data
            assert not (b["root"] / "src/extra.py").exists()
            (b["root"] / "src/api.py").write_text("def upload(): return True")
            wait_until(lambda: show(api, b)["batch"] != paused["batch"])
            final = show(api, b)
            assert final["outcome"] == "unknown" and not final["warning"]
            assert (
                len(act(api, b, final, "publish", goal=1).raise_for_status().json()["published"])
                == 2
            )
        assert len(api.get("/v1/files", headers=a["member"]).json()["files"]) == 2
        assert (a["root"] / "src/api.py").read_bytes() == FILES["src/api.py"]
        resumed = json.loads(command(b["root"], b["env"], "agent", "status"))
        assert resumed["paired_job"] != b["job"] and not resumed["leases"]
        assert resumed["brief"]["published"][0]["batch"] == final["batch"]
        if use_git:
            assert final["git"] == original.decode()
            for user in (a, b):
                assert git(user["root"], "rev-parse", "HEAD") == original
                assert not git(user["root"], "diff", "--cached", "--name-only")
