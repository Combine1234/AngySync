"""Only verified sets can change hands. No server shell or repository push is required."""

import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import auth, workspace
from test_continuity import decide, propose
from test_continuity_devices import enroll


def device(api, member, folders=None):
    agent, _, uid, room = enroll(api, member, folders)
    api.post(f"/v1/devices/{uid}/approve", headers=auth(member["token"])).raise_for_status()
    return dict(
        member=auth(member["token"]), agent=auth(agent["token"]), job=agent["id"], room=room
    )


def build(api, user, paths=None, **options):
    return api.post(
        "/v1/drafts",
        headers=user["member"],
        json={
            "job": user["job"],
            "title": "Resume uploads",
            "paths": paths or ["src/api.py", "src/test_api.py"],
            **options,
        },
    )


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest(contents):
    return [
        {"path": path, "sha256": sha(data), "size": len(data)} for path, data in contents.items()
    ]


def put(api, user, task, contents, *, complete=True):
    path = f"/v1/jobs/{user['job']}/drafts/{task['id']}"
    body = {"revision": task["revision"], "files": manifest(contents)}
    state = api.post(path + "/batch", headers=user["agent"], json=body).raise_for_status().json()
    for data in contents.values():
        if sha(data) in state["missing"]:
            api.patch(
                path + "/batch/" + state["batch"] + "/" + sha(data),
                content=data,
                headers={**user["agent"], "content-type": "application/octet-stream"},
            ).raise_for_status()
            if not complete:
                break
    return api.post(
        path + "/complete",
        headers=user["agent"],
        json={"revision": task["revision"], "batch": state["batch"]},
    )


def act(api, user, task, action, **options):
    return api.post(
        f"/v1/drafts/{task['id']}/{action}",
        headers=user["member"],
        json={"revision": task["revision"], "job": user["job"], **options},
    )


def accept(api, user, task):
    return api.post(
        f"/v1/jobs/{user['job']}/drafts/{task['id']}/accept",
        headers=user["agent"],
        json={"revision": task["revision"], "batch": task["batch"]},
    )


def confirm_install(api, user, task):
    return api.post(
        f"/v1/jobs/{user['job']}/drafts/{task['id']}/warning",
        headers=user["agent"],
        json={"revision": task["revision"], "code": "ready"},
    )


def show(api, user):
    return api.get("/v1/brief", headers=user["member"]).raise_for_status().json()["drafts"][0]


FILES = {"src/api.py": b"def upload(): pass", "src/test_api.py": b"assert True"}


def test_receiver_conflict_is_local_and_old_checkpoint_keeps_its_time(api, team):
    a, b = [device(api, m) for m in team[:2]]
    task = build(api, a).raise_for_status().json()
    saved = put(api, a, task, FILES).raise_for_status().json()
    assert saved["saved"] and saved["saved"] == saved["updated"]
    act(api, a, saved, "pause", note="Continue tomorrow").raise_for_status()
    paused = show(api, b)
    act(api, b, paused, "take").raise_for_status()
    target = f"/v1/jobs/{b['job']}/drafts/{task['id']}/warning"
    api.post(
        target, headers=b["agent"], json={"revision": paused["revision"], "code": "conflict"}
    ).raise_for_status()
    own, peer = show(api, a), show(api, b)
    assert own["saved"] == peer["saved"] == saved["saved"]
    assert own["take"] is None and not own["warning"] and not peer["warning"]
    assert peer["take"]["warning"] == "conflict"
    assert peer["take"]["job"] == b["job"]
    act(api, b, paused, "cancel").raise_for_status()
    assert not show(api, b)["take"]
    assert accept(api, b, paused).status_code == 403
    act(api, a, paused, "resume").raise_for_status()


def test_empty_utf8_blob_and_superseded_pending_batch(api, team):
    a = device(api, team[0])
    selected = build(api, a).raise_for_status().json()
    assert put(api, a, selected, FILES, complete=False).status_code == 409
    new = {**FILES, "src/api.py": b""}
    verified = put(api, a, selected, new).raise_for_status().json()
    assert verified["files"][0]["size"] == 0
    with api.app.state.store.db() as db:
        assert not db.execute(
            "SELECT 1 FROM flow_events WHERE job=? AND ref LIKE 'draft-%' AND status='running'",
            (a["job"],),
        ).fetchone()
    assert act(api, a, verified, "publish", goal=0).is_success


