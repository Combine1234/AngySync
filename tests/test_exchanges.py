"""Job identity, origin and public coordination are distinct from human messages."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import auth, claim, start, workspace
from fastapi.testclient import TestClient

from angysync.bridge import Keeper, make_bridge
from angysync.client import Binding, Client
from angysync.server import create_app


def get(api, user, path="/exchanges", **params):
    response = api.get("/v1" + path, headers=auth(user["token"]), params=params)
    response.raise_for_status()
    return response.json()


def send(api, user, job, action, **body):
    return api.post(f"/v1/jobs/{job}/{action}", headers=auth(user["token"]), json=body)


def test_activity_keeps_older_open_links_and_new_replies(api, team):
    a, b, c = team
    j, k, t = start(api, a), start(api, b), start(api, c)
    q = send(api, a, j, "ask", to=k, text="Oldest").json()["id"]
    for n in range(7):
        later = send(api, b, k, "ask", to=t, text=str(n)).json()["id"]
    assert len(get(api, b, "/exchanges/activity")["links"]) == 2
    assert get(api, b, pending=True, mine=True)["exchanges"][0]["id"] == q
    assert not get(api, a, pending=True, mine=True)["exchanges"]
    assert get(api, c, question=q)["exchanges"][0]["question"] == "Oldest"
    send(api, b, k, "answer", question=q, text="Just answered").raise_for_status()
    assert get(api, a, "/exchanges/activity")["exchanges"][0]["id"] == q
    assert get(api, a)["exchanges"][0]["id"] == later
    send(api, c, t, "answer", question=later, text="ok").raise_for_status()
    links = get(api, b, "/exchanges/activity")["links"]
    assert links[0]["status"] == "waiting" and links[0]["id"] != later
    assert get(api, c, "/state")["questions"] == 6
    send(api, b, k, "finish").raise_for_status()
    assert not get(api, c, "/exchanges/activity")["links"]
    assert not get(api, c, "/state")["questions"]


def test_origins_and_legacy_database(api, team):
    a, b, _ = team
    legacy = start(api, a)
    root = api.app.state.store.root
    with api.app.state.store.db(write=True) as db:
        for table in ("job_origins", "agent_bridges", "exchanges"):
            db.execute(f"DROP TABLE {table}")
    with TestClient(create_app(root, "test-provider-only")) as reopened:
        labels = {"device": "โน้ตบุ๊ก", "source": "mcp", "mode": "Plan", "model": "Test 3"}
        job = start(reopened, b, agent="Codex", ref="ref", **labels)
        assert start(reopened, b, agent="Codex", ref="ref", device="Different") == job
        old, new = get(reopened, a, "/state")["jobs"]
        assert old["id"] == legacy and all(old[key] is None for key in labels)
        assert new["member"] == b["id"] and new["id"] == job
        assert all(new[key] == value for key, value in labels.items())
        assert not new["bridge"]
        assert not get(reopened, a)["exchanges"]


@pytest.mark.parametrize(
    "bad",
    [
        {"device": r"C:\Users\Private"},
        {"device": "/home/personal"},
        {"device": "192.168.1.2"},
        {"device": "2001:db8::1"},
        {"model": "a\nb"},
        {"mode": "X" * 65},
        {"source": "ssh"},
        {"member": "someone-else"},
    ],
)
def test_origin_rejects_unsafe_or_unsupported_labels(api, team, bad):
    res = api.post("/v1/jobs", headers=auth(team[0]["token"]), json={"title": "Task", **bad})
    assert res.status_code == 422
    assert not get(api, team[0], "/state")["jobs"]


def test_exchange_identity_privacy_and_history(api, team):
    a, b, observer = team
    outsider = workspace(api, "Other")
    first, second = start(api, a, agent="Codex"), start(api, b, agent="Codex")
    unrelated = start(api, b, agent="Codex")
    foreign = start(api, outsider)
    text = "Response schema?"
    assert send(api, b, first, "ask", to=second, text=text).status_code == 404
    assert send(api, a, first, "ask", to=first, text=text).status_code == 422
    assert send(api, a, first, "ask", to=foreign, text=text).status_code == 404
    sent = send(api, a, first, "ask", to=second, text=text, via="mcp")
    assert sent.status_code == 201
    q = sent.json()["id"]
    assert not get(api, outsider, job=first)["exchanges"]
    assert not get(api, a, "/messages")["messages"]
    assert send(api, a, second, "receive").status_code == 404
    assert send(api, b, unrelated, "receive").json()["questions"] == []
    entry = get(api, observer, pending=True)["exchanges"][0]
    assert (entry["status"], entry["sender_name"], entry["recipient_name"]) == (
        "waiting",
        "Mai",
        "Bee",
    )
    assert entry["received"] is None
    assert send(api, b, second, "receive").json()["questions"][0]["id"] == q
    assert get(api, a)["exchanges"][0]["status"] == "received"
    for user, job in ((a, second), (b, unrelated), (observer, second), (outsider, foreign)):
        assert send(api, user, job, "answer", question=q, text="no").status_code == 404
    assert send(api, b, second, "answer", question=q, text="auto", via="bridge").status_code == 422
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(
            pool.map(
                lambda x: send(api, b, second, "answer", question=q, text=x, via="mcp"), ["A", "B"]
            )
        )
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert not get(api, b, pending=True)["exchanges"]
    assert not send(api, b, second, "receive").json()["questions"]
    result = send(api, a, first, "receive").json()["exchanges"][0]
    assert result["status"] == "answered" and result["answer"] in ("A", "B")
    assert result["via"] == result["reply_via"] == "mcp"
    q2 = send(api, a, first, "ask", to=second, text="One more").json()["id"]
    send(api, a, first, "finish").raise_for_status()
    assert send(api, b, second, "answer", question=q2, text="too late").status_code == 409
    first_page = get(api, observer, limit=1)
    assert first_page["exchanges"][0]["status"] == "closed"
    assert first_page["before"] == q2
    assert get(api, observer, before=q2)["exchanges"] == [result]
    assert not get(api, observer, job=unrelated)["exchanges"]
    assert not get(api, a, pending=True)["exchanges"]


def test_agent_plan_check_in_and_lifecycle(api, team, tmp_path):
    a, b, c = team
    other = workspace(api)
    j1 = start(api, a, "Design API", agent="Codex")
    j2 = start(api, b, "Implement UI", agent="Claude Code")
    j3 = start(api, other)
    claim(api, a, j1, ["sample.ts"])
    keepers = [
        Keeper(Client(Binding(tmp_path, "http://localhost", u["token"]), http=api))
        for u in (a, b, other)
    ]
    clock = api.app.state.store.clock()
    api.app.state.store.clock = lambda: clock
    assert send(api, c, j1, "sync").status_code == 404
    keepers[0].sync_plan(j1)
    keepers[2].sync_plan(j3)
    assert not get(api, other)["exchanges"]
    keepers[1].sync_plan(j2)
    request = get(api, c)["exchanges"][0]
    assert request["kind"] == "plan" and request["status"] == "waiting"
    assert "Implement UI" in request["question"] and request["sender"] == j2
    manual = send(api, b, j2, "ask", to=j1, text="which schema?").json()["id"]
    keepers[0].sync_plan(j1)
    question, answered = get(api, c)["exchanges"]
    assert question["id"] == manual and question["status"] == "waiting"
    assert answered["status"] == "answered" and "Design API" in answered["answer"]
    assert answered["reply_via"] == "bridge"
    assert all(j["bridge"] for j in get(api, c, "/state")["jobs"])
    api.app.state.store.clock = lambda: clock + 21
    assert not any(j["bridge"] for j in get(api, c, "/state")["jobs"])
    keepers[1].sync_plan(j2)
    keepers[0].sync_plan(j1)
    assert len(get(api, c)["exchanges"]) == 2
    api.app.state.store.clock = lambda: clock + 3601
    assert not get(api, c, "/state")["jobs"]
    assert get(api, c)["exchanges"][0]["status"] == "idle"
    assert send(api, a, j1, "sync").status_code == 409
    api.delete("/v1/members/" + b["id"], headers=auth(a["token"])).raise_for_status()
    assert send(api, b, j2, "receive").status_code == 401
    assert get(api, c)["exchanges"][0]["status"] == "closed"


def test_two_mcp_clients_ask_receive_answer(api, team, tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_DEVICE", "Studio")

    async def scenario():
        a, b = [
            make_bridge(Client(Binding(tmp_path, "http://localhost", u["token"]), http=api))
            for u in team[:2]
        ]
        await a.call_tool(
            "start_job", {"title": "Build UI", "agent": "Codex", "model": "Model A", "mode": "Plan"}
        )
        await b.call_tool("start_job", {"title": "Define schema", "agent": "Claude Code"})
        first, second = get(api, team[0], "/state")["jobs"]
        assert (first["device"], first["model"], first["mode"], first["source"]) == (
            "Studio",
            "Model A",
            "Plan",
            "mcp",
        )
        await a.call_tool(
            "ask_agent", {"job": first["id"], "to": second["id"], "text": "Which key?"}
        )
        response = await b.call_tool("agent_inbox", {"job": second["id"]})
        assert "Which key?" in str(response)
        q = get(api, team[1])["exchanges"][0]
        assert q["status"] == "received"
        await b.call_tool(
            "answer_agent", {"job": second["id"], "question": q["id"], "text": "project_id"}
        )
        assert "project_id" in str(await a.call_tool("agent_inbox", {"job": first["id"]}))
        assert not get(api, team[0], "/messages")["messages"]

    asyncio.run(scenario())
