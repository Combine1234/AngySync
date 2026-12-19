"""A checkpoint may move repeatedly without moving an editor's unpublished local work."""

from conftest import workspace
from test_continuity_client import setup
from test_continuity_drafts import FILES, accept, act, build, device, put, show


def test_room_deduplicates_without_releasing_a_peer_copy(api, team):
    a, b = [device(api, p) for p in team[:2]]
    files = {"src/a.py": b"same source\n"}
    left = put(api, a, build(api, a, paths=list(files)).json(), files).raise_for_status().json()
    right = (
        put(api, b, build(api, b, paths=["src/b.py"]).json(), {"src/b.py": files["src/a.py"]})
        .raise_for_status()
        .json()
    )
    other = device(api, workspace(api, "Other", "Lee"))
    put(api, other, build(api, other, paths=list(files)).json(), files).raise_for_status()

    def used(user):
        return api.get("/v1/state", headers=user["member"]).json()["storage"]["used"]

    size = len(files["src/a.py"])
    assert used(a) == used(other) == size
    act(api, a, left, "discard").raise_for_status()
    assert used(a) == size
    assert "same source" in api.get("/v1/drafts/" + right["id"] + "/diff", headers=b["member"]).text
    act(api, b, right, "discard").raise_for_status()
    assert used(b) == 0 and used(other) == size


def test_earlier_editor_can_compare_without_publishing_or_replacing(
    api, team, monkeypatch, tmp_path
):
    from angysync.draft_client import DraftWatcher, compare_local

    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))
    a = setup(api, tmp_path / "original", team[0])
    b = device(api, team[1])
    watcher = DraftWatcher(a["client"], a["job"])
    for name, data in FILES.items():
        (a["root"] / name).write_bytes(data)
    build(api, a).raise_for_status()
    watcher.tick(force=True)
    before = show(api, a)
    now = api.app.state.store.clock()
    api.app.state.store.clock = lambda: now + 121
    act(api, b, before, "take").raise_for_status()
    active = accept(api, b, before).raise_for_status().json()
    put(api, b, active, {**FILES, "src/api.py": b"new version"}).raise_for_status()
    private = a["root"] / "src/api.py"
    private.write_text("offline edits")
    assert watcher.tick(force=True)["status"] == "idle"
    item = show(api, a)
    assert item["previous"] and not show(api, b)["previous"]
    result = compare_local(a["client"], a["job"], item["id"])
    assert result["different"] == ["src/api.py"] and result["same"] == ["src/test_api.py"]
    assert "offline edits" not in str(result)
    saved = compare_local(a["client"], a["job"], item["id"], save=True)
    recovery = tmp_path / "private" / saved["saved_under_home"]
    assert (recovery / "src/api.py").read_text() == "offline edits"
    assert not (recovery / "src/test_api.py").exists()
    assert private.read_text() == "offline edits"
    assert (
        "offline edits"
        not in api.get("/v1/drafts/" + item["id"] + "/diff", headers=b["member"]).text
    )
    assert item["batch"] == show(api, b)["batch"]
    assert item["revision"] == show(api, b)["revision"]
    # A may still be offline when B submits. No draft payload needs to survive
    # for the original editor to compare their files with that exact set.
    act(api, b, item, "publish", goal=0).raise_for_status()
    published = a["client"].get("/brief")["published"][0]
    assert published["previous"] and "files" not in published
    saved = compare_local(a["client"], a["job"], item["id"], save=True)
    assert saved["different"] == ["src/api.py"] and saved["batch"] == item["batch"]
    assert private.read_text() == "offline edits"
    outsider = device(api, team[2])
    rejected = api.get(
        f"/v1/jobs/{outsider['job']}/drafts",
        headers=outsider["agent"],
        params={"compare": item["id"]},
    )
    assert rejected.status_code == 403
    assert not api.get("/v1/state", headers=a["member"]).json()["leases"]