def test_staged_set_handoff_then_publish(api, team):
    a, b = [device(api, m) for m in team[:2]]
    task = build(api, a).raise_for_status().json()
    assert put(api, a, task, FILES, complete=False).status_code == 409
    partial = show(api, b)
    assert partial["pending"] == 1 and not partial["batch"]
    assert act(api, b, partial, "take").status_code == 409
    assert not api.get("/v1/files", headers=a["member"]).json()["files"]
    done = put(api, a, task, FILES).raise_for_status().json()
    assert done["batch"] and done["revision"] > task["revision"]
    assert act(api, b, done, "take").status_code == 409
    assert act(api, a, done, "pause", note="Run the API test", outcome="failed").is_success
    paused = show(api, b)
    assert paused["note"] == "Run the API test" and paused["outcome"] == "failed"
    act(api, b, paused, "take").raise_for_status()
    item = manifest(FILES)[0]
    path = f"/v1/jobs/{b['job']}/drafts/{task['id']}/blob/{paused['batch']}/{item['sha256']}"
    assert api.get(path, headers=b["agent"]).content == FILES[item["path"]]
    assert api.get(path, headers=a["agent"]).status_code == 403
    taken = accept(api, b, paused).raise_for_status().json()
    assert taken["holder"] == b["job"]
    assert taken["warning"] == "installing"
    assert act(api, b, taken, "publish", goal=0, confirm_failed=True).status_code == 409
    assert confirm_install(api, b, paused).status_code == 409
    assert confirm_install(api, a, taken).status_code == 403
    confirm_install(api, b, taken).raise_for_status()
    assert taken["reported_by"] == "member" and taken["test_batch"] == paused["batch"]
    assert act(api, b, taken, "publish", goal=0, outcome="unknown").status_code == 409
    assert act(api, a, done, "publish", goal=0).status_code in (403, 409)
    view = api.get(f"/v1/drafts/{task['id']}/diff", headers=b["member"]).raise_for_status().json()
    assert "def upload" in str(view)
    saved = act(api, b, taken, "publish", goal=0, confirm_failed=True).raise_for_status().json()
    assert len(saved["published"]) == 2
    data = api.get("/v1/files", headers=a["member"]).json()["files"]
    assert {f["sha256"] for f in data} == {sha(v) for v in FILES.values()}
    assert not api.get("/v1/state", headers=b["member"]).json()["leases"]


def test_offline_first_valid_claim_wins(api, team):
    a, b, c = [device(api, m) for m in team]
    task = put(api, a, build(api, a).json(), FILES).raise_for_status().json()
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now + 121
    for user in [b, c]:
        act(api, user, task, "take").raise_for_status()
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda u: accept(api, u, task).status_code, [b, c]))
    assert sorted(codes) == [200, 409]
    res = api.post(
        f"/v1/jobs/{a['job']}/drafts/{task['id']}/batch",
        headers=a["agent"],
        json={"revision": task["revision"], "files": manifest(FILES)},
    )
    assert res.status_code in (403, 409)
    assert len(api.get("/v1/state", headers=b["member"]).json()["leases"]) == 2


@pytest.mark.parametrize(
    "name",
    [
        ".env",
        "src/.env",
        "src/credentials.json",
        "other/key.py",
        "src/../bad",
        "src/.git/a",
        "src/id_rsa",
        "src/key.pem",
    ],
)
def test_refuse_outside_scope(api, team, name):
    user = device(api, team[0])
    assert build(api, user, paths=[name]).status_code in (403, 422)


def test_failed_validation_and_quota_keep_old_snapshot(api, team):
    user = device(api, team[0])
    task = put(api, user, build(api, user).json(), FILES).json()
    first = show(api, user)
    assert (
        sum(map(len, FILES.values()))
        == api.get("/v1/state", headers=user["member"]).json()["storage"]["used"]
    )
    store = api.app.state.store
    store.quota = sum(map(len, FILES.values())) + 1
    url = f"/v1/jobs/{user['job']}/drafts/{task['id']}/batch"
    files = manifest({**FILES, "src/api.py": b"changed"})
    body = {"revision": task["revision"], "files": files}
    assert api.post(url, headers=user["agent"], json=body).status_code == 413
    assert show(api, user)["batch"] == first["batch"]
    store.quota = 10**6
    started = api.post(url, headers=user["agent"], json=body).json()
    r = api.patch(
        url + "/" + started["batch"] + "/" + sha(b"changed"),
        content=b"invalid",
        headers={**user["agent"], "content-type": "application/octet-stream"},
    )
    assert r.status_code == 422
    assert (
        api.get(f"/v1/drafts/{task['id']}/diff", headers=auth(workspace(api)["token"])).status_code
        == 404
    )


def test_goal_change_and_publish_conflict_never_partially_commit(api, team):
    owner = team[0]
    a = device(api, owner)
    task = put(api, a, build(api, a).json(), FILES).json()
    p = propose(api, owner).json()["id"]
    decide(api, owner, p, "approve").raise_for_status()
    assert act(api, a, task, "publish", goal=0).status_code == 409
    assert act(api, a, task, "publish", goal=1).status_code == 409
    api.post(
        "/v1/studio/save",
        headers=a["member"],
        json={"path": "src/test_api.py", "base": 0, "text": "changed on host"},
    ).raise_for_status()
    assert act(api, a, task, "publish", goal=1, reviewed=True).status_code == 409
    result = api.get("/v1/files", headers=a["member"]).json()["files"]
    assert [f["path"] for f in result] == ["src/test_api.py"]
