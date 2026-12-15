"""An optional survey never needs a workspace login or a copy of the team's work."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import ADMIN, auth, invite, join, workspace
from fastapi.testclient import TestClient
from test_pairing import link, redeem

from angysync import community
from angysync.server import create_app
from angysync.store import digest

WEB = {"X-AngySync-Client": "web", "Origin": "https://survey.test"}
ANSWERS = {
    "receipt": "7" * 32,
    "hosting": "selected",
    "handoff": "live",
    "storage": "large",
    "priorities": ["restore", "permissions", "assets"],
}
ENDPOINT = "/v1/community/survey"
RESULTS = "/v1/community/results"


def provider(root):
    with TestClient(create_app(root, ADMIN)) as api:
        owner = workspace(api)
        guest = join(api, invite(api, owner), "Beam")
        other = workspace(api, "Private", "Nira")
    (root / "community.json").write_text(
        json.dumps({"survey_owner": owner["id"]}), encoding="utf-8"
    )
    return owner, guest, other


@pytest.fixture
def survey(tmp_path):
    identities = provider(tmp_path)
    with TestClient(create_app(tmp_path, ADMIN), base_url="https://survey.test") as api:
        yield api, *identities


def test_community_defaults_and_logo(api):
    settings = api.get("/v1/community").json()
    assert settings == {"survey": False, "donation_url": None}
    assert api.post(ENDPOINT, headers=WEB, json=ANSWERS).status_code == 404
    assert api.get("/community.json").status_code == 404
    assert api.get("/robotarn.png").content.startswith(b"\x89PNG\r\n\x1a\n")
    assert "surveyForm" in api.get("/survey/").text
    assert api.get("/survey/questions.js").status_code == 200
    with api.app.state.store.db() as db:
        assert not db.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'survey_%'"
        ).fetchall()


@pytest.mark.parametrize(
    "handle", ["https://other.invalid", "../other", "abc?redirect=1", True, ""]
)
def test_bad_configuration_never_provides_a_payment_target(tmp_path, handle):
    (tmp_path / "community.json").write_text(
        json.dumps({"ko_fi": handle, "survey_owner": "0" * 24})
    )
    with TestClient(create_app(tmp_path, ADMIN)) as api:
        assert api.get("/v1/community").json() == {"survey": False, "donation_url": None}


def test_optional_support_is_a_link_only(tmp_path):
    (tmp_path / "community.json").write_text(json.dumps({"ko_fi": "demo_host"}))
    with TestClient(create_app(tmp_path, ADMIN)) as api:
        assert api.get("/v1/community").json() == {
            "survey": False,
            "donation_url": "https://ko-fi.com/demo_host",
        }
        assert api.post("/v1/community/donate", json={}).status_code in (404, 405)


def test_only_designated_owner_sees_totals_across_restart(survey, tmp_path):
    api, owner, guest, other = survey
    assert api.get("/v1/community").json() == {"survey": True, "donation_url": None}
    assert api.get("/community.json").status_code == 404
    assert api.get(RESULTS).status_code == 401
    assert api.get(RESULTS, headers=auth(owner["token"])).json()["total"] == 0
    assert api.post(ENDPOINT, headers=WEB, json=ANSWERS).json() == {"accepted": True}
    second = {**ANSWERS, "receipt": "8" * 32, "hosting": "self", "priorities": ["restore"]}
    assert api.post(ENDPOINT, headers=WEB, json=second).is_success
    project = api.post("/v1/projects", headers=auth(guest["token"]), json={"name": "New"}).json()
    for outsider in [guest, other, project]:
        assert api.get(RESULTS, headers=auth(outsider["token"])).status_code == 403
    result = api.get(RESULTS, headers=auth(owner["token"])).json()
    assert result == {
        "total": 2,
        "counts": {
            "hosting": {"selected": 1, "self": 1},
            "handoff": {"live": 2},
            "storage": {"large": 2},
            "priorities": {"restore": 2, "permissions": 1, "assets": 1},
        },
    }
    with api.app.state.store.db() as db:
        assert {r["name"] for r in db.execute("PRAGMA table_info(survey_receipts)")} == {
            "digest",
            "expires",
        }
        assert {r["name"] for r in db.execute("PRAGMA table_info(survey_counts)")} == {
            "question",
            "choice",
            "total",
        }
        hashes = {r[0] for r in db.execute("SELECT digest FROM survey_receipts")}
        assert hashes == {digest(ANSWERS["receipt"]), digest(second["receipt"])}
    with TestClient(create_app(tmp_path, ADMIN)) as again:
        assert again.get(RESULTS, headers=auth(owner["token"])).json() == result


def test_member_browser_is_scoped_to_home_for_results(survey):
    api, owner, _, _ = survey
    login = {"username": "mai", "password": "example password for testing"}
    assert api.post("/v1/auth/account", headers=auth(owner["token"]), json=login).is_success
    assert api.post("/v1/auth/login", headers=WEB, json=login).is_success
    assert api.get(RESULTS, headers=WEB).is_success
    project = api.post("/v1/projects", headers=WEB, json={"name": "Another"}).json()
    assert api.get(RESULTS, headers={**WEB, "X-AngySync-Project": project["id"]}).status_code == 403


def test_paired_owner_agent_cannot_read_survey_results(survey):
    api, owner, *_ = survey
    paired = redeem(api, link(api, owner)).raise_for_status().json()
    assert api.get(RESULTS, headers=auth(paired["token"])).status_code == 403


def test_rejects_foreign_origins_and_unstructured_answers(survey):
    api, owner, *_ = survey
    for headers in [
        {},
        {**WEB, "Origin": "https://different.test"},
        {**WEB, "Sec-Fetch-Site": "cross-site"},
    ]:
        assert api.post(ENDPOINT, headers=headers, json=ANSWERS).status_code == 403
    for invalid in [
        {"email": "private@example.test"},
        {"receipt": "not-a-receipt"},
        {"handoff": "another"},
        {"hosting": "other"},
        {"storage": "huge"},
        {"priorities": []},
        {"priorities": ["assets", "assets"]},
        {"priorities": ["none", "agents"]},
        {"priorities": ["budget", "agents", "assets", "export"]},
    ]:
        response = api.post(ENDPOINT, headers=WEB, json={**ANSWERS, **invalid})
        assert response.status_code == 422
        assert "private@example.test" not in response.text
    assert api.get(RESULTS, headers=auth(owner["token"])).json()["total"] == 0


def test_concurrent_retries_and_limits(survey, monkeypatch):
    api, owner, *_ = survey
    store = api.app.state.store
    monkeypatch.setattr(community, "MINUTE_LIMIT", 1)
    now = int(store.clock())
    store.clock = lambda: now

    def vote():
        return api.post(ENDPOINT, headers=WEB, json=ANSWERS).json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: vote(), range(4))) == [{"accepted": True}] * 4
    assert api.get(RESULTS, headers=auth(owner["token"])).json()["total"] == 1
    new_answer = {**ANSWERS, "receipt": "b" * 32}
    assert api.post(ENDPOINT, headers=WEB, json=new_answer).status_code == 429
    now += 61
    assert api.post(ENDPOINT, headers=WEB, json=new_answer).is_success
    assert api.get(RESULTS, headers=auth(owner["token"])).json()["total"] == 2
    now += community.RECEIPT_TTL
    assert vote() == {"accepted": True}
    with store.db() as db:
        assert db.execute("SELECT COUNT(*) FROM survey_receipts").fetchone()[0] == 1
