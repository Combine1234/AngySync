import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import auth, claim, inbox, invite, join, start, workspace

from angysync.bridge import make_bridge
from angysync.chat import notices
from angysync.client import Binding, Client


def test_single_use_and_workspace_isolation(api):
    assert api.post("/v1/workspaces", json={"name": "X", "display": "Z"}).status_code == 401
    a = workspace(api)
    code = invite(api, a)
    b = join(api, code, "Alex")
    assert api.post("/v1/join", json={"invite": code, "display": "Impostor"}).status_code == 403
    assert api.post("/v1/invites", headers=auth(b["token"])).status_code == 403
    c = workspace(api, "Different")
    j = start(api, a)
    claim(api, a, j, ["src/main.py"])
    assert claim(api, c, start(api, c), ["src/main.py"])["acquired"]
    for u in [b, c]:
        assert api.post(f"/v1/jobs/{j}/finish", headers=auth(u["token"])).status_code == 404
    assert api.get("/v1/state").status_code == 401
    assert api.get("/v1/state", headers=auth(code)).status_code == 401
    # No raw credentials are persisted.
    for file in api.app.state.store.root.glob("*.sqlite*"):
        for secret in (code, a["token"], b["token"]):
            assert secret.encode() not in file.read_bytes()


def test_reversed_order_only_notifies_later_prompt(api, team):
    a, b, c = team
    first = start(api, a, ref="turn-1")
    assert start(api, a, ref="turn-1") == first
    later = start(api, b)
    start(api, c)
    claim(api, b, later, ["src/Total.py", "assets/é.obj"])
    for _ in range(2):
        result = claim(
            api, a, first, ["src/total.py", "assets/e\u0301.obj", "docs/a"], atomic=False
        )
        assert len(result["blocked"]) == 2
        assert [item["path"] for item in result["acquired"]] == ["docs/a"]
    assert not inbox(api, a)["conflicts"]
    assert not inbox(api, c)["conflicts"]
    alerts = inbox(api, b)["conflicts"]
    assert len(alerts) == 1 and len(alerts[0]["paths"]) == 2
    assert alerts[0]["job"] == later and alerts[0]["holding"]
    api.post(f"/v1/jobs/{later}/finish", headers=auth(b["token"])).raise_for_status()
    assert not inbox(api, b)["conflicts"]
    assert inbox(api, a)["available"]
    assert claim(api, a, first, ["src/Total.py"])["acquired"]


@pytest.mark.parametrize("reverse", [False, True], ids=["A-then-B", "B-then-A"])
def test_mutual_wait_reports_each_holder_to_later_job(api, team, monkeypatch, reverse):
    a, b, c = team
    first, later = start(api, a), start(api, b)
    lease_a = claim(api, a, first, ["A.py"])["acquired"][0]["id"]
    lease_b = claim(api, b, later, ["B.py"])["acquired"][0]["id"]
    requests = [(a, first, "B.py"), (b, later, "A.py")]
    if reverse:
        requests.reverse()
    # Separate timestamps so the path tie-breaker cannot mask request order.
    store = api.app.state.store
    now = store.clock()
    monkeypatch.setattr(store, "clock", lambda: now)
    for user, job, path in requests:
        assert claim(api, user, job, [path])["blocked"]
        now += 1

    assert not inbox(api, a)["conflicts"]
    assert not inbox(api, c)["conflicts"]
    data = inbox(api, b)
    scoped = api.get("/v1/inbox", params={"job": later}, headers=auth(b["token"]))
    assert scoped.json() == data
    conflicts = data["conflicts"]
    assert [(entry["holding"], entry["paths"]) for entry in conflicts] == [
        (False, ["A.py"]),
        (True, ["B.py"]),
    ]
    assert len(conflicts) == len({entry["id"] for entry in conflicts}) == 2
    assert all(e["job"] == later and e["other_job"] == first for e in conflicts)
    assert list(notices(data)) == [
        "! Waiting for Mai to release A.py",
        "! You hold B.py · Mai is waiting",
        "! Mutual wait · Agree with Mai which file to release first.",
    ]
    state = api.get("/v1/state", headers=auth(b["token"])).json()
    assert {item["id"]: item["job"] for item in state["leases"]} == {
        lease_a: first,
        lease_b: later,
    }

    api.post(
        f"/v1/jobs/{first}/release", headers=auth(a["token"]), json={"leases": [lease_a]}
    ).raise_for_status()
    after = inbox(api, b)
    assert after["conflicts"] == [entry for entry in conflicts if entry["holding"]]
    assert [item["path"] for item in after["available"]] == ["A.py"]
    assert set(notices(after)) == {
        "→ Prior lease ended · A.py · Verify your copy and claim again.",
        "! You hold B.py · Mai is waiting",
    }


