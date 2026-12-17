"""Keep one MCP process alive beyond a task's lifetime, without reusing work."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from test_continuity_client import setup
from test_continuity_drafts import build, show

from angysync.bridge import Keeper, make_bridge
from angysync.client import Client, Problem
from angysync.device_client import resolve_device
from angysync.draft_client import DraftWatcher
from angysync.paired import _file


class Ticks:
    def __init__(self, limit=4):
        self.calls = 0
        self.limit = limit

    def wait(self, _step):
        self.calls += 1
        return self.is_set()

    def is_set(self):
        return self.calls > self.limit


def test_watcher_does_not_exit_midway_through_rotation():
    client = SimpleNamespace(paired_job="first")
    keeper = Keeper(client)
    keeper.touch("first", [])
    client.paired_job = "second"
    # The watcher can run between updating the paired credentials and
    # swapping the keeper's tracked IDs.
    assert keeper.running_job("first") is not None
    keeper.forget("first")
    assert keeper.running_job("first") is None


@pytest.mark.parametrize("prior", ["expired", "another_process", "outage"])
def test_running_mcp_recovers_approved_device_without_inheriting_work(
    api, team, tmp_path, monkeypatch, prior
):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "credentials"))
    a = setup(api, tmp_path / "a", team[0])
    client = a["client"]
    keeper = Keeper(client)
    keeper.stop = ticks = Ticks()
    keeper.touch(a["job"], ["old-lease"])
    bridge = make_bridge(client, keeper, a["job"])
    watcher = DraftWatcher(client, a["job"], keeper)
    build(api, a, paths=["src/api.py"]).raise_for_status()
    (a["root"] / "src/api.py").write_bytes(b"draft before expiry")
    watcher.tick(force=True)
    old = show(api, a)["batch"]
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now + 86401
    if prior == "another_process":
        resolve_device(a["root"], http=api)
    if prior == "outage":
        send = Client.post
        offline = True

        def retry(c, path, **kwargs):
            nonlocal offline
            if path == "/devices/resume" and offline:
                offline = False
                raise Problem("Could not reach the provider")
            return send(c, path, **kwargs)

        monkeypatch.setattr(Client, "post", retry)
    monkeypatch.setattr("angysync.bridge.time", SimpleNamespace(monotonic=lambda: ticks.calls * 45))
    keeper.run()
    fresh = json.loads(_file(a["root"]).read_text(encoding="utf8"))["job"]
    assert fresh != a["job"] and keeper.ids == {fresh: set()}
    state = asyncio.run(bridge.call_tool("workspace_status", {}))[1]
    assert state["paired_job"] == fresh and not state["leases"]
    assert any(
        row["id"] == fresh and row["connection"] == "online" for row in state["brief"]["active"]
    )
    assert show(api, a)["state"] == "paused" and show(api, a)["batch"] == old
    asyncio.run(bridge.call_tool("report_progress", {"title": "Ready for selection"}))
    asyncio.run(
        bridge.call_tool(
            "report_action", {"job": fresh, "kind": "test", "label": "Connection verified"}
        )
    )
    received = []
    monkeypatch.setattr(DraftWatcher, "tick", lambda self: received.append(self.job))
    watcher.run(Ticks(2))
    assert received and set(received) == {fresh}


def test_revoke_stops_the_running_draft_watcher(api, team, tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "credentials"))
    a = setup(api, tmp_path / "a", team[0])
    keeper = Keeper(a["client"])
    keeper.touch(a["job"], [])
    keeper.stop = Ticks()
    watcher = DraftWatcher(a["client"], a["job"], keeper)
    device = json.loads(_file(a["root"]).read_text(encoding="utf8"))["device_grant"]["id"]
    api.delete("/v1/devices/" + device, headers=a["member"]).raise_for_status()
    keeper.run()
    assert not keeper.ids
    received = []
    monkeypatch.setattr(DraftWatcher, "tick", lambda self: received.append(self.job))
    watcher.run(Ticks(2))
    assert not received
