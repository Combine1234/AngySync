"""Pairing, transports and meaningful agent activity are different signals."""

from conftest import auth, claim, start
from test_pairing import link, redeem

from angysync.bridge import Keeper
from angysync.client import Binding, Client


def get(api, user, route):
    return api.get("/v1/" + route, headers=auth(user["token"])).raise_for_status().json()


def post(api, user, action, **fields):
    return api.post(
        "/v1/jobs/" + user["id"] + "/" + action, headers=auth(user["token"]), json=fields
    )


def test_pair_receipt_and_independent_transports(api, team, tmp_path):
    a, b, _ = team
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now
    ticket = api.post("/v1/agent-links", headers=auth(a["token"])).json()
    u = redeem(api, ticket["code"]).raise_for_status().json()

    def state():
        job = get(api, a, "state")["jobs"][0]
        assert job["signal"] == get(api, b, "brief")["active"][0]["signal"]
        return job

    assert state()["pair_ref"] == ticket["pair_ref"]
    assert ticket["code"] not in str(state())
    for other in [u, b]:
        assert ticket["pair_ref"] not in str(get(api, other, "state"))
    assert state()["signal"]["mcp"] == "unknown"
    assert not state()["signal"]["work_at"]
    assert not state()["signal"]["ready"]
    post(api, u, "heartbeat", leases=[]).raise_for_status()
    assert not state()["signal"]["ready"]
    client = Client(Binding(tmp_path, "http://localhost", u["token"]), http=api)
    watch = Keeper(client, channel="watch")
    mcp = Keeper(client)
    watch.sync_plan(u["id"])
    assert state()["signal"]["watch"] == "online"
    assert state()["signal"]["mcp"] == "unknown"
    assert not state()["bridge"] and not state()["signal"]["ready"]
    mcp.sync_plan(u["id"])
    assert state()["signal"]["ready"] and state()["signal"]["mcp"] == "online"
    assert not state()["signal"]["work_at"]
    post(api, u, "plan", role="Build", title="Prepare the retry test").raise_for_status()
    assert state()["signal"]["working"]
    for delta, status in [(45, "late"), (45, "offline")]:
        now += delta
        watch.sync_plan(u["id"])
        assert state()["signal"]["watch"] == "online"
        assert state()["signal"]["mcp"] == status
    assert not state()["signal"]["working"] and not state()["signal"]["ready"]
    assert post(api, u, "sync", channel="other").status_code == 422
    mcp.sync_plan(u["id"])
    assert state()["signal"]["mcp"] == "online"
    assert not state()["signal"]["working"]


def test_quiet_agent_never_becomes_a_selectable_or_duplicate_job(api, team):
    a, b, c = team
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now
    u = redeem(api, link(api, a)).raise_for_status().json()
    assert post(api, u, "sync").is_success
    job = get(api, a, "state")["jobs"][0]
    assert job["connection"] == "online"
    assert job["signal"]["legacy"] == "online" and job["signal"]["mcp"] == "unknown"
    claim(api, u, u["id"], ["src/app.py"])
    start(api, b, title="Manual task", source="web")
    now += 3601
    data = get(api, b, "state")
    assert not data["jobs"] and [j["id"] for j in data["quiet_jobs"]] == [u["id"]]
    assert not data["quiet_jobs"][0]["signal"]["ready"]
    assert not data["leases"]
    other = start(api, c)
    assert claim(api, c, other, ["src/app.py"])["ok"]
    post(api, u, "heartbeat", leases=[]).raise_for_status()
    post(api, u, "sync", channel="mcp").raise_for_status()
    data = get(api, b, "state")
    assert not data["quiet_jobs"]
    assert [j["id"] for j in data["jobs"]].count(u["id"]) == 1
    assert data["leases"][0]["job"] == other
    now += 3601
    assert len(get(api, b, "state")["quiet_jobs"]) == 1
    post(api, u, "finish").raise_for_status()
    assert not get(api, b, "state")["quiet_jobs"]


def test_new_pair_does_not_revive_expired_agent(api, team):
    from angysync.pairing import SESSION_TTL

    a, b, _ = team
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now
    old = redeem(api, link(api, a)).raise_for_status().json()
    now += SESSION_TTL + 1
    current = redeem(api, link(api, a)).raise_for_status().json()
    data = get(api, b, "state")
    assert [j["id"] for j in data["jobs"]] == [current["id"]]
    expired = data["quiet_jobs"][0]
    assert expired["id"] == old["id"] and expired["paired_until"] <= now
    assert not expired["signal"]["ready"]
    assert post(api, old, "sync", channel="mcp").status_code == 401


def test_revoked_or_retired_task_cannot_reappear_as_online(api, team):
    a, b, _ = team
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now
    linked = redeem(api, link(api, b)).raise_for_status().json()
    route = "/v1/jobs/" + linked["id"]
    # Even the owning account cannot issue a typed signal for its paired job.
    assert (
        api.post(route + "/sync", headers=auth(b["token"]), json={"channel": "mcp"}).status_code
        == 403
    )
    assert not get(api, a, "state")["jobs"][0]["signal"]["ready"]
    post(api, linked, "sync", channel="mcp").raise_for_status()
    now += 4000
    assert get(api, a, "state")["quiet_jobs"]
    api.delete("/v1/members/" + b["id"], headers=auth(a["token"])).raise_for_status()
    assert not get(api, a, "state")["quiet_jobs"]
    assert post(api, linked, "heartbeat", leases=[]).status_code == 401
    assert post(api, linked, "sync", channel="watch").status_code == 401
    assert not get(api, a, "state")["jobs"]


def test_cli_map_does_not_equate_legacy_or_watcher_with_mcp(api, team):
    from angysync.board import render

    a, b, _ = team
    u = redeem(api, link(api, a)).raise_for_status().json()

    def report():
        return str(render(get(api, b, "state"), [], [], width=160))

    assert "paired, waiting" in report()
    post(api, u, "sync").raise_for_status()
    assert "device online" in report() and "MCP online" not in report()
    post(api, u, "sync", channel="watch").raise_for_status()
    assert "watcher online" in report() and "MCP online" not in report()
    post(api, u, "sync", channel="mcp").raise_for_status()
    assert "MCP online" in report()