def test_opposite_waits_with_different_jobs_are_not_a_mutual_wait(api, team):
    a, b, _ = team
    first, second, later = start(api, a), start(api, a), start(api, b)
    claim(api, a, first, ["A.py"])
    claim(api, b, later, ["B.py"])
    claim(api, b, later, ["A.py"])
    claim(api, a, second, ["B.py"])
    assert set(notices(inbox(api, b))) == {
        "! Waiting for Mai to release A.py",
        "! You hold B.py · Mai is waiting",
    }


def test_available_requires_another_claim_even_if_a_third_job_took_the_path(api, team, tmp_path):
    a, b, c = team
    first, waiting, third = start(api, a), start(api, b), start(api, c)
    lease = claim(api, a, first, ["A.py"])["acquired"][0]["id"]
    assert claim(api, b, waiting, ["A.py"])["blocked"]
    api.post(
        f"/v1/jobs/{first}/release", headers=auth(a["token"]), json={"leases": [lease]}
    ).raise_for_status()
    assert claim(api, c, third, ["A.py"])["ok"]
    data = inbox(api, b)
    assert not data["conflicts"]
    assert [(item["job"], item["path"]) for item in data["available"]] == [(waiting, "A.py")]

    async def scenario():
        bridge = make_bridge(Client(Binding(tmp_path, "http://localhost", b["token"]), http=api))
        tools = {tool.name: tool for tool in await bridge.list_tools()}
        assert "available" in tools["inbox"].description
        assert "claim_files" in tools["inbox"].description
        assert (await bridge.call_tool("inbox", {"job": waiting}))[1] == data
        result = await bridge.call_tool("claim_files", {"job": waiting, "paths": ["A.py"]})
        assert not result[1]["acquired"] and result[1]["blocked"][0]["job"] == third

    asyncio.run(scenario())
    assert not inbox(api, b)["available"]
    assert inbox(api, c)["conflicts"][0]["holding"]


def test_agent_can_describe_hook_job_without_changing_prompt_order(api, team):
    a, b, _ = team
    first = start(api, a, "Codex guarded edit", ref="hook-1", agent="Codex")
    second = start(api, b)
    path = f"/v1/jobs/{first}/plan"
    body = {"title": "Cart API", "role": "Backend"}
    assert api.post(path, headers=auth(b["token"]), json=body).status_code == 404
    api.post(path, headers=auth(a["token"]), json=body).raise_for_status()
    state = api.get("/v1/state", headers=auth(b["token"])).json()
    assert state["jobs"][0]["title"] == "Backend · Cart API"
    assert start(api, a, "Codex guarded edit", ref="hook-1", agent="Codex") == first
    claim(api, b, second, ["cart.py"])
    claim(api, a, first, ["cart.py"])
    assert inbox(api, b)["conflicts"][0]["holding"]


def test_accept_clears_prior_wait_for_same_recipient(api, team):
    a, b, _ = team
    first = start(api, a)
    second = start(api, b)
    lease = claim(api, a, first, ["one"])["acquired"][0]["id"]
    claim(api, b, second, ["one"])
    offer = api.post(
        "/v1/handoffs", headers=auth(a["token"]), json={"to": b["id"], "lease": lease}
    ).json()
    api.post(
        "/v1/handoffs/" + offer["id"] + "/accept", headers=auth(b["token"]), json={"checked": True}
    ).raise_for_status()
    assert not inbox(api, b)["available"]