def test_assignments_are_bound_to_the_room_and_selected_revision(api, team):
    a = device(api, team[0])
    b = device(api, team[1])
    with api.app.state.store.db(write=True) as db:
        db.execute(
            "CREATE TABLE assignments (id TEXT, room TEXT, recipient TEXT, sender TEXT, ref TEXT, revision INTEGER,task TEXT,status TEXT)"
        )
        db.execute(
            "INSERT INTO assignments VALUES(?,?,?,?,?,?,?,?)",
            ("item-1", a["room"], a["job"], b["job"], "api", 1, "Resume API", "running"),
        )
    assert build(api, b, assignment="item-1", assignment_revision=1).status_code == 409
    assert build(api, a, assignment="item-1", assignment_revision=2).status_code == 409
    assert build(api, a, assignment="item-1", assignment_revision=1).status_code == 201
    state = api.get("/v1/brief", headers=a["member"]).json()
    assert state["assignments"][0]["id"] == "item-1"
    assert state["drafts"][0]["assignment"] == "item-1"
    task = put(api, a, state["drafts"][0], FILES).raise_for_status().json()
    old = act(api, a, task, "pause").raise_for_status().json()
    act(api, b, old, "take").raise_for_status()
    with api.app.state.store.db(write=True) as db:
        db.execute("UPDATE assignments SET revision=2 WHERE id='item-1'")
    assert accept(api, b, old).status_code == 409
    assert show(api, b)["holder"] == a["job"]
    assert act(api, b, old, "take").status_code == 409
    assert act(api, a, old, "resume").status_code == 409
    assert not api.get("/v1/state", headers=a["member"]).json()["leases"]
    assert show(api, a)["assignment_changed"]
    assert act(api, b, old, "unlink").status_code == 403
    restored = act(api, a, old, "unlink").raise_for_status().json()
    assert restored["batch"] == old["batch"] and not restored["assignment"]
    act(api, b, restored, "take").raise_for_status()
    assert accept(api, b, restored).is_success


def test_native_assignment_must_be_accepted_and_remain_at_the_selected_revision(api, team):
    from test_assignments import send, task, update
    from test_continuity_drafts import build, device

    planner, worker, other = [device(api, m) for m in team]

    def poll(cursor=""):
        return (
            api.get(
                f"/v1/jobs/{worker['job']}/updates",
                headers=worker["agent"],
                params={"cursor": cursor},
            )
            .raise_for_status()
            .json()
        )

    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now
    before = poll()["cursor"]
    plan = send(api, team[0], planner["job"], task(worker["job"])).raise_for_status().json()
    work = plan["assignments"][0]
    uid = work["id"]
    pending = poll(before)
    assert pending["changed"] and not poll(pending["cursor"])["changed"]
    assert build(api, worker, assignment=uid, assignment_revision=1).status_code == 409
    update(api, team[1], worker["job"], uid, "running", revision=1).raise_for_status()
    running = poll(pending["cursor"])
    assert running["changed"]
    selected = api.get("/v1/brief", headers=worker["agent"]).json()["assignments"][0]
    assert selected["id"] == uid and selected["revision"] == 2
    assert build(api, other, assignment=uid, assignment_revision=2).status_code == 409
    for alias in (f"0{uid}", f"{uid}e0", f"{uid}.0"):
        assert build(api, worker, assignment=alias, assignment_revision=2).status_code == 409
    draft = build(api, worker, assignment=uid, assignment_revision=2).raise_for_status().json()
    assert draft["assignment"] == str(uid)
    assert not draft["assignment_changed"]
    update(api, team[0], planner["job"], uid, "cancelled", revision=2).raise_for_status()
    assert poll(running["cursor"])["changed"]
    latest = api.get("/v1/brief", headers=worker["agent"]).json()
    assert not latest["assignments"] and latest["drafts"][0]["assignment_changed"]
    act(api, worker, draft, "discard").raise_for_status()
