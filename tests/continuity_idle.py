"""Opt-in 61-minute idle test. Run pytest -s tests/continuity_idle.py separately."""

import asyncio
import json
import time
import tomllib

import httpx
from conftest import auth
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_continuity import brief, decide, propose
from test_continuity_network import station
from test_network import live  # noqa: F401


async def idle(api, owner, client):
    config = tomllib.loads((client["root"] / ".codex/config.toml").read_text(encoding="utf8"))
    cfg = config["mcp_servers"]["angysync"]
    # Only run the locally installed client. Never fetch a different version for this check.
    assert cfg["args"][:3] == ["-I", "-m", "angysync"]
    params = StdioServerParameters(command=cfg["command"], args=cfg["args"], env=client["env"])
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as mcp:
        await mcp.initialize()

        async def call(name, **kwargs):
            out = await mcp.call_tool(name, kwargs)
            if out.isError:
                raise RuntimeError(name + " failed")
            return out.structuredContent or json.loads(out.content[0].text)

        identifier = client["job"]
        assert (await call("workspace_status"))["paired_job"] == identifier

        def observe():
            state = api.get("/v1/state", headers=client["member"]).raise_for_status().json()
            active = next((j for j in state["jobs"] if j["id"] == identifier), None)
            assert active is not None, "Job disappeared from the map"
            assert active["connection"] == "online" and not state["leases"]
            return active

        first = observe()
        started = time.monotonic()
        oldest, samples, changes, next_summary = 0, 0, 0, 300
        previous = first["last_sync"]
        print("Local MCP ready. No files reserved. Starting real idle interval.", flush=True)
        while time.monotonic() - started < 3665:
            # A member only reads the roster. No calls go to the agent during this hour.
            await asyncio.sleep(15)
            observed = observe()
            samples += 1
            if observed["last_sync"] > previous:
                changes += 1
            previous = observed["last_sync"]
            oldest = max(oldest, time.time() - previous)
            assert observed["last_activity"] == first["last_activity"]
            elapsed = time.monotonic() - started
            if elapsed >= next_summary:
                print(
                    f"{elapsed:.1f}s, {samples} samples, {changes} new check-ins, "
                    f"maximum check-in age {oldest:.2f}s",
                    flush=True,
                )
                next_summary += 300
        last = observe()
        assert last["last_seen"] - first["last_seen"] > 3600
        assert last["last_sync"] - first["last_sync"] > 3600
        assert samples > 210 and changes > 200 and oldest < 45
        summary = brief(api, owner)
        assert summary["active"][0]["id"] == identifier
        assert summary["active"][0]["connection"] == "online"
        assert not summary["reserved"] and summary["goal"]["title"] == "Upload demo"
        result = await call("workspace_status")
        assert result["paired_job"] == identifier and not result["leases"]
        message = "Available after idle verification"
        progress = await call("report_progress", title=message)
        assert progress["id"] == identifier
        assert observe()["title"] == progress["title"] == f"Working · {message}"
        await call("finish_job", job=identifier)
        assert not brief(api, owner)["active"]
        print(f"{samples} samples, maximum check-in age {oldest:.2f}s. Task closed.", flush=True)


def test_real_idle_beyond_one_hour(live, tmp_path):  # noqa: F811
    url, env = live
    with httpx.Client(base_url=url, trust_env=False, timeout=12) as api:
        owner = (
            api.post(
                "/v1/workspaces",
                headers=auth(env["ANGYSYNC_ADMIN_KEY"]),
                json={"display": "Mai", "name": "Presence test"},
            )
            .raise_for_status()
            .json()
        )
        goal = propose(api, owner, title="Upload demo").raise_for_status().json()
        decide(api, owner, goal["id"], "approve").raise_for_status()
        client = station(api, owner, env, tmp_path / "sample", "codex")
        asyncio.run(idle(api, owner, client))
