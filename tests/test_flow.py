from conftest import ADMIN, auth, claim, start, workspace
from fastapi.testclient import TestClient
from test_exchanges import get, send
from test_files import publish
from test_pairing import link, redeem
from test_projects import create

from angysync.server import create_app


def preference(api, user, enabled):
    return api.post("/v1/flow/preferences", headers=auth(user["token"]), json={"enabled": enabled})


def test_flow_prompt_control_is_per_member_and_project(api, team):
    a, b, _ = team
    child = create(api, a, "Sibling")
    job = start(api, a)
    assert send(api, a, job, "prompt", text="unshared prompt").json()["reason"] == "off"
    assert preference(api, a, True).is_success
    assert get(api, a, "/state")["share_prompts"]
    assert not get(api, child, "/state")["share_prompts"]
    assert not get(api, b, "/state")["share_prompts"]
    assert send(api, b, job, "prompt", text="not my job").status_code == 404
    token = "pair_" + "x" * 43
    assert send(api, a, job, "prompt", text=token).json()["reason"] == "sensitive"
    item = send(api, a, job, "prompt", text="ช่วยแก้ไขภาพ\nให้สว่างขึ้น", ref="abc").json()
    assert send(api, a, job, "prompt", text="retry", ref="abc").json() == item
    assert preference(api, a, False).is_success
    assert not send(api, a, job, "prompt", text="later prompt").json()["shared"]
    rows = get(api, b, "/flow", kind="prompt")["events"]
    assert len(rows) == 1 and rows[0]["detail"] == "ช่วยแก้ไขภาพ\nให้สว่างขึ้น"
    assert not get(api, child, "/flow", job=job)["events"]
    path = "/v1/flow/prompts/" + str(item["id"])
    assert api.delete(path, headers=auth(b["token"])).status_code == 404
    assert api.delete(path, headers=auth(a["token"])).is_success
    assert not get(api, a, "/flow", kind="prompt")["events"]
    with api.app.state.store.db() as db:
        stored = str(list(db.iterdump()))
        assert all(
            x not in stored for x in ["unshared prompt", "later prompt", token, "ช่วยแก้ไขภาพ"]
        )


def test_flow_follows_delegations_and_job_closure(api, team):
    owner, friend, _ = team
    job = start(api, owner)
    send(
        api, owner, job, "subagents", ref="docs", agent="Reviewer", task="Check examples"
    ).raise_for_status()
    send(
        api, owner, job, "subagents", ref="docs", agent="Reviewer", progress="Read guide"
    ).raise_for_status()
    send(api, owner, job, "finish").raise_for_status()
    entries = get(api, friend, "/flow", kind="subagent", job=job)["events"]
    assert entries[0]["status"] == "stopped"
    assert entries[-1]["detail"] == "Check examples"
    assert entries[1]["detail"] == "Read guide"


def test_flow_groups_tasks_questions_and_files_without_reading_chat(api, team):
    a, b, c = team
    first = start(api, a)
    second = start(api, b)
    api.post(
        "/v1/messages",
        headers=auth(a["token"]),
        json={"text": "personal conversation", "to": b["id"]},
    ).raise_for_status()
    claim(api, a, first, ["art/banner.png"])
    question = send(api, a, first, "ask", to=second, text="Ready to review?").json()["id"]
    send(api, b, second, "answer", question=question, text="Ready.").raise_for_status()
    send(
        api, a, first, "events", kind="image", status="running", progress=50, label="Rendering"
    ).raise_for_status()
    asset = publish(api, a, b"file")
    send(
        api,
        a,
        first,
        "events",
        kind="image",
        status="done",
        progress=100,
        label="Exported",
        file_id=asset["id"],
    ).raise_for_status()
    send(api, a, first, "finish").raise_for_status()
    assert send(api, a, first, "events", kind="test", label="too late").status_code == 404
    data = get(api, c, "/flow")
    assert "personal conversation" not in str(data)
    assert data["events"][0]["status"] == "finished"
    assert [e["detail"] for e in data["events"] if e["kind"] == "exchange"] == [
        "Ready.",
        "Ready to review?",
    ]
    assert any(e["label"] == "Reserved 1 file" for e in data["events"])
    assert get(api, c, "/flow", member=a["id"], kind="image")["events"][0]["file_id"] == asset["id"]
    page = get(api, b, "/flow", job=first, limit=2)
    more = get(api, b, "/flow", job=first, before=page["before"])
    assert more["events"] and page["events"] + more["events"] == [
        e for e in data["events"] if e["job"] == first
    ]
    assert not get(api, workspace(api, "Separate"), "/flow")["events"]
    with TestClient(create_app(api.app.state.store.root, ADMIN)) as again:
        assert get(again, c, "/flow") == data


def test_task_agent_cannot_opt_in_read_prompts_or_attach_another_rooms_file(api, team):
    owner, guest, _ = team
    paired = redeem(api, link(api, owner)).json()
    job = paired["id"]
    other = start(api, guest)
    assert preference(api, paired, True).status_code == 403
    assert not send(api, paired, job, "prompt", text="blocked").json()["shared"]
    assert api.get("/v1/flow", headers=auth(paired["token"])).status_code == 403
    assert send(api, paired, other, "events", kind="file", label="no").status_code == 403
    foreign = publish(api, workspace(api, "other"), b"no")
    assert (
        send(api, paired, job, "events", kind="file", label="no", file_id=foreign["id"]).status_code
        == 404
    )
    assert send(api, paired, job, "events", kind="process", label="Running").status_code == 201
    assert preference(api, owner, True).is_success
    assert send(api, paired, job, "prompt", text="visible").json()["shared"]
    assert get(api, guest, "/flow", kind="prompt")["events"][0]["detail"] == "visible"
