"""Existing membership, several browsers, sign-out, and account lifecycle."""

from concurrent.futures import ThreadPoolExecutor

from conftest import auth, invite, start
from fastapi.testclient import TestClient

from angysync.accounts import SESSION_SECONDS
from angysync.store import digest, issue

WEB = {"X-AngySync-Client": "web", "Origin": "https://studio.test"}
PASS = "a test-only passphrase with spaces"
LOGIN = {"username": "My.Test", "password": PASS}


def enroll(api, user, credentials=LOGIN):
    return api.post("/v1/auth/account", headers=auth(user["token"]), json=credentials)


def device(api):
    return TestClient(api.app, base_url="https://studio.test", headers=WEB)


def login(browser, credentials=LOGIN):
    return browser.post("/v1/auth/login", json=credentials)


def test_password_projects_preserve_tokens_and_memberships_across_devices(api, team):
    owner, guest, _ = team
    assert enroll(api, owner).is_success
    first, second = device(api), device(api)
    assert login(first).is_success and login(second).is_success
    response = first.post("/v1/projects", json={"name": "Design"})
    assert response.status_code == 201, response.text
    project = response.json()
    assert "token" not in project
    path = "/v1/projects/" + project["room"] + "/open"
    scope = {"X-AngySync-Project": project["id"], "X-AngySync-Member": owner["id"]}
    server = api.post(path, headers=auth(owner["token"])).json()
    work = start(api, server, "Publish shared scene")
    for browser in first, second:
        assert browser.get("/v1/state").json()["me"] == owner["id"]
        assert "token" not in browser.post(path).json()
        state = browser.get("/v1/state", headers=scope).json()
        assert state["me"] == project["id"] and state["role"] == "owner"
        assert state["jobs"][0]["id"] == work
        assert browser.get("/v1/auth/session", headers=scope).status_code == 400
        assert browser.get("/v1/projects", headers=scope).status_code == 400
        assert (
            browser.get("/v1/state", headers={"X-AngySync-Project": guest["id"]}).status_code == 403
        )
        assert browser.post("/v1/auth/logout").is_success
        assert browser.get("/v1/state", headers=scope).status_code == 401
        assert login(browser).is_success
        assert browser.post(path).json()["id"] == project["id"]
        assert api.get("/v1/state", headers=auth(server["token"])).is_success
    assert api.post(path, headers=auth(owner["token"])).json()["token"] == server["token"]


def test_password_joined_project_rechecks_membership_without_leaving_home(api, team):
    owner, guest, _ = team
    assert enroll(api, guest).is_success
    browser = device(api)
    assert login(browser).is_success
    project = api.post("/v1/projects", json={"name": "New"}, headers=auth(owner["token"])).json()
    member = browser.post(
        "/v1/projects/join", json={"invite": invite(api, project), "display": "Guest"}
    ).json()
    assert member["role"] == "member" and "token" not in member
    scope = {"X-AngySync-Project": member["id"]}
    assert browser.get("/v1/state", headers=scope).json()["me"] == member["id"]
    assert browser.post("/v1/invites", headers=scope).status_code == 403
    assert api.delete("/v1/members/" + member["id"], headers=auth(project["token"])).is_success
    revoked = browser.get("/v1/state", headers=scope)
    assert revoked.status_code == 403 and "X-AngySync-Project-Ended" in revoked.headers
    assert browser.get("/v1/state").json()["me"] == guest["id"]
    assert len(browser.get("/v1/projects").json()["projects"]) == 1


def test_two_devices_see_original_work_and_sign_out_independently(api, team):
    owner, guest, _ = team
    job = start(api, owner, "Older task")
    api.post(f"/v1/jobs/{job}/finish", headers=auth(owner["token"])).raise_for_status()
    assert enroll(api, owner).status_code == 201
    assert enroll(api, owner).status_code == 409
    assert enroll(api, guest, {**LOGIN, "username": "my.test"}).status_code == 409
    first, second = device(api), device(api)
    result = login(first, {**LOGIN, "username": "my.test"})
    assert result.status_code == 200 and set(result.json()) == {"member", "username"}
    assert PASS not in result.text and owner["token"] not in result.text
    cookie = result.headers["set-cookie"].lower()
    assert all(
        v in cookie for v in ("__host-angysync=", "secure", "httponly", "samesite=strict", "path=/")
    )
    assert "domain=" not in cookie
    assert login(second).is_success
    assert first.cookies.get("__Host-angysync") != second.cookies.get("__Host-angysync")
    for browser in (first, second):
        current = browser.get("/v1/state").json()
        assert current["role"] == "owner" and current["me"] == owner["id"]
        assert current["room"]["id"] == owner["room"]
        assert len(current["members"]) == 3
        assert browser.get("/v1/activity").json()["updates"][0]["title"] == "Older task"
        assert browser.get("/v1/auth/session").json()["devices"] == 2
    with api.app.state.store.db() as db:
        password = db.execute("SELECT password_hash FROM accounts").fetchone()[0]
        assert password.startswith("$argon2id$") and PASS not in password
        assert (
            db.execute(
                "SELECT count(*) FROM browser_sessions WHERE digest=?",
                (digest(first.cookies.get("__Host-angysync")),),
            ).fetchone()[0]
            == 1
        )
    assert first.post("/v1/auth/logout").is_success
    assert first.get("/v1/state").status_code == 401
    assert second.get("/v1/auth/session").json()["devices"] == 1
    assert login(first).is_success
    assert second.post("/v1/auth/logout-all").is_success
    assert first.get("/v1/state").status_code == 401
    assert second.get("/v1/state").status_code == 401
    assert api.get("/v1/state", headers=auth(owner["token"])).is_success


