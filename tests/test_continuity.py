"""The workspace brief is shared and versioned independently of individual prompts."""

from conftest import auth, start, workspace
from test_pairing import link, redeem


def propose(api, member, base=0, title="Resume uploads", **options):
    return api.post(
        "/v1/goals",
        headers=auth(member["token"]),
        json={
            "base": base,
            "title": title,
            "criteria": "Pass the offline test",
            "scope": "API and UI",
            "reason": "Team demo",
            **options,
        },
    )


def decide(api, member, proposal, action):
    return api.post(f"/v1/goals/{proposal}/{action}", headers=auth(member["token"]))


def brief(api, member):
    return api.get("/v1/brief", headers=auth(member["token"])).raise_for_status().json()


def test_owner_approval_and_stale_proposals(api, team):
    owner, guest, _ = team
    assert brief(api, guest)["goal"] is None
    one = propose(api, guest).raise_for_status().json()["id"]
    two = propose(api, owner, title="Parallel work").json()["id"]
    assert decide(api, guest, one, "approve").status_code == 403
    assert decide(api, workspace(api), one, "approve").status_code == 404
    assert decide(api, owner, one, "approve").json()["version"] == 1
    assert decide(api, owner, two, "approve").status_code == 409
    assert propose(api, owner).status_code == 409
    assert propose(api, guest, 1, "secret", reason="password=never-send-me").status_code == 422
    result = brief(api, guest)
    assert result["goal"]["title"] == "Resume uploads" and not result["proposals"]
    assert result["changes"]
    api.post(
        "/v1/brief/seen", json={"through": result["cursor"]}, headers=auth(guest["token"])
    ).raise_for_status()
    assert not brief(api, guest)["changes"] and brief(api, owner)["changes"]


def test_voting_freezes_membership_and_rechecks_revocations(api, team):
    from conftest import invite, join

    a, b, c = team
    p = propose(api, b).json()["id"]
    assert decide(api, a, p, "vote").status_code == 200
    assert decide(api, a, p, "approve").status_code == 409
    late = join(api, invite(api, a), "Late")
    assert decide(api, late, p, "yes").status_code == 403
    assert decide(api, b, p, "yes").status_code == 200
    assert decide(api, b, p, "yes").status_code == 409
    api.delete("/v1/members/" + b["id"], headers=auth(a["token"])).raise_for_status()
    decide(api, a, p, "yes").raise_for_status()
    decide(api, c, p, "no").raise_for_status()
    assert brief(api, a)["goal"] is None
    p = propose(api, a).json()["id"]
    decide(api, a, p, "vote").raise_for_status()
    decide(api, a, p, "yes").raise_for_status()
    decide(api, c, p, "yes").raise_for_status()
    assert not brief(api, a)["goal"]
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now + 86400
    assert brief(api, late)["goal"]["version"] == 1


def test_brief_has_public_work_not_prompts(api, team):
    a, b, _ = team
    token = auth(a["token"])
    job = start(api, a)
    api.post("/v1/flow/preferences", headers=token, json={"enabled": True}).raise_for_status()
    api.post(
        f"/v1/jobs/{job}/prompt", headers=token, json={"text": "private old prompt"}
    ).raise_for_status()
    api.post(f"/v1/jobs/{job}/finish", headers=token).raise_for_status()
    result = brief(api, b)
    assert result["finished"][0]["id"] == job
    assert "private old prompt" not in str(result)


def test_paired_agent_proposes_but_cannot_vote(api, team):
    owner, _, _ = team
    agent = redeem(api, link(api, owner)).json()
    assert brief(api, agent)["role"] == "agent"
    proposal = propose(api, agent).raise_for_status().json()
    assert decide(api, agent, proposal["id"], "approve").status_code == 403
    decide(api, owner, proposal["id"], "vote").raise_for_status()
    assert decide(api, agent, proposal["id"], "yes").status_code == 403
