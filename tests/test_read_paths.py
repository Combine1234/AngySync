"""Bounded workspace reads preserve scope, independent offsets and actionable state."""

import asyncio
import json

import pytest
from conftest import auth, claim, start
from test_continuity import brief, decide, propose
from test_exchanges import get, send
from test_pairing import link, redeem

from angysync.bridge import make_bridge, overview_state
from angysync.cli import read_inbox
from angysync.client import Binding, Client, Problem
from angysync.device_client import compact_overview, read_brief, workspace_overview


def connect(api, user, root):
    return Client(Binding(root, "http://127.0.0.1", user["token"]), api)


def test_ordinary_inbox_pages_and_only_acknowledges_returned_questions(api, team, tmp_path):
    a, b, _ = team
    sender = start(api, a)
    paired = redeem(api, link(api, b)).raise_for_status().json()
    job = paired["id"]
    ids = [
        send(api, a, sender, "ask", to=job, text=f"Question {i}").raise_for_status().json()["id"]
        for i in range(55)
    ]
    client = connect(api, paired, tmp_path)
    bridge = make_bridge(client, paired_job=job)
    peek = asyncio.run(bridge.call_tool("agent_inbox", {"job": job, "after": 0}))[1]
    assert peek["questions_after"] == ids[49] and "exchanges" not in peek
    assert get(api, a, question=ids[0])["exchanges"][0]["received"] is None
    first = read_inbox(client, job)
    assert [q["id"] for q in first["questions"]] == ids[:50]
    assert first["more_questions"] and first["questions_after"] == ids[49]
    assert first["next"] == f"angysync agent receive --after {ids[49]}"
    member_page = read_inbox(connect(api, b, tmp_path), job, member=True)
    assert member_page["next"] == f"angysync receive {job} --after {ids[49]}"
    args = {"job": job, "after": first["questions_after"]}
    tail = asyncio.run(bridge.call_tool("agent_inbox", args))[1]
    assert [q["id"] for q in tail["questions"]] == ids[50:]
    assert get(api, a, question=ids[49])["exchanges"][0]["received"] is not None
    assert get(api, a, question=ids[50])["exchanges"][0]["received"] is None
    ack = (
        api.post(
            f"/v1/jobs/{job}/receive", headers=auth(paired["token"]), params={"after": ids[49]}
        )
        .raise_for_status()
        .json()
    )
    assert ack["questions"] == tail["questions"]
    assert not ack["more_questions"] and ack["questions_after"] is None
    assert get(api, a, question=ids[50])["exchanges"][0]["received"] is not None


def test_idle_questions_return_only_when_both_jobs_are_active(api, team):
    a, b, _ = team
    clock = api.app.state.store
    now = clock.clock()
    clock.clock = lambda: now
    sender = start(api, a)
    receiver = start(api, b)
    q = send(api, a, sender, "ask", to=receiver, text="Ready?").raise_for_status().json()["id"]
    now += 3599
    send(api, b, receiver, "heartbeat", leases=[]).raise_for_status()
    now += 1

    def check(active):
        view = brief(api, b)
        assert bool(view["questions"]) == active
        assert (sender in {j["id"] for j in view["active"]}) == active
        assert bool(get(api, b, "/state")["questions"]) == active
        assert bool(get(api, b, "/overview")["questions"]) == active
        assert bool(send(api, b, receiver, "receive").json()["questions"]) == active
        return get(api, b, question=q)["exchanges"][0]["status"]

    assert check(False) == "idle"
    send(api, a, sender, "heartbeat", leases=[]).raise_for_status()
    assert check(True) == "received"
    send(api, a, sender, "finish").raise_for_status()
    assert check(False) == "closed"


def test_independent_brief_pages_do_not_move_shared_read_offset(api, team, tmp_path):
    a, b, _ = team
    grants = [redeem(api, link(api, a)).raise_for_status().json() for _ in range(2)]
    for i in range(23):
        start(api, b, title=f"Task {i}")
    initial = brief(api, a)
    assert initial["more_changes"]
    readers = [connect(api, agent, tmp_path) for agent in grants]

    def pages(client):
        result = []
        after = 0
        while True:
            data = read_brief(client, after)
            assert data["seen"] == initial["seen"]
            result.extend(row["id"] for row in reversed(data["changes"]))
            if not data["more_changes"]:
                return result
            assert data["cursor"] > after
            after = data["cursor"]

    one, two = map(pages, readers)
    assert one == two == sorted(set(one)) and len(one) >= 23
    assert brief(api, a)["cursor"] == initial["cursor"]
    api.post(
        "/v1/brief/seen", headers=auth(a["token"]), json={"through": one[-1]}
    ).raise_for_status()
    assert brief(api, a)["seen"] == initial["cursor"]
    bridge = make_bridge(readers[0], paired_job=grants[0]["id"])
    page = asyncio.run(bridge.call_tool("workspace_status", {"after": 0}))[1]["brief"]
    assert page["changes"] == initial["changes"] and page["seen"] == initial["cursor"]


