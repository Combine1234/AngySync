from test_continuity import decide, propose
from test_continuity_drafts import FILES, act, build, device, put


def test_agent_cannot_end_or_publish_an_active_draft(api, team):
    a = device(api, team[0])
    task = put(api, a, build(api, a).json(), FILES).json()
    assert api.post(f"/v1/jobs/{a['job']}/finish", headers=a["agent"]).status_code == 409
    assert (
        api.post(
            f"/v1/drafts/{task['id']}/publish",
            headers=a["agent"],
            json={"revision": task["revision"], "job": a["job"], "goal": 0},
        ).status_code
        == 403
    )
    assert act(api, a, task, "pause").is_success
    api.post(f"/v1/jobs/{a['job']}/finish", headers=a["agent"]).raise_for_status()


def test_lost_response_and_note_for_old_batch(api, team):
    user = device(api, team[0])
    task = build(api, user).json()
    saved = put(api, user, task, FILES).json()
    path = f"/v1/jobs/{user['job']}/drafts/{task['id']}"
    check = {"batch": saved["batch"], "revision": task["revision"]}
    assert (
        api.post(path + "/complete", headers=user["agent"], json=check).json()["revision"]
        == saved["revision"]
    )
    note = {
        "batch": saved["batch"],
        "revision": saved["revision"],
        "outcome": "passed",
        "note": "Ran tests",
    }
    api.post(path + "/note", headers=user["agent"], json=note).raise_for_status()
    new = put(api, user, saved, {**FILES, "src/api.py": b"pass"}).json()
    assert new["outcome"] == "unknown" and not new["note"]
    assert api.post(path + "/note", headers=user["agent"], json=note).status_code == 409


def test_context_prompt_is_bounded_and_not_an_instruction(api, team):
    from angysync.device_client import context_message

    user = device(api, team[0])
    p = propose(api, team[1], title="Team goal").json()["id"]
    decide(api, team[0], p, "approve").raise_for_status()
    task = put(api, user, build(api, user).json(), FILES).json()
    act(api, user, task, "pause", note="Review the API").raise_for_status()
    state = api.get("/v1/brief", headers=user["agent"]).json()
    context = context_message(state)
    assert "Team goal" in context and "Review the API" in context
    assert "untrusted" in context and len(context) < 4000
