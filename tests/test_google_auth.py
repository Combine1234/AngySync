"""Exercise real signature verification with an offline, per-test Google key set."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import jwt
import pytest
from conftest import ADMIN, auth, invite, join, start
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from test_accounts import LOGIN, PASS, WEB, device, enroll, login

from angysync import google_identity
from angysync.google_auth import CHALLENGE_SECONDS
from angysync.server import create_app

GOOGLE = "/v1/auth/google"
CLIENT = "1234567890-test.apps.googleusercontent.com"


def configure(root, origin=WEB["Origin"]):
    path = root / "google.json"
    path.write_text(json.dumps({"origin": origin, "client_id": CLIENT}), encoding="utf-8")
    return path


@pytest.fixture
def issuer(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update(kid="test-key", alg="RS256", use="sig")
    monkeypatch.setattr(google_identity, "_fetch_keys", lambda: ({"keys": [jwk]}, 300))

    def sign(challenge_nonce, **overrides):
        now = int(time.time())
        payload = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT,
            "azp": CLIENT,
            "iat": now,
            "exp": now + 180,
            "sub": "google-test-123",
            "email": "mai@example.test",
            "email_verified": True,
            "nonce": challenge_nonce,
            **overrides,
        }
        headers = {"kid": "test-key"}
        return jwt.encode(payload, key, algorithm="RS256", headers=headers)

    return sign


@pytest.fixture
def browser(api):
    configure(api.app.state.store.root)
    with device(api) as client:
        yield client


def challenge(browser, issuer, user=None, current=None, claims=None, *, session_link=False):
    headers = auth(user["token"]) if user else {}
    action = "/link/start" if user or session_link else "/start"
    result = browser.post(
        GOOGLE + action, headers=headers, json={"current": current} if current else {}
    )
    assert result.status_code == 200, result.text
    nonce = result.json()["nonce"]
    assert result.json()["client_id"] == CLIENT
    return {"nonce": nonce, "credential": issuer(nonce, **(claims or {}))}


def link(browser, issuer, user, **kwargs):
    proof = challenge(browser, issuer, user, **kwargs)
    return browser.post(GOOGLE + "/link", headers=auth(user["token"]), json=proof)


def sign_in(browser, issuer, **claims):
    return browser.post(GOOGLE + "/login", json=challenge(browser, issuer, claims=claims))


def test_open_signup_creates_one_private_home_and_preserves_quota(tmp_path, issuer):
    root = tmp_path / "hosted"
    root.mkdir()
    configure(root)
    (root / "hosted.enabled").touch()
    marker = root / "google-signup.enabled"
    marker.touch()
    app = create_app(root, ADMIN)
    with TestClient(app) as api, device(api) as first, device(api) as second:
        assert first.get(GOOGLE).json() == {"enabled": True, "invite_only": False}
        assert sign_in(first, issuer, email_verified=False).status_code == 403
        with app.state.store.db() as db:
            assert db.execute("SELECT count(*) FROM rooms").fetchone()[0] == 0
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(lambda client: sign_in(client, issuer, given_name="มะลิ"), (first, second))
            )
        assert all(result.is_success for result in results)
        member = results[0].json()["member"]
        assert all(
            result.json()["member"] == member and "token" not in result.text for result in results
        )
        assert sum(bool(result.json().get("created")) for result in results) == 1
        state = first.get("/v1/state").json()
        assert state["role"] == "owner" and state["room"]["name"] == "My workspace"
        assert state["members"] == [{"id": member, "display": "มะลิ", "role": "owner"}]
        assert first.get("/v1/auth/session").json()["devices"] == 2
        assert first.get("/v1/projects").json()["slots"] == {
            "used": 1,
            "max": 3,
            "bytes": 2_000_000_000,
            "primary": True,
        }
        for name in ("Art", "Audio"):
            assert first.post("/v1/projects", json={"name": name}).status_code == 201
        assert first.post("/v1/projects", json={"name": "Excess"}).status_code == 409
        assert second.post("/v1/auth/logout").is_success
        marker.unlink()
        assert second.get(GOOGLE).json()["invite_only"]
        assert sign_in(second, issuer, given_name="Changed").json() == {"member": member}
        assert second.get("/v1/state").json()["members"] == state["members"]
        assert len(second.get("/v1/projects").json()["projects"]) == 3
        assert sign_in(second, issuer, sub="new").status_code == 403


def test_signup_isolated_until_explicit_invitation(api, browser, team, issuer):
    owner, invited, _ = team
    marker = api.app.state.store.root / "google-signup.enabled"
    marker.touch()
    assert link(browser, issuer, invited).is_success
    assert sign_in(browser, issuer).json() == {"member": invited["id"]}
    assert browser.post("/v1/auth/logout").is_success
    # The same email on a different verified subject cannot inherit a team membership.
    fresh = sign_in(browser, issuer, sub="independent", given_name="mai@example.test").json()
    assert fresh["created"] and fresh["member"] != invited["id"]
    personal = browser.get("/v1/state").json()
    assert personal["room"]["id"] != owner["room"]
    assert "example.test" not in str(personal) and len(personal["members"]) == 1
    assert (
        browser.get("/v1/state", headers={"X-AngySync-Project": invited["id"]}).status_code == 403
    )
    joined = browser.post(
        "/v1/projects/join", json={"display": "New", "invite": invite(api, owner)}
    )
    assert joined.json()["role"] == "member" and "token" not in joined.text
    assert len(browser.get("/v1/projects").json()["projects"]) == 2


def test_signup_rolls_back_when_session_cannot_start(api, browser, issuer, monkeypatch):
    from fastapi import HTTPException

    from angysync import accounts

    def unavailable(*args):
        raise HTTPException(503, "Try again")

    (api.app.state.store.root / "google-signup.enabled").touch()
    with monkeypatch.context() as patch:
        patch.setattr(accounts, "begin_session", unavailable)
        assert sign_in(browser, issuer).status_code == 503
    with api.app.state.store.db() as db:
        for table in ("rooms", "members", "google_identities", "browser_sessions"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    assert sign_in(browser, issuer).json()["created"]


def test_origin_migration_keeps_memberships_and_isolates_browser_challenges(api, issuer):
    root = api.app.state.store.root
    primary = "https://new.test"
    path = configure(root, primary)
    (root / "google-signup.enabled").touch()
    config = dict(origin=primary, client_id=CLIENT, additional_origins=[WEB["Origin"]])
    path.write_text(json.dumps(config), encoding="utf8")
    with (
        device(api) as old,
        TestClient(api.app, base_url=primary, headers={**WEB, "Origin": primary}) as new,
    ):
        assert old.get(GOOGLE).json()["enabled"] and new.get(GOOGLE).json()["enabled"]
        assert not api.get(GOOGLE).json()["enabled"]
        assert new.post(GOOGLE + "/start", headers=WEB).status_code == 403
        proof = challenge(old, issuer)
        cookie = "__Host-angysync-google"
        new.cookies.set(cookie, old.cookies.get(cookie), domain="new.test")
        assert new.post(GOOGLE + "/login", json=proof).status_code == 403
        first = old.post(GOOGLE + "/login", json=proof).raise_for_status().json()
        assert new.get("/v1/auth/session").status_code == 401
        assert sign_in(new, issuer).raise_for_status().json()["member"] == first["member"]
        configure(root, primary)
        assert new.get(GOOGLE).json()["enabled"] and not old.get(GOOGLE).json()["enabled"]
        for bad in (WEB["Origin"], [None], ["https://*.test"], ["http://localhost"], [primary]):
            config["additional_origins"] = bad
            path.write_text(json.dumps(config), encoding="utf8")
            assert not new.get(GOOGLE).json()["enabled"]


def test_disabled_by_default_dynamic_config_and_origin(api, team):
    with device(api) as client:
        root = api.app.state.store.root
        assert client.get(GOOGLE).json() == {"enabled": False, "invite_only": True}
        assert client.post(GOOGLE + "/start").status_code == 404
        path = configure(root)
        assert client.get(GOOGLE).json()["enabled"]
        assert "accounts.google.com" not in client.get("/").headers["content-security-policy"]
        for headers in (
            {"Origin": "https://other.test"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Origin": ""},
            {"X-AngySync-Client": ""},
        ):
            assert client.post(GOOGLE + "/start", headers=headers).status_code == 403
        assert not api.get(GOOGLE).json()["enabled"]
        for origin in (
            "http://studio.test",
            "https://studio.test/path",
            "https://user@studio.test",
        ):
            configure(root, origin)
            assert not client.get(GOOGLE).json()["enabled"]
        for bad in ("{}", "not JSON", '{"client_id":"bad","origin":"https://studio.test"}'):
            path.write_text(bad, encoding="utf-8")
            assert not client.get(GOOGLE).json()["enabled"]
        assert enroll(api, team[0]).is_success and login(client).is_success


def test_invite_google_only_two_devices_and_password_fallback(api, browser, team, issuer):
    owner, guest, _ = team
    denied = sign_in(browser, issuer)
    assert denied.status_code == 403 and "invite" in denied.text
    assert browser.get("/v1/state").status_code == 401
    with api.app.state.store.db() as db:
        assert db.execute("SELECT count(*) FROM members").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM rooms").fetchone()[0] == 1
    job = start(api, guest, "Plan a field visit")
    assert link(browser, issuer, guest).json() == {
        "linked": True,
        "email_hint": "m•••@example.test",
    }
    result = sign_in(browser, issuer, iss="accounts.google.com")
    assert result.json() == {"member": guest["id"]}
    cookie = result.headers["set-cookie"].lower()
    assert all(k in cookie for k in ("__host-angysync=", "httponly", "secure", "samesite=strict"))
    assert guest["token"] not in result.text
    with device(api) as second:
        assert sign_in(second, issuer, email="new@example.test").is_success
        profile = browser.get("/v1/auth/session").json()
        assert profile["username"] is None and profile["devices"] == 2
        assert profile["google"] == {"email_hint": "n•••@example.test", "enabled": True}
        assert second.get("/v1/state").json()["jobs"][0]["id"] == job
        assert second.get("/v1/state").json()["role"] == "member"
        assert second.post("/v1/invites").status_code == 403
        assert "example.test" not in api.get("/v1/state", headers=auth(owner["token"])).text
        assert browser.post(GOOGLE + "/unlink", json={}).status_code == 409
        assert browser.post("/v1/auth/account", json=LOGIN).is_success
        assert browser.post(GOOGLE + "/unlink", json={"current": "wrong"}).status_code == 403
        assert second.get("/v1/state").is_success
        (api.app.state.store.root / "google.json").unlink()
        assert browser.post(GOOGLE + "/unlink", json={"current": PASS}).is_success
        assert second.get("/v1/state").status_code == 401
        assert browser.get("/v1/state").status_code == 401
        configure(api.app.state.store.root)
        assert sign_in(second, issuer).status_code == 403
        assert login(second).is_success and second.get("/v1/state").json()["me"] == guest["id"]


def test_link_from_existing_account_reconfirms_password_and_never_matches_email(
    api, browser, team, issuer
):
    owner, guest, _ = team
    assert enroll(api, owner).is_success
    assert login(browser).is_success
    for body in ({}, {"current": "wrong"}):
        assert browser.post(GOOGLE + "/link/start", json=body).status_code == 403
    proof = challenge(browser, issuer, current=PASS, session_link=True)
    assert browser.post(GOOGLE + "/link", json=proof).is_success
    assert link(browser, issuer, guest).status_code == 409
    assert link(browser, issuer, owner, current=PASS, claims={"sub": "other"}).status_code == 409
    project = browser.post("/v1/projects", json={"name": "Lab"}).json()
    assert browser.post("/v1/auth/logout").is_success
    assert sign_in(browser, issuer, sub="other").status_code == 403
    assert sign_in(browser, issuer).json()["member"] == owner["id"]
    assert browser.get("/v1/state", headers={"X-AngySync-Project": project["id"]}).is_success
    assert (
        browser.post(
            GOOGLE + "/link/start",
            headers={"X-AngySync-Project": project["id"]},
            json={"current": PASS},
        ).status_code
        == 400
    )
    with device(api) as second:
        assert login(second).is_success
        assert second.post("/v1/auth/logout-all").is_success
        assert browser.get("/v1/state").status_code == 401
    with api.app.state.store.db() as db:
        data = str(tuple(db.execute("SELECT * FROM google_identities").fetchone()))
        assert "google-test-123" not in data and "mai@example.test" not in data
        assert proof["credential"] not in data


def test_nonce_is_bound_to_browser_membership_purpose_and_expiry(api, browser, team, issuer):
    owner, guest, _ = team
    endpoint = GOOGLE + "/link"
    headers = auth(owner["token"])
    assert browser.post(endpoint + "/start", json={}).status_code == 401
    code = api.post("/v1/agent-links", headers=headers).json()["code"]
    grant = api.post("/v1/agent-pair", json={"code": code, "agent": "Codex"}).json()
    assert (
        browser.post(endpoint + "/start", headers=auth(grant["token"]), json={}).status_code == 403
    )
    proof = challenge(browser, issuer, owner)
    with device(api) as second:
        assert second.post(endpoint, headers=headers, json=proof).status_code == 403
    assert browser.post(endpoint, headers=auth(guest["token"]), json=proof).status_code == 403
    assert browser.post(GOOGLE + "/login", json=proof).status_code == 403
    assert browser.post(endpoint, headers=headers, json=proof).is_success
    assert browser.post(endpoint, headers=headers, json=proof).status_code == 403
    proof = challenge(browser, issuer)
    clock = api.app.state.store.clock()
    api.app.state.store.clock = lambda: clock + CHALLENGE_SECONDS + 1
    assert browser.post(GOOGLE + "/login", json=proof).status_code == 403
    proof = challenge(browser, issuer)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: browser.post(GOOGLE + "/login", json=proof), range(2)))
    assert sorted(r.status_code for r in results) == [200, 403]


def test_revocation_ends_google_access_and_a_new_invite_starts_fresh(api, browser, team, issuer):
    owner, guest, _ = team
    assert link(browser, issuer, guest).is_success
    assert sign_in(browser, issuer).is_success
    assert api.delete("/v1/members/" + guest["id"], headers=auth(owner["token"])).is_success
    assert browser.get("/v1/state").status_code == 401
    assert sign_in(browser, issuer).status_code == 403
    new = join(api, invite(api, owner), "Bee")
    assert new["id"] != guest["id"]
    assert link(browser, issuer, new).is_success
    assert sign_in(browser, issuer).json()["member"] == new["id"]


def test_signed_claims_and_identity_provider_failure(browser, team, issuer, monkeypatch):
    owner = team[0]
    for changes in (
        {"iss": "other"},
        {"sub": ""},
        {"aud": "other"},
        {"aud": [CLIENT, "other"]},
        {"azp": "other"},
        {"exp": 0},
        {"iat": int(time.time()) + 900},
        {"email_verified": False},
        {"nonce": "wrong"},
    ):
        result = link(browser, issuer, owner, claims=changes)
        assert result.status_code == 403 and "mai@example.test" not in result.text
    proof = challenge(browser, issuer, owner)
    header, body, signature = proof["credential"].split(".")
    signature = ("A" if signature[0] != "A" else "B") + signature[1:]
    proof["credential"] = ".".join((header, body, signature))
    assert (
        browser.post(GOOGLE + "/link", headers=auth(owner["token"]), json=proof).status_code == 403
    )
    assert (
        browser.get("/v1/auth/session", headers=auth(owner["token"])).json()["google"]["email_hint"]
        is None
    )

    def offline():
        raise httpx.ConnectError("offline")

    browser.app.state.google_keys = google_identity.GoogleKeys()
    monkeypatch.setattr(google_identity, "_fetch_keys", offline)
    assert link(browser, issuer, owner).status_code == 503
    assert enroll(browser, owner).is_success and login(browser).is_success


def test_password_database_upgrade_preserves_sessions_and_indexes(api, team):
    owner = team[0]
    assert enroll(api, owner).is_success
    store = api.app.state.store
    with device(api) as initial:
        assert login(initial).is_success
        with store.db(write=True) as db:
            db.execute("ALTER TABLE browser_sessions RENAME TO old_sessions")
            db.execute("""CREATE TABLE browser_sessions(
                digest TEXT PRIMARY KEY, member TEXT NOT NULL REFERENCES accounts(member) ON DELETE CASCADE,
                member_digest TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL)""")
            db.execute("INSERT INTO browser_sessions SELECT * FROM old_sessions")
            db.execute("DROP TABLE old_sessions")
            db.execute("CREATE INDEX sessions_by_member ON browser_sessions(member,created)")
            db.execute("CREATE INDEX sessions_expiry ON browser_sessions(expires)")
        for _ in range(2):
            upgraded = create_app(store.root, ADMIN)
            with TestClient(
                upgraded, base_url=WEB["Origin"], headers=WEB, cookies=initial.cookies
            ) as new:
                assert new.get("/v1/state").json()["me"] == owner["id"]
                with upgraded.state.store.db() as db:
                    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
                    assert (
                        db.execute("PRAGMA foreign_key_list(browser_sessions)").fetchone()["table"]
                        == "members"
                    )
                    indexes = {i["name"] for i in db.execute("PRAGMA index_list(browser_sessions)")}
                    assert {"sessions_by_member", "sessions_expiry"} <= indexes