def test_atomic_no_partial_and_release(api, team):
    a, b, c = team
    ja, jb, jc = start(api, a), start(api, b), start(api, c)
    la = claim(api, a, ja, ["one"])["acquired"][0]
    assert not claim(api, b, jb, ["one", "two"])["acquired"]
    assert claim(api, c, jc, ["two"])["acquired"]
    assert not inbox(api, b)["conflicts"][0]["holding"]
    assert (
        api.post(
            f"/v1/jobs/{jb}/release", headers=auth(b["token"]), json={"leases": [la["id"]]}
        ).status_code
        == 200
    )
    assert claim(api, b, jb, ["one"])["blocked"]
    api.post(
        f"/v1/jobs/{ja}/release", headers=auth(a["token"]), json={"leases": [la["id"]]}
    ).raise_for_status()
    assert claim(api, b, jb, ["one"])["acquired"]


def test_concurrent_claims_and_expired_heartbeat(api, team):
    a, b, _ = team
    jobs = [(a, start(api, a)), (b, start(api, b))]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda p: claim(api, *p, ["one"]), jobs))
    assert sum(len(r["acquired"]) for r in results) == 1
    assert not inbox(api, a)["conflicts"] and len(inbox(api, b)["conflicts"]) == 1
    winner = int(bool(results[1]["acquired"]))
    u, job = jobs[winner]
    old = results[winner]["acquired"][0]["id"]
    now = api.app.state.store.clock()
    api.app.state.store.clock = lambda: now + 121
    assert claim(api, *jobs[1 - winner], ["one"])["acquired"]
    r = api.post(f"/v1/jobs/{job}/heartbeat", headers=auth(u["token"]), json={"leases": [old]})
    assert r.json()["renewed"] == []
    assert claim(api, u, job, ["one"])["blocked"]


def test_room_and_private_messages_revoke(api, team):
    a, b, c = team
    d = workspace(api, "Separate")
    for message in [{"text": "ห้องทีม"}, {"text": "private", "to": b["id"]}]:
        api.post("/v1/messages", headers=auth(a["token"]), json=message).raise_for_status()

    def messages(user, after=0):
        return api.get(f"/v1/messages?after={after}", headers=auth(user["token"])).json()[
            "messages"
        ]

    items = messages(b)
    assert [m["text"] for m in items] == ["ห้องทีม", "private"]
    assert len(messages(c)) == 1 and not messages(d)
    assert len(messages(b, items[0]["id"])) == 1
    assert (
        api.post(
            "/v1/messages", headers=auth(a["token"]), json={"text": "x", "to": d["id"]}
        ).status_code
        == 404
    )
    claim(api, b, start(api, b), ["x"])
    api.delete("/v1/members/" + b["id"], headers=auth(a["token"])).raise_for_status()
    assert api.get("/v1/messages", headers=auth(b["token"])).status_code == 401
    assert claim(api, c, start(api, c), ["x"])["acquired"]


def test_handoff_needs_acceptance_and_new_lease(api, team):
    a, b, c = team
    ja, jc = start(api, a), start(api, c)
    lease = claim(api, a, ja, ["x"])["acquired"][0]
    r = api.post(
        "/v1/handoffs", headers=auth(a["token"]), json={"to": b["id"], "lease": lease["id"]}
    )
    r.raise_for_status()
    url = "/v1/handoffs/" + r.json()["id"] + "/accept"
    assert inbox(api, b)["offers"] and not inbox(api, c)["offers"]
    assert api.post(url, headers=auth(c["token"]), json={"checked": True}).status_code == 404
    assert api.post(url, headers=auth(b["token"]), json={"checked": False}).status_code == 422
    result = api.post(url, headers=auth(b["token"]), json={"checked": True}).json()
    assert result["lease"]["id"] != lease["id"]
    assert claim(api, c, jc, ["x"])["blocked"]
    assert inbox(api, b)["conflicts"][0]["job"] == result["job"]
    assert not inbox(api, a)["conflicts"]