def test_brief_only_returns_the_full_goal_and_one_page_in_one_read(
    api, team, tmp_path, monkeypatch
):
    from mcp.server.fastmcp.exceptions import ToolError

    a, b, _ = team
    p = propose(api, a).json()["id"]
    decide(api, a, p, "approve").raise_for_status()
    paired = redeem(api, link(api, a)).json()
    for i in range(14):
        start(api, b, title=f"Task {i}")
    client = connect(api, paired, tmp_path)
    bridge = make_bridge(client, paired_job=paired["id"])
    seen = []
    original = client.get

    def observe(path, **params):
        seen.append(path)
        return original(path, **params)

    monkeypatch.setattr(client, "get", observe)

    def read(**args):
        return asyncio.run(bridge.call_tool("workspace_status", {"brief_only": True, **args}))[1]

    first = read()
    assert set(first) == {"brief", "paired_job"} and first["paired_job"] == paired["id"]
    assert first["brief"]["goal"] == brief(api, a)["goal"] and first["brief"]["goal"]
    assert first["brief"]["more_changes"]
    cursor = first["brief"]["cursor"]
    tail = read(after=cursor)["brief"]
    assert tail["page_after"] == cursor and tail["changes"] and not tail["more_changes"]
    assert tail["seen"] == first["brief"]["seen"]
    with pytest.raises(ToolError, match="overview"):
        read(overview=True)
    assert seen == ["/brief", "/brief"]


def test_cursor_sees_only_visible_offers_and_partial_votes(api, team):
    a, b, c = team
    sender, recipient, other = (start(api, m) for m in team)
    item = claim(api, a, sender, ["src"])["acquired"][0]

    def poll(user, job, cursor=""):
        return get(api, user, f"/jobs/{job}/updates", cursor=cursor)

    before = poll(b, recipient)["cursor"]
    outside = poll(c, other)["cursor"]
    offer = (
        api.post(
            "/v1/handoffs", headers=auth(a["token"]), json={"to": b["id"], "lease": item["id"]}
        )
        .raise_for_status()
        .json()
    )
    after = poll(b, recipient, before)
    assert after["changed"] and not poll(c, other, outside)["changed"]
    send(api, a, sender, "heartbeat", leases=[item["id"]]).raise_for_status()
    assert not poll(b, recipient, after["cursor"])["changed"]
    api.post(
        f"/v1/handoffs/{offer['id']}/accept", headers=auth(b["token"]), json={"checked": True}
    ).raise_for_status()
    assert poll(b, recipient, after["cursor"])["changed"]
    p = propose(api, a).json()["id"]
    decide(api, a, p, "vote").raise_for_status()
    before = poll(b, recipient)["cursor"]
    decide(api, a, p, "yes").raise_for_status()
    assert poll(b, recipient, before)["changed"]
    assert brief(api, b)["proposals"][0]["votes"]["cast_count"] == 1


def test_cursor_retains_signal_transitions_without_periodic_noise(api, team):
    a = redeem(api, link(api, team[0])).json()
    job = a["id"]
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now

    def sync():
        for channel in ("mcp", "watch"):
            send(api, a, job, "sync", channel=channel).raise_for_status()

    sync()
    url = f"/jobs/{job}/updates"
    cursor = get(api, a, url)["cursor"]
    for _ in range(4):
        now += 10
        sync()
        assert not get(api, a, url, cursor=cursor)["changed"]
    now += 46
    assert get(api, a, url, cursor=cursor)["changed"]


def test_cursor_detects_wait_and_ack_without_a_new_lease(api, team):
    a, b, _ = team
    j, k = start(api, a), start(api, b)
    claim(api, a, j, ["folder"])
    url = f"/jobs/{j}/updates"
    before = get(api, a, url)["cursor"]
    assert not claim(api, b, k, ["folder/file"])["ok"]
    assert get(api, a, url, cursor=before)["changed"]
    send(api, a, j, "ask", to=k, text="Ready?").raise_for_status()
    before = get(api, a, url)["cursor"]
    send(api, b, k, "receive").raise_for_status()
    assert get(api, a, url, cursor=before)["changed"]


def test_small_overview_uses_one_read_and_falls_back_on_older_hosts(
    api, team, tmp_path, monkeypatch
):
    a, b, _ = team
    p = propose(api, a).json()["id"]
    decide(api, a, p, "approve").raise_for_status()
    grant = redeem(api, link(api, a)).json()
    job = start(api, b)
    for i in range(4):
        claim(api, b, job, [f"src/file{i}_{j}.py" for j in range(125)])
    client = connect(api, grant, tmp_path)
    expected = overview_state(workspace_overview(client))
    assert expected["leases"] == 500
    seen = []
    original = client.get

    def observe(path, **params):
        seen.append(path)
        return original(path, **params)

    monkeypatch.setattr(client, "get", observe)
    assert compact_overview(client) == expected and seen == ["/overview"]
    assert len(json.dumps(expected)) < 1000

    def legacy(path, **params):
        if path == "/overview":
            raise Problem("HTTP 404: Unavailable")
        return original(path)

    monkeypatch.setattr(client, "get", legacy)
    assert compact_overview(client) == expected
    with pytest.raises(Problem, match="cannot page"):
        read_brief(client, 12)
