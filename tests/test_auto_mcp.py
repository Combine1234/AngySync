"""Run real MCP initialization, roots requests and user elicitation over memory streams."""

import asyncio
import json

import pytest
from conftest import auth, start, workspace
from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session as connect
from test_auto import account, checkout, rooms  # noqa: F401
from test_pairing import link, redeem

from angysync.auto_mcp import AutoClient
from angysync.bridge import make_bridge
from angysync.client import Binding, config_path, read_binding, save_binding
from angysync.paired import _file

pytestmark = pytest.mark.usefixtures("account")


def test_paired_session_wins_over_prior_member_and_cannot_fall_back(tmp_path, api, team):
    folder = tmp_path / "source"
    other = workspace(api, "Selected team")
    worker = start(api, other, "Worker")
    grant = redeem(api, link(api, other)).json()
    path = _file(folder)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "job": grant["id"],
                "token": grant["token"],
                "server": "http://localhost:8844",
                "room": other["room"],
            }
        )
    )

    async def check():
        route = AutoClient(None, None, client_root=True)
        async with connect(make_bridge(route)) as session:
            # The old membership lacks a verified room. No member fallback or implicit fix.
            blocked = await session.call_tool("workspace_status", {"project_dir": str(folder)})
            assert blocked.isError and "mismatch" in blocked.content[0].text
            assert (await session.call_tool("start_job", {"title": "No fallback"})).isError
            config_path(folder).unlink()
            save_binding(
                Binding(folder, "http://localhost:8844", team[0]["token"], team[0]["room"])
            )
            assert (await session.call_tool("workspace_status", {})).isError
            config_path(folder).unlink()
            save_binding(Binding(folder, "http://localhost:8844", other["token"], other["room"]))
            state = await session.call_tool("workspace_status", {})
            assert not state.isError, state.content
            assert state.structuredContent["role"] == "agent"
            page = await session.call_tool("workspace_status", {"brief_only": True, "after": 0})
            assert page.structuredContent["brief"]["page_after"] == 0
            assert "jobs" not in page.structuredContent
            compact = await session.call_tool("workspace_status", {"overview": True})
            assert compact.structuredContent["paired_job"] == grant["id"]
            assert "brief" not in compact.structuredContent
            assert state.structuredContent["room"]["name"] == "Selected team"
            assert state.structuredContent["paired_job"] == grant["id"]
            assert (await session.call_tool("start_job", {"title": "Not allowed"})).isError
            plan = await session.call_tool(
                "assign_tasks",
                {"tasks": [{"ref": "review", "task": "Check sign-in", "to": worker}]},
            )
            assert plan.structuredContent["assignments"][0]["sender"] == grant["id"]
            assert not (await session.call_tool("finish_job", {"job": grant["id"]})).isError
            assert not path.exists()
            state = await session.call_tool("workspace_status", {})
            assert state.structuredContent["connection"] == "needs_pairing"
            assert (await session.call_tool("start_job", {"title": "No fallback"})).isError

    asyncio.run(check())
    assert not api.get("/v1/state", headers=auth(team[0]["token"])).json()["jobs"]


def test_running_member_bridge_stops_if_a_grant_arrives(tmp_path, api, team):
    folder = tmp_path / "source"

    async def check():
        async with connect(make_bridge(AutoClient(folder, None))) as session:
            assert not (await session.call_tool("workspace_status", {})).isError
            _file(folder).parent.mkdir(parents=True)
            _file(folder).write_text("{}")
            assert (await session.call_tool("start_job", {"title": "No fallback"})).isError

    asyncio.run(check())
    assert not api.get("/v1/state", headers=auth(team[0]["token"])).json()["jobs"]


def test_mcp_chat_decision_and_job_isolation(tmp_path, api, team):
    root = checkout(tmp_path / "New")

    async def check():
        route = AutoClient(root, None)
        async with connect(make_bridge(route)) as session:
            before = await session.call_tool("choose_project", {"decision": "add"})
            assert before.isError
            first = await session.call_tool("workspace_status", {})
            assert not first.isError, first.content
            assert first.structuredContent["connection"] == "needs_choice"
            assert len(rooms(api, team)) == 1
            assert "angy_" not in str(first)
            assert (await session.call_tool("start_job", {"title": "Not yet"})).isError
            result = await session.call_tool("choose_project", {"decision": "add"})
            assert not result.isError, result.content
            state = result.structuredContent
            assert state["room"]["name"] == "New"
            assert state["me"] != team[0]["id"]
            assert "angy_" not in str(state)
            job = await session.call_tool("start_job", {"title": "Connected"})
            assert not job.isError
            parent = AutoClient(root.parent / "source", None)
            async with connect(make_bridge(parent)) as other:
                original = await other.call_tool("workspace_status", {})
                assert original.structuredContent["jobs"] == []
                assert original.structuredContent["room"]["name"] == "Studio"
            assert (await session.call_tool("choose_project", {"decision": "private"})).isError

    asyncio.run(check())


