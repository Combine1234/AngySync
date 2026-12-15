"""Public work logs, question continuity and scoped access across real tasks."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

from conftest import auth, start, workspace
from fastapi.testclient import TestClient
from test_exchanges import get, send

from angysync.bridge import make_bridge
from angysync.client import Binding, Client
from angysync.server import create_app
from angysync.store import issue


def test_public_fields_refuse_workspace_keys_without_echoing_them(api, team):
    a, b, _ = team
    sender, recipient = start(api, a), start(api, b)
    for prefix in ("angy", "join", "pair", "agent"):
        private = issue(prefix)
        text = "Keep this private " + private
        for response in (
            send(api, a, sender, "ask", to=recipient, text=text),
            send(api, a, sender, "plan", role="Dev", title=text),
            send(api, a, sender, "claim", paths=["assets/" + private]),
            api.post("/v1/messages", headers=auth(a["token"]), json={"text": text}),
            api.post(
                "/v1/jobs", headers=auth(b["token"]), json={"title": "Task", "model": private}
            ),
        ):
            assert response.status_code == 422
            assert private not in response.text
    assert not get(api, b)["exchanges"]
    assert len(get(api, a, "/activity")["updates"]) == 2
    assert not get(api, a, "/state")["leases"]
    assert not get(api, b, "/messages")["messages"]


def test_work_log_snapshots_are_scoped_searchable_and_stable(api, team):
    a, b, _ = team
    outside = workspace(api, "Outside")
    job = start(api, a, "วางแผน", agent="Codex", device="Studio", model="One", mode="Plan")
    assert api.get("/v1/activity").status_code == 401
    for model in ["Two", "Two", "Three"]:
        send(
            api, a, job, "plan", title="Build 5%", role="Dev", mode="Build", model=model
        ).raise_for_status()
    send(api, a, job, "heartbeat", leases=[]).raise_for_status()
    send(api, a, job, "finish").raise_for_status()
    send(api, a, job, "finish").raise_for_status()
    page = get(api, b, "/activity", limit=2)
    assert [row["kind"] for row in page["updates"]] == ["finished", "progress"]
    assert page["updates"][0]["ended"] is not None
    start(api, b, "New plan")
    older = get(api, b, "/activity", before=page["before"], limit=2)
    assert older["before"] is None
    assert [row["model"] for row in older["updates"]] == ["Two", "One"]
    assert [row["kind"] for row in older["updates"]] == ["progress", "started"]
    assert len(get(api, a, "/activity", job="1")["updates"]) == 4
    assert len(get(api, a, "/activity", q="#1")["updates"]) == 4
    assert [r["job"] for r in get(api, b, "/activity", view="finished")["updates"]] == [job]
    assert [r["job"] for r in get(api, a, "/activity", view="mine")["updates"]] == [job]
    assert get(api, b, "/activity", view="mine")["updates"][0]["job"] != job
    assert len(get(api, a, "/activity", job=job, q="5%")["updates"]) == 3
    assert len(get(api, a, "/activity", q="วาง")["updates"]) == 1
    assert len(get(api, b, "/activity", q="stuDio")["updates"]) == 4
    assert not get(api, outside, "/activity", job=job)["updates"]
    assert not get(api, b, "/activity", q="_")["updates"]


def test_upgrade_records_only_known_state_and_member_exit(api, team):
    a, b, _ = team
    task = start(api, b, "Original")
    send(api, b, task, "plan", role="Dev", title="Latest").raise_for_status()
    store = api.app.state.store
    with store.db(write=True) as db:
        db.execute("DROP TABLE job_updates")
    for _ in range(2):
        with TestClient(create_app(store.root, "test-only")) as client:
            rows = get(client, a, "/activity")["updates"]
            assert len(rows) == 1 and rows[0]["kind"] == "snapshot"
            assert rows[0]["title"] == "Dev · Latest"
    api.delete("/v1/members/" + b["id"], headers=auth(a["token"])).raise_for_status()
    assert [r["kind"] for r in get(api, a, "/activity")["updates"]] == ["finished", "snapshot"]


def test_closed_questions_can_only_continue_once_for_the_same_people(api, team):
    a, b, c = team
    outside = workspace(api, "Other")
    sender, target, other = start(api, a), start(api, b), start(api, c)
    old = send(api, a, sender, "ask", to=target, text="Which schema?").json()["id"]
    successor = start(api, b, "Next task")
    assert send(api, b, successor, "continue", question=old).status_code == 409
    send(api, b, target, "finish").raise_for_status()
    assert not send(api, c, other, "receive").json()["available"]
    assert send(api, b, successor, "receive").json()["available"][0]["id"] == old
    assert send(api, c, other, "continue", question=old).status_code == 403
    assert send(api, a, sender, "continue", question=old, to=other).status_code == 404
    foreign = start(api, outside)
    assert send(api, outside, foreign, "continue", question=old).status_code == 404
    assert len(get(api, a, unresolved=True, q="schema")["exchanges"]) == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda _: send(api, b, successor, "continue", question=old), range(2))
        )
    assert sorted(r.status_code for r in responses) == [201, 409]
    new = next(r.json()["id"] for r in responses if r.is_success)
    assert not get(api, b, unresolved=True)["exchanges"]
    assert not send(api, b, successor, "receive").json()["available"]
    received = send(api, b, successor, "receive").json()["questions"]
    assert [r["id"] for r in received] == [new]
    send(api, b, successor, "answer", question=new, text="Version two").raise_for_status()
    answered, original = get(api, a, q="SCHEMA")["exchanges"]
    assert original["continued_by"] == new and original["status"] == "closed"
    assert answered["follow_up_of"] == old and answered["status"] == "answered"
    assert answered["continued_by_job"] == successor
    assert get(api, a, q="two")["exchanges"] == [answered]
    assert not get(api, a, q="%")["exchanges"]
    send(api, a, sender, "finish").raise_for_status()
    assert send(api, a, start(api, a), "continue", question=new, to=successor).status_code == 409


def test_mcp_can_resume_outgoing_work_without_spoofing_a_peer(api, team, tmp_path):
    a, b, _ = team
    old, target = start(api, a), start(api, b)
    q = send(api, a, old, "ask", to=target, text="Next task?").json()["id"]
    send(api, a, old, "finish").raise_for_status()
    new = start(api, a, "New work")
    bridge = make_bridge(Client(Binding(tmp_path, "http://127.0.0.1", a["token"]), api))

    def call(name, **data):
        return asyncio.run(bridge.call_tool(name, data))[1]

    call("report_progress", job=new, title="Testing", mode="Verify")
    assert call("work_history", job=new)["updates"][0]["mode"] == "Verify"
    assert call("exchange_history", unresolved=True)["exchanges"][0]["id"] == q
    linked = call("continue_question", job=new, question=q, to=target)
    assert linked["id"] != q
    current = get(api, b, question=linked["id"])["exchanges"][0]
    assert current["question"] == "Next task?" and current["status"] == "waiting"
    assert current["sender"] == new and current["recipient"] == target
    assert current["via"] == "mcp" and current["continued_by_job"] == new
