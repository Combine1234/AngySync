"""A draft only owns the lease IDs it created, even when its paths are reused."""

import pytest
from conftest import auth, claim, start
from test_continuity_drafts import FILES, accept, act, build, device, put, show

PATH = "src/api.py"


def live(api, user):
    leases = api.get("/v1/state", headers=user["member"]).raise_for_status().json()["leases"]
    return {item["path"]: item["id"] for item in leases}


def saved(api, editor):
    task = build(api, editor).raise_for_status().json()
    return put(api, editor, task, FILES).raise_for_status().json()


def test_discard_after_pause_preserves_a_new_claim_even_for_same_job(api, team):
    a, b, _ = team
    editor = device(api, a)
    peer = start(api, b)
    draft = saved(api, editor)
    old = live(api, editor)[PATH]
    paused = act(api, editor, draft, "pause").raise_for_status().json()
    assert live(api, editor) == {}
    new = claim(api, a, editor["job"], [PATH])["acquired"][0]["id"]
    assert old != new
    assert not claim(api, b, peer, [PATH])["ok"]
    act(api, editor, paused, "discard").raise_for_status()
    assert live(api, editor) == {PATH: new}
    assert not claim(api, b, peer, [PATH])["ok"]


@pytest.mark.parametrize("action", ["pause", "discard"])
@pytest.mark.parametrize("when", ["before", "replacement", "expired"])
def test_independent_claims_survive_draft_cleanup(api, team, action, when):
    a = team[0]
    editor = device(api, a)
    job = editor["job"]
    if when == "before":
        claim(api, a, job, [PATH])
    draft = saved(api, editor)
    if when == "replacement":
        original = live(api, editor)[PATH]
        api.post(
            f"/v1/jobs/{job}/release", headers=auth(a["token"]), json={"leases": [original]}
        ).raise_for_status()
    if when == "expired":
        store = api.app.state.store
        now = store.clock()
        store.clock = lambda: now + 121
    independent = claim(api, a, job, [PATH])["acquired"][0]["id"]
    # Refreshing an editing draft must retain its existing ownership records.
    current = act(api, editor, draft, "resume").raise_for_status().json()
    act(api, editor, current, action).raise_for_status()
    assert live(api, editor) == {PATH: independent}


def test_handoff_keeps_receivers_earlier_lease(api, team):
    sender, receiver = [device(api, m) for m in team[:2]]
    paused = act(api, sender, saved(api, sender), "pause").raise_for_status().json()
    earlier = claim(api, team[1], receiver["job"], [PATH])["acquired"][0]["id"]
    act(api, receiver, paused, "take").raise_for_status()
    taken = accept(api, receiver, paused).raise_for_status().json()
    assert set(live(api, receiver)) == set(FILES)
    act(api, receiver, taken, "discard").raise_for_status()
    assert live(api, receiver) == {PATH: earlier}


def test_pausing_for_reviewed_request_releases_only_that_independent_lease(api, team):
    a, b, _ = team
    editor, peer = device(api, a), start(api, b)
    leases = claim(api, a, editor["job"], list(FILES))["acquired"]
    assert not claim(api, b, peer, [PATH])["ok"]
    request = {"requester": peer, "lease": leases[0]["id"]}
    paused = act(api, editor, saved(api, editor), "pause", file_request=request)
    paused.raise_for_status()
    assert live(api, editor) == {leases[1]["path"]: leases[1]["id"]}
    assert claim(api, b, peer, [PATH])["ok"]


@pytest.mark.parametrize(
    "path,blocked", [("SRC", True), ("src/api.py/file", True), ("src2", False)]
)
def test_brief_and_resume_agree_on_nested_reservations(api, team, path, blocked):
    editor = device(api, team[0])
    paused = act(api, editor, saved(api, editor), "pause").raise_for_status().json()
    claim(api, team[1], start(api, team[1]), [path])
    assert show(api, editor)["blocked"] is blocked
    assert act(api, editor, paused, "resume").status_code == (409 if blocked else 200)


@pytest.mark.parametrize("order", [False, True])
def test_draft_file_cannot_be_directory_even_with_different_casing(api, team, order):
    editor = device(api, team[0])
    paths = ["src/API.py", "src/api.py/nested/file.py"]
    assert build(api, editor, paths[::-1] if order else paths).status_code == 422
    assert not live(api, editor)
    assert build(api, editor, [PATH, "src/api.py-other/file.py"]).status_code == 201


def test_pre_upgrade_draft_preserves_leases_of_unknown_origin(api, team):
    from angysync.draft_store import SCHEMA

    editor = device(api, team[0])
    task = saved(api, editor)
    original = live(api, editor)
    with api.app.state.store.db(write=True) as db:
        db.execute("DROP TABLE draft_leases")
        db.executescript(SCHEMA)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    act(api, editor, task, "discard").raise_for_status()
    assert live(api, editor) == original


def test_maximum_draft_can_pause_and_resume_as_a_complete_set(api, team):
    from angysync.draft_rules import MAX_FILES

    editor = device(api, team[0])
    files = {f"src/module{i}.py": f"n = {i}".encode() for i in range(MAX_FILES)}
    assert build(api, editor, [*files, "src/extra.py"]).status_code == 422
    assert not live(api, editor)
    draft = build(api, editor, list(files)).raise_for_status().json()
    assert draft["reserved"] == len(files)
    done = put(api, editor, draft, files).raise_for_status().json()
    paused = act(api, editor, done, "pause").raise_for_status().json()
    assert not live(api, editor)
    active = act(api, editor, paused, "resume").raise_for_status().json()
    assert active["reserved"] == len(files)
    act(api, editor, active, "discard").raise_for_status()
    assert not live(api, editor)
