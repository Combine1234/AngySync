"""A delegation belongs to exactly one public parent task, including for paired bridges."""

import asyncio
import io
import json
import sys
from types import SimpleNamespace

import pytest
from conftest import start, workspace
from test_exchanges import get, send
from test_pairing import link, redeem

from angysync.bridge import make_bridge
from angysync.cli import hook_command
from angysync.client import Binding, Client
from angysync.hooks import handle
from angysync.store import issue


@pytest.mark.parametrize("event", ["SubagentStart", "SubagentStop"])
def test_unavailable_subagent_reporting_is_nonblocking(monkeypatch, tmp_path, capsys, event):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "home"))
    payload = json.dumps({"hook_event_name": event, "cwd": str(tmp_path)}).encode()
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload)))
    assert hook_command(SimpleNamespace(root=None, kind="codex", local=False)) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {}
    assert "subagent status" in captured.err


def test_delegations_stay_under_their_parent_and_stop_with_it(api, team):
    owner, peer, _ = team
    outside = workspace(api, "Other")
    first, second = (start(api, owner, agent="Codex") for _ in range(2))
    draft = {"ref": "qa", "agent": "Reviewer", "task": "Check keyboard navigation"}
    for user in (outside, peer):
        assert send(api, user, first, "subagents", **draft).status_code == 404
    for job in (first, second):
        send(api, owner, job, "subagents", **draft).raise_for_status()
    send(
        api, owner, first, "subagents", ref="qa", status="blocked", progress="Waiting for build"
    ).raise_for_status()
    send(
        api,
        owner,
        first,
        "subagents",
        ref="lint",
        agent="Lint",
        task="Verify style",
        status="completed",
    ).raise_for_status()
    jobs = get(api, peer, "/state")["jobs"]
    assert [j["id"] for j in jobs] == [first, second]
    reviewer, lint = jobs[0]["subagents"]
    assert reviewer["task"] == draft["task"] and reviewer["progress"] == "Waiting for build"
    assert reviewer["status"] == "blocked" and lint["status"] == "completed"
    assert [c["status"] for c in jobs[1]["subagents"]] == ["running"]
    assert not get(api, outside, "/state")["jobs"]
    assert not get(api, outside, "/activity", job=first)["updates"]
    send(api, owner, first, "finish").raise_for_status()
    assert send(api, owner, first, "subagents", **draft).status_code == 404
    assert [j["id"] for j in get(api, peer, "/state")["jobs"]] == [second]
    finished = get(api, peer, "/activity", job=first)["updates"][0]
    assert [c["status"] for c in finished["subagents"]] == ["stopped", "completed"]


def test_paired_mcp_delegates_without_creating_additional_jobs(api, team, tmp_path):
    owner, peer, _ = team
    other = start(api, owner)
    pair = redeem(api, link(api, owner)).json()
    client = Client(Binding(tmp_path, "http://127.0.0.1", pair["token"]), api)
    bridge = make_bridge(client, paired_job=pair["id"])
    data = {"ref": "worker", "agent": "Docs", "task": "Review the guide"}
    assert send(api, pair, other, "subagents", **data).status_code == 403
    asyncio.run(bridge.call_tool("report_subagent", data))
    asyncio.run(bridge.call_tool("report_subagent", {"ref": "worker", "status": "completed"}))
    jobs = get(api, peer, "/state")["jobs"]
    assert len(jobs) == 2
    assert not jobs[0]["subagents"]
    assert jobs[1]["subagents"][0]["status"] == "completed"
    assert jobs[1]["subagents"][0]["task"] == data["task"]
    for field in ("ref", "agent", "task", "progress"):
        secret = issue("agent")
        res = send(api, pair, pair["id"], "subagents", **{**data, field: secret})
        assert res.status_code == 422 and secret not in res.text
    for invalid in ({"status": "bad"}, {"task": "\n"}, {"ref": "new", "agent": None}):
        assert send(api, pair, pair["id"], "subagents", **{**data, **invalid}).status_code == 422


@pytest.mark.parametrize("kind", ["codex", "claude"])
def test_lifecycle_hooks_use_only_public_labels_and_the_bound_parent(
    api, team, tmp_path, monkeypatch, kind
):
    user = team[0]
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "home"))
    client = Client(Binding(tmp_path, "http://127.0.0.1", user["token"]), api)
    event = {"session_id": "private-session", "turn_id": "private-turn", "prompt": "private-input"}
    if kind == "codex":
        handle(client, kind, {**event, "hook_event_name": "UserPromptSubmit"})
        job = client.get("/state")["jobs"][0]["id"]
    else:
        job = start(api, user, agent="Claude")
        monkeypatch.setenv("ANGYSYNC_JOB", job)
    event.update(
        agent_id="private-child", agent_type="Explore", last_assistant_message="private-answer"
    )
    stop = {**event, "hook_event_name": "SubagentStop"}
    assert handle(client, kind, stop) == {}
    response = handle(client, kind, {**event, "hook_event_name": "SubagentStart"})
    (child,) = client.get("/state")["jobs"][0]["subagents"]
    assert child["agent"] == "Explore" and child["status"] == "running"
    assert child["ref"] in response["hookSpecificOutput"]["additionalContext"]
    send(api, user, job, "subagents", ref=child["ref"], task="Review the editor").raise_for_status()
    assert handle(client, kind, stop) == {}
    (child,) = client.get("/state")["jobs"][0]["subagents"]
    assert "private-" not in str(child)
    assert child["task"] == "Review the editor" and child["status"] == "stopped"