@pytest.mark.parametrize("answer", ["add", "private", "cancel", "decline"])
def test_mcp_editor_root_and_form(tmp_path, api, team, answer):
    root = checkout(tmp_path / "Some new app")
    calls = []

    async def roots(ctx):
        return types.ListRootsResult(roots=[types.Root(uri=root.as_uri())])

    async def ask(ctx, request):
        calls.append(request.message)
        if answer in ("cancel", "decline"):
            return types.ElicitResult(action=answer)
        return types.ElicitResult(action="accept", content={"decision": answer})

    async def check():
        route = AutoClient(None, None)
        async with connect(
            make_bridge(route), list_roots_callback=roots, elicitation_callback=ask
        ) as session:
            for _ in range(2):
                response = await session.call_tool("workspace_status", {})
                assert not response.isError, response.content
                result = response.structuredContent
                assert "angy_" not in str(result)
                if answer == "add":
                    assert result["connection"] == "connected"
                    assert result["room"]["name"] == root.name
                    assert read_binding(root).root == root
                else:
                    assert result["connection"] == (
                        "private" if answer == "private" else "cancelled"
                    )
                    assert not result["share_prompts"]
                    assert (await session.call_tool("start_job", {"title": "Blocked"})).isError
                    assert not (route.active or route.project.binding)
                    assert config_path(root).exists() == (answer == "private")
            assert len(calls) == 1 and root.name in calls[0]
            assert (await session.call_tool("choose_project", {"decision": "add"})).isError
            assert len(rooms(api, team)) == (2 if answer == "add" else 1)

    asyncio.run(check())


def test_mcp_multiple_roots_does_not_guess(tmp_path, api, team):
    async def roots(ctx):
        return types.ListRootsResult(
            roots=[types.Root(uri=p.as_uri()) for p in [tmp_path, tmp_path / "source"]]
        )

    async def check():
        async with connect(
            make_bridge(AutoClient(None, None)), list_roots_callback=roots
        ) as session:
            result = await session.call_tool("workspace_status", {})
            assert result.isError
            assert "--root" in str(result.content)
            assert len(rooms(api, team)) == 1

    asyncio.run(check())


def test_switch_editor_project_never_reuses_consent_or_jobs(tmp_path, api, team):
    original = tmp_path / "source"
    next_project = checkout(tmp_path / "another")
    current = [next_project]

    async def roots(ctx):
        return types.ListRootsResult(roots=[types.Root(uri=current[0].as_uri())])

    async def check():
        client = AutoClient(None, None)
        async with connect(make_bridge(client), list_roots_callback=roots) as session:

            async def status():
                return await session.call_tool("workspace_status", {})

            assert (await status()).structuredContent["connection"] == "needs_choice"
            current[0] = original
            assert (await session.call_tool("choose_project", {"decision": "add"})).isError
            assert not config_path(next_project).exists()
            assert (await status()).structuredContent["room"]["name"] == "Studio"
            job = (await session.call_tool("start_job", {"title": "First"})).structuredContent
            current[0] = next_project
            assert (await status()).isError
            assert (await session.call_tool("start_job", {"title": "Do not leak"})).isError
            current[0] = original
            assert len((await status()).structuredContent["jobs"]) == 1
            assert not (await session.call_tool("finish_job", {"job": job["id"]})).isError
            current[0] = next_project
            assert (await status()).structuredContent["connection"] == "needs_choice"
            decision = await session.call_tool("choose_project", {"decision": "private"})
            assert decision.structuredContent["connection"] == "private"
            assert (await session.call_tool("start_job", {"title": "Private"})).isError
            assert len(rooms(api, team)) == 1

    asyncio.run(check())


def test_existing_bridge_stops_if_folder_goes_private(tmp_path):
    from angysync.auto import Project

    root = tmp_path / "source"

    async def check():
        async with connect(make_bridge(AutoClient(root, None))) as session:
            assert not (await session.call_tool("workspace_status", {})).isError
            config_path(root).unlink()
            Project(root).decide("private")
            assert (await session.call_tool("start_job", {"title": "No leak"})).isError
            result = await session.call_tool("workspace_status", {})
            assert result.structuredContent == {"connection": "private", "share_prompts": False}

    asyncio.run(check())


def test_temporary_launcher_uses_trusted_client_folder_once(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.chdir(tempfile.gettempdir())

    async def check():
        async with connect(make_bridge(AutoClient(None, None, client_root=True))) as session:
            first = await session.call_tool("workspace_status", {})
            assert first.structuredContent["connection"] == "needs_project"
            for path in ("relative", tempfile.gettempdir(), "//host/share"):
                assert (await session.call_tool("workspace_status", {"project_dir": path})).isError
            selected = await session.call_tool(
                "workspace_status", {"project_dir": str(tmp_path / "source")}
            )
            assert selected.structuredContent["room"]["name"] == "Studio"
            assert (
                await session.call_tool("workspace_status", {"project_dir": str(tmp_path)})
            ).isError
            assert (await session.call_tool("start_job", {"title": "Outside"})).isError

    asyncio.run(check())


def test_client_folder_cannot_override_editor_or_fixed_root(tmp_path):
    original = tmp_path / "source"

    async def roots(ctx):
        return types.ListRootsResult(roots=[types.Root(uri=original.as_uri())])

    async def check():
        for client in (AutoClient(None, None, client_root=True), AutoClient(original, None)):
            async with connect(make_bridge(client), list_roots_callback=roots) as session:
                assert (
                    await session.call_tool("workspace_status", {"project_dir": str(tmp_path)})
                ).isError
                assert (await session.call_tool("workspace_status", {})).structuredContent["room"][
                    "name"
                ] == "Studio"

    asyncio.run(check())
