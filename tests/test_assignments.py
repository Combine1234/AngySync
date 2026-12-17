"""An actual planner and two independently authenticated workers. Never execute message text."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import auth, start, workspace
from test_pairing import link, redeem

from angysync import assignment_client
from angysync.bridge import make_bridge
from angysync.client import Binding, Client, Problem


def send(api, principal, job, *tasks):
    return api.post(
        f"/v1/jobs/{job}/assignments", headers=auth(principal["token"]), json={"tasks": tasks}
    )


def update(api, principal, job, work, status, **kwargs):
    return api.post(
        f"/v1/jobs/{job}/assignments/{work}",
        headers=auth(principal["token"]),
        json={"status": status, **kwargs},
    )


def task(to, ref="login", text="Build the sign-in screen"):
    return {"to": to, "ref": ref, "task": text}


def test_split_check_result_and_history(api, team):
    planner, ui, auth_worker = team
    a = start(api, planner, agent="Astra")
    n = start(api, ui, agent="Neon")
    h = start(api, auth_worker, agent="Hydrogen")
    items = [task(n), task(h, "auth", "Implement password verification")]
    r = send(api, planner, a, *items)
    assert r.status_code == 201, r.text
    rows = r.json()["assignments"]
    assert [v["recipient_agent"] for v in rows] == ["Neon", "Hydrogen"]
    assert [v["status"] for v in rows] == ["pending", "pending"]
    assert send(api, planner, a, *items).json()["assignments"] == rows
    assert send(api, planner, a, task(h)).status_code == 409
    state = api.get("/v1/state", headers=auth(planner["token"])).json()
    assert len(state["assignments"]) == 2 and not state["leases"]
    incoming = api.post(f"/v1/jobs/{n}/receive", headers=auth(ui["token"])).json()
    assert incoming["assignments"] == [rows[0]] and not incoming["questions"]
    one, two = (v["id"] for v in rows)
    assert update(api, planner, a, one, "running").status_code == 403
    assert update(api, auth_worker, h, one, "running").status_code == 403
    assert update(api, ui, n, one, "cancelled").status_code == 403
    assert update(api, ui, n, one, "completed", note="Skipped acceptance").status_code == 409
    assert update(api, ui, n, one, "running", revision=1).json()["revision"] == 2
    assert update(api, ui, n, one, "blocked", note="Missing design", revision=1).status_code == 409
    assert update(api, ui, n, one, "blocked").status_code == 422
    assert update(api, ui, n, one, "blocked", note="Waiting for a file").is_success
    assert update(api, ui, n, one, "running").is_success
    assert update(api, ui, n, one, "completed").status_code == 422
    assert update(api, ui, n, one, "completed", note="Built and tested").is_success
    assert update(api, planner, a, one, "cancelled").status_code == 409
    assert update(api, auth_worker, h, two, "declined", note="Not my scope").is_success
    assert api.post(f"/v1/jobs/{n}/finish", headers=auth(ui["token"])).is_success
    history = api.get("/v1/assignments", headers=auth(planner["token"]), params={"limit": 1}).json()
    assert history["assignments"][0]["status"] == "declined"
    before = history["before"]
    assert before == two
    older = api.get(f"/v1/assignments?before={before}", headers=auth(planner["token"])).json()
    assert older["assignments"][0]["note"] == "Built and tested"
    assert not api.get("/v1/assignments?active=true", headers=auth(planner["token"])).json()[
        "assignments"
    ]


def test_atomic_membership_and_task_grant_isolation(api, team):
    planner = redeem(api, link(api, team[0])).json()
    worker = redeem(api, link(api, team[0])).json()
    a, w = planner["id"], worker["id"]
    other = workspace(api)
    stranger = start(api, other)
    assert send(api, planner, w, task(a)).status_code == 403
    assert send(api, planner, a, task(a)).status_code == 422
    assert send(api, planner, a, task(w), task(stranger, "bad")).status_code == 404
    assert send(api, planner, a, task(w), task(w)).status_code == 422
    assert send(api, planner, a, task(w, text="angy_" + "x" * 43)).status_code == 422
    assert not api.get("/v1/assignments", headers=auth(planner["token"])).json()["assignments"]
    item = send(api, planner, a, task(w)).json()["assignments"][0]
    assert not api.get("/v1/assignments", headers=auth(other["token"])).json()["assignments"]
    assert update(api, other, stranger, item["id"], "running").status_code == 404
    assert update(api, planner, w, item["id"], "running").status_code == 403
    assert update(api, worker, w, item["id"], "running").is_success
    assert update(api, planner, a, item["id"], "cancelled").is_success
    assert update(api, worker, w, item["id"], "completed", note="Too late").status_code == 409


def test_lifecycle_and_concurrent_updates(api, team):
    planner, worker, other = team
    a = start(api, planner)
    b = start(api, worker)
    c = start(api, other)
    items = send(api, planner, a, task(b), task(c, "tests"), task(b, "qa")).json()["assignments"]

    def race(status):
        return update(api, worker, b, items[0]["id"], status, revision=1).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(race, ["running", "declined"])) == [200, 409]
    api.post(f"/v1/jobs/{c}/finish", headers=auth(other["token"]))
    api.post(f"/v1/jobs/{a}/finish", headers=auth(planner["token"]))
    results = {
        v["id"]: v
        for v in api.get("/v1/assignments", headers=auth(worker["token"])).json()["assignments"]
    }
    assert results[items[1]["id"]]["status"] == "stopped"
    assert results[items[2]["id"]]["status"] == "cancelled"
    assert send(api, worker, b, task(c)).status_code == 404


def test_three_connected_bridges(api, team, tmp_path):
    def connect(model):
        token = link(api, team[0])
        result = api.post(
            "/v1/agent-pair", json={"code": token, "agent": "Codex", "model": model}
        ).json()
        client = Client(Binding(tmp_path, "http://127.0.0.1", result["token"]), api)
        return result["id"], make_bridge(client, paired_job=result["id"])

    async def run():
        a, planner = connect("Astra")
        n, worker = connect("Neon")
        h, tester = connect("Hydrogen")

        async def call(server, name, **data):
            return (await server.call_tool(name, data))[1]

        await call(planner, "report_progress", title="Plan login", mode="Plan")
        roles = await call(planner, "workspace_status")
        assert roles["paired_job"] == a
        assert {v["model"] for v in roles["jobs"]} == {"Astra", "Neon", "Hydrogen"}
        result = await call(
            planner, "assign_tasks", tasks=[task(n), task(h, "verify", "Test sign-in")]
        )
        first, second = result["assignments"]
        assert (await call(worker, "agent_inbox", job=n))["assignments"] == [first]
        assert (await call(tester, "list_assignments", active=True))["assignments"] == [second]
        await call(
            worker, "update_assignment", assignment=first["id"], status="running", revision=1
        )
        await call(tester, "update_assignment", assignment=second["id"], status="running")
        assert (await call(worker, "claim_files", job=n, paths=["ui.html"]))["ok"]
        assert not (await call(tester, "claim_files", job=h, paths=["ui.html"]))["ok"]
        assert (await call(tester, "claim_files", job=h, paths=["test_ui.py"]))["ok"]
        await call(
            worker,
            "update_assignment",
            assignment=first["id"],
            status="completed",
            note="Sign-in ready",
        )
        await call(
            tester,
            "update_assignment",
            assignment=second["id"],
            status="completed",
            note="Smoke tests passed",
        )
        rows = (await call(planner, "agent_inbox", job=a))["assignments"]
        assert {v["note"] for v in rows} == {"Sign-in ready", "Smoke tests passed"}
        assert {v["status"] for v in rows} == {"completed"}
        for server, job in ((worker, n), (tester, h), (planner, a)):
            await call(server, "finish_job", job=job)

    asyncio.run(run())


class OlderClient(Client):
    def get(self, endpoint, **params):
        assert endpoint != "/assignments"
        value = super().get(endpoint, **params)
        value.pop("assignments", None)
        return value

    def post(self, endpoint, **body):
        assert "/assignments" not in endpoint
        value = super().post(endpoint, **body)
        value.pop("assignments", None)
        return value


def test_exchange_only_host(api, team, tmp_path):
    a, n, h = (start(api, m) for m in team)
    planner, worker, third = (
        OlderClient(Binding(tmp_path, "http://127.0.0.1", m["token"]), api) for m in team
    )
    data = assignment_client.send_tasks(planner, a, [task(n), task(h, "tests")], "cli")
    assert data["transport"] == "exchange"
    key = data["assignments"][0]["id"]
    assert key.startswith("exchange-")
    assert assignment_client.send_tasks(planner, a, [task(n)], "cli")["assignments"][0]["id"] == key
    with pytest.raises(Problem):
        assignment_client.send_tasks(planner, a, [task(h)], "cli")
    assert len(planner.get("/exchanges")["exchanges"]) == 2

    def act(status, note=None, client=worker, job=n, ref=key):
        return assignment_client.update_assignment(client, job, ref, status, note, None, "mcp")

    with pytest.raises(Problem):
        act("completed", "Skipped acceptance")
    with pytest.raises(Problem):
        act("running", client=third, job=h)
    third.post(f"/jobs/{h}/plan", role=f"Assignment #{key.split('-')[1]} running", title="Spoof")
    assert assignment_client.receive(worker, n)["assignments"][0]["status"] == "pending"
    act("running")
    act("blocked", "Need test data")
    assert (
        assignment_client.read_assignments(planner, a)["assignments"][-1]["note"]
        == "Need test data"
    )
    act("running", "Back to work")
    act("completed", "Rendered on mobile")
    act("declined", "Unavailable", third, h, data["assignments"][1]["id"])
    rows = assignment_client.receive(planner, a)["assignments"]
    assert {v["status"] for v in rows} == {"completed", "declined"}
    assert not assignment_client.read_assignments(planner, a, active=True)["assignments"]
    with pytest.raises(Problem):
        act("running")


@pytest.fixture
def legacy_team(api, team, tmp_path):
    return [
        (start(api, m), OlderClient(Binding(tmp_path, "http://127.0.0.1", m["token"]), api))
        for m in team
    ]


def test_legacy_progress_is_recipient_scoped_and_paginated(api, team, legacy_team):
    (a, planner), (n, worker), (h, _) = legacy_team
    items = assignment_client.send_tasks(
        planner, a, [task(n, "one"), task(n, "two"), task(h, "three")], "mcp"
    )["assignments"]
    first, second, third = (int(v["id"].split("-")[1]) for v in items)
    worker.post(f"/jobs/{n}/plan", role=f"Assignment #{first} running", title="Accepted")
    # Insert genuine updates for the second item alongside unrelated, similarly named events.
    with api.app.state.store.db(write=True) as db:
        now = api.app.state.store.clock()
        db.executemany(
            """INSERT INTO job_updates(room,job,kind,title,created) VALUES(?,?,'progress',?,?)""",
            [
                (team[0]["room"], j, f"Assignment #{number} {state} · Check {i}", now)
                for i in range(103)
                for j, number, state in (
                    (n, second, "running"),
                    (h, first, "blocked"),
                    (h, third, "running"),
                )
            ],
        )
    rows = assignment_client.receive(worker, n)["assignments"]
    assert {r["ref"]: r["note"] for r in rows} == {"one": "Accepted", "two": "Check 102"}
    result = assignment_client.read_assignments(planner, a, active=True)
    assert [r["status"] for r in result["assignments"]] == ["running"] * 3
    completed = assignment_client.update_assignment(
        worker, n, items[0]["id"], "completed", "Ready", None, "mcp"
    )
    assert completed["status"] == "completed"


def test_legacy_inbox_retains_old_open_work_and_excludes_continuations(api, team, legacy_team):
    (a, planner), (n, worker), _ = legacy_team
    root = assignment_client.send_tasks(planner, a, [task(n, "root")], "cli")["assignments"][0]
    with api.app.state.store.db(write=True) as db:
        room = team[0]["room"]
        now = api.app.state.store.clock()
        db.executemany(
            """INSERT INTO exchanges(room,sender,recipient,kind,via,question,created,answer,answered)
                VALUES(?,?,?,'question','cli',?,?,'[Completed] done',?)""",
            [(room, a, n, f"[Assignment:q{i}] Work {i}", now, now) for i in range(105)],
        )
        forwarded = db.execute(
            """INSERT INTO exchanges(room,sender,recipient,kind,via,question,created)
                 VALUES(?,?,?,'question','cli','[Assignment:root] Follow up',?)""",
            (room, a, n, now),
        ).lastrowid
        db.execute(
            "INSERT INTO exchange_followups(previous,next,actor) VALUES(?,?,?)",
            (forwarded - 1, forwarded, a),
        )
    planner.post(f"/jobs/{a}/ask", to=n, text="Discuss [Assignment:root] with me", via="cli")
    active = assignment_client.read_assignments(planner, a, active=True, limit=5)
    assert active["assignments"] == [root] and active["before"] is None
    first = assignment_client.read_assignments(planner, a, limit=5)
    assert len(first["assignments"]) == 5
    second = assignment_client.read_assignments(planner, a, before=first["before"], limit=5)
    assert [r["ref"] for r in first["assignments"] + second["assignments"]] == [
        f"q{i}" for i in range(104, 94, -1)
    ]
    inbox = assignment_client.receive(worker, n)
    assert inbox["assignments"][0] == root and len(inbox["assignments"]) == 101
    with pytest.raises(Problem, match="not found"):
        assignment_client.update_assignment(
            worker, n, f"exchange-{forwarded}", "running", None, None, "cli"
        )
    accepted = assignment_client.update_assignment(
        worker, n, root["id"], "running", None, None, "cli"
    )
    assert accepted["status"] == "running"


def test_legacy_partial_retry_reuses_finished_recipient(legacy_team):
    (a, planner), (n, worker), (h, _) = legacy_team
    first = assignment_client.send_tasks(planner, a, [task(n, "ui")], "cli")["assignments"][0]
    assignment_client.update_assignment(worker, n, first["id"], "running", None, None, "cli")
    assignment_client.update_assignment(worker, n, first["id"], "completed", "Built", None, "cli")
    worker.post(f"/jobs/{n}/finish")
    retry = assignment_client.send_tasks(planner, a, [task(n, "ui"), task(h, "test")], "cli")[
        "assignments"
    ]
    assert retry[0]["id"] == first["id"] and retry[0]["status"] == "completed"
    assert retry[1]["recipient"] == h
    assert len(planner.get("/exchanges")["exchanges"]) == 2
    with pytest.raises(Problem, match="another active"):
        assignment_client.send_tasks(planner, a, [task(n, "new")], "cli")


def test_state_preserves_other_jobs_and_recent_results_at_capacity(api, team):
    owner, peer, other = team
    a, b, c, d = (start(api, m) for m in (owner, peer, other, other))
    prior = send(api, owner, a, task(b, "done")).json()["assignments"][0]
    assert update(api, peer, b, prior["id"], "declined").is_success
    for who, sender, recipient, total in ((owner, a, b, 100), (other, c, d, 60)):
        for offset in range(0, total, 16):
            batch = [task(recipient, f"item-{i}") for i in range(offset, min(total, offset + 16))]
            assert send(api, who, sender, *batch).status_code == 201
    assert send(api, owner, a, task(c, "too-many")).status_code == 409
    rows = api.get("/v1/state", headers=auth(peer["token"])).json()["assignments"]
    assert len(rows) == 161 and rows[-1]["id"] == prior["id"]
    inbox = api.post(f"/v1/jobs/{b}/receive", headers=auth(peer["token"])).json()["assignments"]
    assert len(inbox) == 101 and inbox[-1]["status"] == "declined"
    assert len({v["id"] for v in rows}) == 161


def test_idle_peer_is_not_selectable(api, team):
    owner, peer, _ = team
    now = api.app.state.store.clock()
    api.app.state.store.clock = lambda: now
    old = start(api, peer)
    now += 3600
    planner = start(api, owner)
    assert send(api, owner, planner, task(old)).status_code == 404
    assert old not in {
        j["id"] for j in api.get("/v1/state", headers=auth(owner["token"])).json()["jobs"]
    }