@pytest.mark.parametrize(
    "path",
    [
        "../x",
        "/root",
        r"C:\src\x",
        "x//y",
        "bad\npath",
        "a/./b",
        ".git/config",
        "nul.txt",
        "test:ads",
    ],
)
def test_invalid_paths(api, path):
    u = workspace(api)
    j = start(api, u)
    r = api.post(f"/v1/jobs/{j}/claim", headers=auth(u["token"]), json={"paths": [path]})
    assert r.status_code == 422


@pytest.mark.parametrize("offered,other", [("Src", "src/a.py"), ("src/A.py", "SRC")])
def test_handoff_rechecks_all_overlaps_at_acceptance(api, team, offered, other):
    sender, recipient, _ = team
    job = start(api, sender)
    original = claim(api, sender, job, [offered])["acquired"][0]
    offer = (
        api.post(
            "/v1/handoffs",
            headers=auth(sender["token"]),
            json={"to": recipient["id"], "lease": original["id"]},
        )
        .raise_for_status()
        .json()
    )
    # The sender is entitled to add a nested reservation after making the offer.
    overlap, neighbour = claim(api, sender, job, [other, "src2/a.py"])["acquired"]

    def accept():
        return api.post(
            f"/v1/handoffs/{offer['id']}/accept",
            headers=auth(recipient["token"]),
            json={"checked": True},
        )

    assert accept().status_code == 409
    state = api.get("/v1/state", headers=auth(sender["token"])).raise_for_status().json()
    assert [entry["id"] for entry in state["jobs"]] == [job]
    assert {item["id"] for item in state["leases"]} == {
        original["id"],
        overlap["id"],
        neighbour["id"],
    }
    assert [item["id"] for item in inbox(api, recipient)["offers"]] == [offer["id"]]
    api.post(
        f"/v1/jobs/{job}/release", headers=auth(sender["token"]), json={"leases": [overlap["id"]]}
    ).raise_for_status()
    accepted = accept().raise_for_status().json()
    assert accepted["lease"]["path"] == offered
    assert accepted["lease"]["id"] != original["id"]
    assert accept().status_code == 404


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1), (0, 2, 1)])
def test_folder_wait_preserves_each_job_and_only_notifies_the_later_prompt(api, team, order):
    a, b, c = team
    jobs = {index: start(api, team[index]) for index in order}
    ja, jb, jc = (jobs[i] for i in range(3))
    first, second = claim(api, a, ja, ["src/a.py", "src/c.py"])["acquired"]
    third = claim(api, b, jb, ["src/b.py"])["acquired"][0]
    for _ in range(2):
        result = claim(api, c, jc, ["src"])
        assert not result["ok"] and len(result["blocked"]) == 3

    def check(remaining):
        recipient = inbox(api, c)
        assert len(recipient["available"]) == (0 if remaining else 1)
        expected = {holder for holder in remaining if order.index(holder) < order.index(2)}
        assert {e["other_job"] for e in recipient["conflicts"]} == {jobs[h] for h in expected}
        assert all(e["paths"] == ["src"] and not e["holding"] for e in recipient["conflicts"])
        for holder in (0, 1):
            events = inbox(api, team[holder])["conflicts"]
            if holder in remaining and order.index(holder) > order.index(2):
                assert len(events) == 1 and events[0]["holding"] and events[0]["other_job"] == jc
                assert events[0]["paths"] == remaining[holder]
            else:
                assert not events
        for user, job in zip(team, (ja, jb, jc), strict=True):
            scoped = api.get("/v1/inbox", params={"job": job}, headers=auth(user["token"]))
            assert scoped.raise_for_status().json() == inbox(api, user)

    check({0: ["src/a.py", "src/c.py"], 1: ["src/b.py"]})
    for user, job, item, remaining in [
        (a, ja, first, {0: ["src/c.py"], 1: ["src/b.py"]}),
        (a, ja, second, {1: ["src/b.py"]}),
        (b, jb, third, {}),
    ]:
        api.post(
            f"/v1/jobs/{job}/release", headers=auth(user["token"]), json={"leases": [item["id"]]}
        ).raise_for_status()
        check(remaining)
    assert [info["path"] for info in inbox(api, c)["available"]] == ["src"]
    assert claim(api, c, jc, ["src"])["ok"]
    assert not inbox(api, c)["available"]


