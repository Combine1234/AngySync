"""Coordinate the exact reservation both people reviewed."""

from concurrent.futures import ThreadPoolExecutor

from conftest import auth, claim, inbox, start
from test_pairing import link, redeem


def send(api, who, path, **fields):
    return api.post("/v1/" + path, headers=auth(who["token"]), json=fields)


def test_request_requires_same_live_lease_and_same_pair(api, team):
    a, b, c = team
    holder, requester, third = (
        start(api, a, agent="Codex"),
        start(api, b, agent="Claude Code"),
        start(api, c),
    )
    extra = start(api, b)
    path = "src/Upload.py"
    lease = claim(api, a, holder, [path])["acquired"][0]["id"]
    blocked = claim(api, b, requester, [path.lower()])["blocked"][0]
    assert blocked["lease"] == lease and blocked["job"] == holder
    assert blocked["agent"] == "Codex" and blocked["seq"] == 1

    def box(who):
        return inbox(api, who)["file_requests"]

    (item,) = box(b)
    assert box(a) == [item] and box(c) == []
    assert (item["lease"], item["requester"], item["holder"], item["path"]) == (
        lease,
        requester,
        holder,
        path,
    )
    assert not api.get("/v1/inbox?job=" + extra, headers=auth(b["token"])).json()["file_requests"]

    def ask(job=requester, to=holder):
        return send(
            api,
            b,
            "jobs/" + job + "/ask",
            to=to,
            lease=lease,
            text="Ready to hand over?",
            via="web",
        )

    assert ask(extra).status_code == ask(to=third).status_code == 409
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda _: ask(), range(2)))
    assert sorted(r.status_code for r in replies) == [201, 409]
    qid = next(r.json()["id"] for r in replies if r.status_code == 201)
    assert box(a)[0]["question"] == qid and not box(b)[0]["answered"]
    send(
        api,
        a,
        "jobs/" + holder + "/answer",
        question=qid,
        text="I am preparing a draft.",
        via="web",
    ).raise_for_status()
    assert box(b)[0]["answered"]
    send(api, a, "jobs/" + holder + "/release", leases=[lease]).raise_for_status()
    claim(api, c, third, [path])
    assert ask().status_code == 409 and ask(to=third).status_code == 409
    assert not box(a) and not box(b)
    assert inbox(api, b)["available"][0]["current_job"] == third
    assert not send(api, a, "handoffs", to=b["id"], lease=lease, waiting_job=requester).is_success
    claim(api, b, requester, [path])
    assert box(b)[0]["holder"] == third and not box(b)[0]["question"]


def test_directed_offer_transfers_only_reservation_to_the_reviewed_job(api, team):
    a, b, c = team
    holder, requester, other = start(api, a), start(api, b), start(api, b)
    path = "main.py"
    lease = claim(api, a, holder, [path])["acquired"][0]["id"]
    claim(api, b, requester, [path])

    def offer(to, job):
        return send(api, a, "handoffs", to=to["id"], lease=lease, waiting_job=job)

    assert offer(c, requester).status_code == offer(b, other).status_code == 409
    uid = offer(b, requester).raise_for_status().json()["id"]
    assert offer(b, requester).json()["id"] == uid
    assert inbox(api, b)["offers"][0]["waiting_job"] == requester
    url = "handoffs/" + uid + "/accept"
    assert not send(api, c, url, checked=True).is_success
    assert not send(api, b, url, checked=False).is_success
    assert send(api, b, url, checked=True).raise_for_status().json()["job"] == requester
    assert not send(api, b, url, checked=True).is_success
    state = api.get("/v1/state", headers=auth(b["token"])).json()
    assert len(state["jobs"]) == 3 and len(state["leases"]) == 1
    assert state["leases"][0]["job"] == requester and state["leases"][0]["id"] != lease
    assert not inbox(api, b)["available"] and not inbox(api, a)["file_requests"]
    assert not api.get("/v1/brief", headers=auth(b["token"])).json()["drafts"]


