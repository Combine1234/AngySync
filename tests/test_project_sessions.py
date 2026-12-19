"""Edit guards and project MCP must act as the same verified job."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from conftest import workspace
from test_continuity_client import setup
from test_continuity_drafts import build
from test_pairing import link
from test_pairing_recovery import Host, bind, jobs, pair

from angysync import cli, paired
from angysync.bridge import Keeper, make_bridge
from angysync.client import Binding, Client, Problem
from angysync.device_client import finish_task, resolve_device
from angysync.hooks import handle


@pytest.fixture
def project(api, tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "local"))
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    monkeypatch.setattr(cli, "Client", lambda binding: Client(binding, api))
    return root


@pytest.mark.parametrize("login", ["none", "same", "child"])
def test_guard_and_pair_work_in_one_task(api, team, project, login, monkeypatch):
    a = team[0]
    sub = project / "src"
    pair(monkeypatch, Host(api), project, link(api, a), "codex")
    if login != "none":
        bind(project if login == "same" else sub, a)
    client, job = cli.hook_client(SimpleNamespace(local=False), sub)
    mcp, target = paired.paired_client(sub)
    assert job == target
    event = {"cwd": str(sub), "session_id": "main", "turn_id": "edit"}
    handle(client, "codex", dict(event, hook_event_name="UserPromptSubmit"), paired_job=job)
    decision = handle(
        client,
        "codex",
        dict(
            event,
            hook_event_name="PreToolUse",
            tool_name="apply_patch",
            tool_input={"command": "*** Begin Patch\n*** Add File: demo.py\n+x\n*** End Patch"},
        ),
        paired_job=job,
    )
    assert "deny" not in str(decision)
    assert [j["id"] for j in jobs(api, a)] == [job]
    assert mcp.get("/state")["leases"][0]["job"] == job
    assert mcp.post(f"/jobs/{target}/claim", paths=["src/demo.py"])["ok"]
    handle(client, "codex", dict(event, hook_event_name="Stop"), paired_job=job)
    assert jobs(api, a)


@pytest.mark.parametrize("nested", [True, False])
def test_guard_never_falls_back_when_member_and_pair_differ(
    api, team, project, nested, monkeypatch
):
    pair(monkeypatch, Host(api), project, link(api, team[0]))
    sub = project / "src"
    bind(sub if nested else project, workspace(api, "Another"))
    with pytest.raises(Problem, match="mismatch"):
        cli.hook_client(SimpleNamespace(local=False), sub)
    assert len(jobs(api, team[0])) == 1


def test_guard_prefers_nearest_project_and_keeps_explicit_local_mode(
    api, team, project, monkeypatch
):
    bind(project, team[0])
    user, job = cli.hook_client(SimpleNamespace(local=False), project)
    assert job is None and user.binding.token == team[0]["token"]
    pair(monkeypatch, Host(api), project, link(api, team[0]))
    sub = project / "src"
    pair(monkeypatch, Host(api), sub, link(api, team[0]))
    _, first = paired.paired_client(project)
    _, second = paired.paired_client(sub)
    assert first != second
    assert cli.hook_client(SimpleNamespace(local=False), sub)[1] == second
    local = Binding(project, "http://localhost", "local-owner")
    monkeypatch.setattr("angysync.host.local_binding", lambda root: local)
    client, job = cli.hook_client(SimpleNamespace(local=True), sub)
    assert job is None and client.binding == local


def test_mcp_finish_cleans_only_the_completed_grant(api, team, project, monkeypatch):
    pair(monkeypatch, Host(api), project, link(api, team[0]))
    client, job = paired.paired_client(project)
    keeper = Keeper(client)
    keeper.touch(job, [])
    bridge = make_bridge(client, keeper, job)
    result = asyncio.run(bridge.call_tool("finish_job", {"job": job}))[1]
    assert result == {"finished": job} and not keeper.ids
    assert not paired.doctor(project)["task_present"]
    assert api.get("/v1/state", headers=client.headers).status_code == 401


def test_finish_failure_preserves_device_and_task(api, team, project):
    editor = setup(api, project / "client", team[0])
    path = paired._file(editor["root"])
    before = path.read_bytes()
    build(api, editor).raise_for_status()
    with pytest.raises(Problem, match="409"):
        finish_task(editor["client"], editor["job"])
    assert before == path.read_bytes()


def test_successful_finish_keeps_device_and_stops_old_watcher(api, team, project):
    editor = setup(api, project / "client", team[0])
    root, client, job = editor["root"], editor["client"], editor["job"]
    path = paired._file(root)
    original = json.loads(path.read_bytes())["device_grant"]
    scope = client.device_scope
    asyncio.run(make_bridge(client, paired_job=job).call_tool("finish_job", {"job": job}))
    record = json.loads(path.read_bytes())
    assert not record.get("token") and "dpapi" not in record
    assert record["device_grant"] == original
    with pytest.raises(Problem, match="finished"):
        resolve_device(root, http=api, expected=scope)
    assert resolve_device(root, http=api)[1] != job


def test_newer_pairing_survives_a_late_finish_response(api, team, project, monkeypatch):
    pair(monkeypatch, Host(api), project, link(api, team[0]))
    client, job = paired.paired_client(project)
    original = client.post

    def new_pair(*args, **kwargs):
        result = original(*args, **kwargs)
        pair(monkeypatch, Host(api), project, link(api, team[0]))
        return result

    monkeypatch.setattr(client, "post", new_pair)
    assert finish_task(client, job)["finished"] == job
    assert paired.paired_client(project)[1] != job


def test_doctor_checks_enclosing_login_even_with_a_matching_child(api, team, project, monkeypatch):
    pair(monkeypatch, Host(api), project, link(api, team[0]))
    bind(project / "src", team[0])
    assert paired.doctor(project / "src")["local_check"] == "matching_metadata"
    bind(project, workspace(api, "Other room"))
    assert paired.doctor(project / "src")["local_check"] == "workspace_mismatch"
    with pytest.raises(Problem, match="mismatch"):
        paired.paired_client(project / "src")


def test_concurrent_pair_cannot_replace_a_newer_grant(api, team, project, monkeypatch):
    class DelayedHost(Host):
        def request(self, method, url, **kwargs):
            response = super().request(method, url, **kwargs)
            if url.endswith("/agent-pair"):
                pair(monkeypatch, Host(api), project, link(api, team[1]))
            return response

    with pytest.raises(Problem, match="pairing changed"):
        pair(monkeypatch, DelayedHost(api), project, link(api, team[0]))
    client, active = paired.paired_client(project)
    assert client.get("/state")["me"] == team[1]["id"]
    assert [job["id"] for job in jobs(api, team[0])] == [active]