def test_folder_wait_expires_per_lease_and_refreshes_after_retry(api, team, monkeypatch):
    a, b, c = team
    first, second, requester = (start(api, person) for person in team)
    store = api.app.state.store
    now = store.clock()
    monkeypatch.setattr(store, "clock", lambda: now)
    claim(api, a, first, ["src/a"])
    now += 60
    claim(api, b, second, ["src/b"])
    claim(api, c, requester, ["src"])
    now += 61
    data = inbox(api, c)
    assert not data["available"]
    assert [item["other_job"] for item in data["conflicts"]] == [second]
    claim(api, a, first, ["src/new"])
    # The new lease is included only after an explicit retry.
    assert [item["other_job"] for item in inbox(api, c)["conflicts"]] == [second]
    assert not claim(api, c, requester, ["src"])["ok"]
    assert {item["other_job"] for item in inbox(api, c)["conflicts"]} == {first, second}
    now += 60
    assert [item["other_job"] for item in inbox(api, c)["conflicts"]] == [first]
    now += 61
    assert [entry["path"] for entry in inbox(api, c)["available"]] == ["src"]


def test_accepting_one_file_does_not_cancel_a_wait_for_its_folder(api, team):
    a, b, c = team
    first, second, waiter = (start(api, user) for user in team)
    offered = claim(api, a, first, ["src/a"])["acquired"][0]
    claim(api, b, second, ["src/b"])
    assert not claim(api, c, waiter, ["src"])["ok"]
    offer = (
        api.post(
            "/v1/handoffs", headers=auth(a["token"]), json={"to": c["id"], "lease": offered["id"]}
        )
        .raise_for_status()
        .json()
    )
    api.post(
        f"/v1/handoffs/{offer['id']}/accept", headers=auth(c["token"]), json={"checked": True}
    ).raise_for_status()
    state = inbox(api, c)
    assert not state["available"]
    assert [(entry["other_job"], entry["paths"]) for entry in state["conflicts"]] == [
        (second, ["src"])
    ]


def test_handoff_racing_a_nested_claim_has_only_one_winner(api, team):
    sender, recipient, _ = team
    job = start(api, sender)
    lease = claim(api, sender, job, ["src"])["acquired"][0]
    offer = (
        api.post(
            "/v1/handoffs",
            headers=auth(sender["token"]),
            json={"lease": lease["id"], "to": recipient["id"]},
        )
        .raise_for_status()
        .json()
    )

    with ThreadPoolExecutor(2) as pool:
        accept = pool.submit(
            api.post,
            f"/v1/handoffs/{offer['id']}/accept",
            headers=auth(recipient["token"]),
            json={"checked": True},
        )
        nested = pool.submit(claim, api, sender, job, ["src/lib/a.py"])
        assert (accept.result().status_code, nested.result()["ok"]) in {(409, True), (200, False)}
    leases = api.get("/v1/state", headers=auth(sender["token"])).raise_for_status().json()["leases"]
    assert len({item["job"] for item in leases}) == 1


def test_folder_wait_survives_a_secondary_release_and_cleans_up_on_finish(api, team):
    a, b, c = team
    first, second, waiting = (start(api, user) for user in team)
    claim(api, a, first, ["src/a"])
    extra = claim(api, b, second, ["src/b", "src/c"])["acquired"]
    assert not claim(api, c, waiting, ["src"])["ok"]
    api.post(
        f"/v1/jobs/{second}/release", headers=auth(b["token"]), json={"leases": [extra[0]["id"]]}
    ).raise_for_status()
    data = inbox(api, c)
    assert {e["other_job"] for e in data["conflicts"]} == {first, second}
    assert not data["available"]
    api.post(f"/v1/jobs/{waiting}/finish", headers=auth(c["token"])).raise_for_status()
    with api.app.state.store.db() as db:
        assert db.execute("SELECT count(*) FROM wait_blockers").fetchone()[0] == 0
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert not inbox(api, c)["conflicts"]