def test_finished_recipient_cannot_be_replaced_silently(api, team):
    a, b, _ = team
    holder = start(api, a)
    grant = redeem(api, link(api, b)).raise_for_status().json()
    job = grant["id"]
    lease = claim(api, a, holder, ["x.txt"])["acquired"][0]["id"]
    claim(api, grant, job, ["x.txt"])
    off = send(api, a, "handoffs", to=b["id"], lease=lease, waiting_job=job).json()["id"]
    send(api, grant, "jobs/" + job + "/finish").raise_for_status()
    assert not inbox(api, b)["offers"]
    assert not send(api, b, "handoffs/" + off + "/accept", checked=True).is_success
    assert claim(api, a, holder, ["x.txt"])["acquired"][0]["id"] == lease


def test_lease_offer_cannot_split_an_active_draft(api, team):
    from test_continuity_drafts import build, device

    a, b, _ = team
    writer = device(api, a)
    job = writer["job"]
    waiting = start(api, b)
    path = "src/api.py"
    lease = claim(api, a, job, [path])["acquired"][0]["id"]
    claim(api, b, waiting, [path])

    def offer():
        return send(api, a, "handoffs", to=b["id"], lease=lease, waiting_job=waiting)

    uid = offer().raise_for_status().json()["id"]
    build(api, writer).raise_for_status()
    assert offer().status_code == 409
    assert send(api, b, "handoffs/" + uid + "/accept", checked=True).status_code == 409
    assert claim(api, b, waiting, [path])["blocked"][0]["lease"] == lease


def test_draft_review_binds_the_waiting_job_and_lease(api, team):
    from test_continuity_drafts import build, device, put

    a, b, _ = team
    writer = device(api, a)
    job = writer["job"]
    waiting = start(api, b)
    path = "src/api.py"
    lease = claim(api, a, job, [path])["acquired"][0]["id"]
    context = {"lease": lease, "requester": waiting}
    assert build(api, writer, [path], file_request=context).status_code == 409
    claim(api, b, waiting, [path])
    assert build(api, writer, ["src/unrelated.py"], file_request=context).status_code == 409
    current = build(api, writer, [path], file_request=context).raise_for_status().json()
    saved = put(api, writer, current, {path: b"test = 1\n"}).raise_for_status().json()
    send(api, b, "jobs/" + waiting + "/finish").raise_for_status()
    url = "drafts/" + current["id"] + "/pause"
    assert (
        send(api, a, url, job=job, revision=saved["revision"], file_request=context).status_code
        == 409
    )
    assert send(api, a, url, job=job, revision=saved["revision"]).is_success


def test_secondary_folder_blocker_can_answer_and_transfer_to_waiting_job(api, team):
    a, b, c = team
    first, second, waiting = (start(api, user) for user in team)
    claim(api, a, first, ["src/a.py"])
    lease = claim(api, b, second, ["src/b.py"])["acquired"][0]["id"]
    result = claim(api, c, waiting, ["src"])
    assert {r["job"] for r in result["blocked"]} == {first, second}
    route = f"jobs/{waiting}"
    requests = send(api, c, route + "/receive").json()["file_requests"]
    assert [(r["holder"], r["requested"], r["path"]) for r in requests] == [
        (first, "src", "src/a.py"),
        (second, "src", "src/b.py"),
    ]
    assert requests[1]["lease"] == lease
    q = (
        send(api, c, route + "/ask", to=second, lease=lease, text="Ready?")
        .raise_for_status()
        .json()
    )
    assert inbox(api, b)["file_requests"][0]["question"] == q["id"]
    send(api, b, f"jobs/{second}/answer", question=q["id"], text="Yes").raise_for_status()
    offer = (
        send(api, b, "handoffs", to=c["id"], lease=lease, waiting_job=waiting)
        .raise_for_status()
        .json()
    )
    assert inbox(api, c)["offers"][0]["waiting_job"] == waiting
    path = f"handoffs/{offer['id']}/accept"
    extra = claim(api, b, second, ["src/b.py/nested"])["acquired"][0]["id"]
    assert send(api, c, path, checked=True).status_code == 409
    send(api, b, f"jobs/{second}/release", leases=[extra]).raise_for_status()
    assert send(api, c, path, checked=True).raise_for_status().json()["job"] == waiting
    assert [r["holder"] for r in inbox(api, c)["file_requests"]] == [first]
    assert not claim(api, c, waiting, ["src"])["ok"]
    send(api, a, f"jobs/{first}/finish").raise_for_status()
    assert claim(api, c, waiting, ["src"])["ok"]
