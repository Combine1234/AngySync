"""A connected worker can see only its own public task, even on older providers."""

import asyncio
import json

import pytest
from conftest import auth
from mcp.shared.memory import create_connected_server_and_client_session as connect
from test_pairing import link, redeem

from angysync import worker
from angysync.client import Client, config_path
from angysync.paired import _file


@pytest.fixture
def delegation(api, team, tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "settings"))
    folder = tmp_path / "project"
    folder.mkdir()
    parent = redeem(api, link(api, team[0])).json()
    job = parent["id"]
    room = team[0]["room"]
    record = {"job": job, "room": room, "token": parent["token"], "server": "http://localhost:8844"}
    path = _file(folder)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(record), encoding="utf8")
    for ref in ("reviewer", "other"):
        api.post(
            f"/v1/jobs/{job}/subagents",
            headers=auth(parent["token"]),
            json={"agent": "Antigravity", "ref": ref, "task": "Review " + ref, "status": "waiting"},
        ).raise_for_status()
    monkeypatch.setattr(worker, "Client", lambda b: Client(b, api))
    return folder, room, parent


def test_child_reads_and_finishes_only_its_own_assignment(api, team, delegation):
    folder, room, parent = delegation

    async def check():
        async with connect(worker.make_worker(folder, room, "reviewer")) as s:
            assert {x.name for x in (await s.list_tools()).tools} == {
                "workspace_status",
                "report_progress",
                "finish_assignment",
            }
            state = (await s.call_tool("workspace_status", {})).structuredContent
            assert state["assignment"]["task"] == "Review reviewer"
            assert state["connection"] == "connected" and not state["share_prompts"]
            assert not {"token", "jobs", "members", "paired_job", "exchanges", "leases"} & set(
                state
            )
            assert "other" not in str(state)
            assert (await s.call_tool("finish_assignment", {"result": "Too soon"})).isError
            assert (await s.call_tool("report_progress", {"progress": "agent_" + "x" * 43})).isError
            assert (await s.call_tool("report_progress", {"progress": "x" * 241})).isError
            assert not (
                await s.call_tool("report_progress", {"progress": "Checking lifecycle"})
            ).isError
            result = await s.call_tool("finish_assignment", {"result": "Two cases to test"})
            assert result.structuredContent["assignment"]["status"] == "completed"
            assert (await s.call_tool("report_progress", {"progress": "Reopen"})).isError

    asyncio.run(check())
    state = api.get("/v1/state", headers=auth(team[0]["token"])).json()
    job = next(item for item in state["jobs"] if item["id"] == parent["id"])
    first, other = job["subagents"]
    assert first["progress"] == "Two cases to test"
    assert other["progress"] is None and other["status"] == "waiting"


@pytest.mark.parametrize("kind", ["unknown", "private", "different-room", "ended", "no-grant"])
def test_no_worker_access_without_authorized_handoff(delegation, api, kind):
    folder, room, parent = delegation
    if kind == "private":
        path = config_path(folder)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"private": True}), encoding="utf8")
    elif kind == "different-room":
        room = "0" * 24
    elif kind == "ended":
        api.post(
            "/v1/jobs/" + parent["id"] + "/finish", headers=auth(parent["token"])
        ).raise_for_status()
    elif kind == "no-grant":
        _file(folder).unlink()
    ref = "missing" if kind == "unknown" else "reviewer"

    async def check():
        async with connect(worker.make_worker(folder, room, ref)) as s:
            result = (await s.call_tool("workspace_status", {})).structuredContent
            assert not result["share_prompts"] and "assignment" not in result
            assert result["connection"] == {"private": "private", "unknown": "waiting"}.get(
                kind, "needs_pairing"
            )
            assert (await s.call_tool("report_progress", {"progress": "No write"})).isError

    asyncio.run(check())