def test_password_change_rotation_and_revocation_end_existing_sessions(api, team):
    owner, guest, _ = team
    assert enroll(api, guest).is_success
    first, second = device(api), device(api)
    for browser in (first, second):
        assert login(browser).is_success
    replacement = "new test-only password here"
    payload = {"current": "wrong", "password": replacement}
    assert first.post("/v1/auth/password", json=payload).status_code == 403
    assert second.get("/v1/state").status_code == 200
    assert first.post("/v1/auth/password", json={**payload, "current": PASS}).is_success
    assert second.get("/v1/state").status_code == 401
    assert login(second).status_code == 401
    credentials = {**LOGIN, "password": replacement}
    assert login(second, credentials).is_success
    with api.app.state.store.db(write=True) as db:
        db.execute("UPDATE members SET digest=? WHERE id=?", (digest(issue("angy")), guest["id"]))
    assert second.get("/v1/state").status_code == 401
    assert login(second, credentials).is_success
    assert api.delete("/v1/members/" + guest["id"], headers=auth(owner["token"])).is_success
    assert second.get("/v1/state").status_code == 401
    assert login(first, credentials).status_code == 401


def test_no_uninvited_or_agent_enrollment_and_no_ambient_browser_actions(api, team):
    owner, other, _ = team
    assert api.post("/v1/auth/account", json=LOGIN).status_code == 401
    code = api.post("/v1/agent-links", headers=auth(owner["token"])).json()["code"]
    grant = api.post("/v1/agent-pair", json={"code": code, "agent": "Codex"}).json()
    assert enroll(api, grant).status_code == 403
    assert api.get("/v1/auth/session", headers=auth(grant["token"])).status_code == 403
    short = "too short"
    invalid = enroll(api, owner, {**LOGIN, "password": short})
    assert invalid.status_code == 422 and short not in invalid.text
    assert enroll(api, owner, {**LOGIN, "username": "invalid name"}).status_code == 422
    assert enroll(api, owner).is_success
    browser = device(api)
    assert (
        browser.post(
            "/v1/auth/login", json=LOGIN, headers={"origin": "https://another.test"}
        ).status_code
        == 403
    )
    assert login(browser).is_success
    for headers in (
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": "https://elsewhere.test"},
        {"X-AngySync-Client": ""},
    ):
        assert browser.post("/v1/invites", headers=headers).status_code == 403
    assert browser.get("/v1/state", headers={"X-AngySync-Member": other["id"]}).status_code == 401
    assert browser.get("/v1/state", headers=auth("invalid")).status_code == 401
    assert browser.get("/v1/state", headers=auth(other["token"])).json()["me"] == other["id"]
    assert browser.post("/v1/invites").is_success


def test_password_limits_expiry_and_local_device(api, team):
    user = team[1]
    clock = [1000]
    api.app.state.store.clock = lambda: clock[0]
    creds = {**LOGIN, "username": "นักพัฒนา"}
    assert enroll(api, user, creds).is_success
    browser = TestClient(
        api.app,
        base_url="http://127.0.0.1:8844",
        headers={**WEB, "Origin": "http://127.0.0.1:8844"},
    )
    unknown = login(browser)
    for _ in range(10):
        denied = login(browser, {**creds, "password": "wrong"})
        assert denied.status_code == unknown.status_code == 401
        assert denied.json() == unknown.json()
    limited = login(browser, creds)
    assert limited.status_code == 429 and limited.headers["retry-after"]
    clock[0] += 301
    result = login(browser, creds)
    assert result.is_success and "angysync_local_8844=" in result.headers["set-cookie"]
    assert browser.get("/v1/state").json()["role"] == "member"
    clock[0] += SESSION_SECONDS
    assert browser.get("/v1/state").status_code == 401


def test_atomic_username_assignment(api, team):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda user: enroll(api, user), team[:2]))
    assert sorted(r.status_code for r in results) == [201, 409]
    winner = next(
        user for user, result in zip(team, results, strict=False) if result.status_code == 201
    )
    browser = device(api)
    assert login(browser).json()["member"] == winner["id"]
