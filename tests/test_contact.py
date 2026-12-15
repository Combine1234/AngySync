import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import ADMIN, auth
from fastapi.testclient import TestClient
from test_community import WEB, provider
from test_pairing import link, redeem

from angysync.server import create_app

CONTACT = "/v1/contact"
INBOX = CONTACT + "/inbox"
FORM = {
    "name": "ตัวอย่าง",
    "organization": "A team",
    "email": "team+demo@example.org",
    "topic": "sponsor",
    "message": "อยากสนับสนุนพื้นที่เก็บไฟล์\nและค่าเซิร์ฟเวอร์",
    "consent": True,
    "receipt": "d" * 32,
}


@pytest.fixture
def contacts(tmp_path):
    users = provider(tmp_path)
    (tmp_path / "community.json").write_text(json.dumps({"contact_owner": users[0]["id"]}))
    with TestClient(create_app(tmp_path, ADMIN), base_url="https://survey.test") as api:
        yield api, *users


def test_opt_in_only(api):
    assert not api.get(CONTACT).json()["open"]
    assert api.post(CONTACT, json=FORM, headers=WEB).status_code == 404
    assert api.get("/sponsor/").status_code == 200


def test_public_submit_private_contact_management(contacts, tmp_path):
    api, owner, guest, other = contacts
    assert api.get(CONTACT).json() == {"open": True}

    def send(_):
        return api.post(CONTACT, json=FORM, headers=WEB).raise_for_status().json()

    with ThreadPoolExecutor(3) as pool:
        drafts = list(pool.map(send, range(3)))
    assert drafts[0] == drafts[1] == drafts[2]
    assert set(drafts[0]) == {"reference"}
    ref = INBOX + "/" + drafts[0]["reference"]
    assert api.get(INBOX).status_code == 401
    assert api.get(ref).status_code in (404, 405)
    paired = redeem(api, link(api, owner)).json()
    for user in [guest, other, paired]:
        header = auth(user["token"])
        assert api.get(INBOX, headers=header).status_code == 403
        assert api.post(ref, json={"closed": True}, headers=header).status_code == 403
        assert api.delete(ref, headers=header).status_code == 403
    header = auth(owner["token"])
    with TestClient(create_app(tmp_path, ADMIN)) as again:
        inbox = again.get(INBOX, headers=header).json()
        assert inbox["open"] == 1 and inbox["items"][0]["message"] == FORM["message"]
        assert "receipt" not in inbox["items"][0]
        assert again.post(ref, headers=header, json={"closed": True}).is_success
        assert again.get(INBOX, headers=header).json() == {"open": 0, "closed": 1, "items": []}
        assert (
            again.get(INBOX + "?closed=true", headers=header).json()["items"][0]["email"]
            == FORM["email"]
        )
        assert again.post(ref, headers=header, json={"closed": False}).is_success
        assert again.delete(ref, headers=header).is_success
        assert again.get(INBOX, headers=header).json()["open"] == 0


def test_contact_validation_and_rate_limit(contacts):
    api, owner, *_ = contacts
    for extra in [
        {"consent": 1},
        {"consent": False},
        {"email": "a@b.co?subject=hi"},
        {"email": "a@b.test\r\nBcc:test@bad.test"},
        {"message": " " * 20},
        {"message": "join_" + "x" * 43},
        {"topic": "unsupported"},
        {"token": "no-credentials"},
    ]:
        r = api.post(CONTACT, headers=WEB, json={**FORM, **extra})
        assert r.status_code == 422 and FORM["email"] not in r.text
    assert api.post(CONTACT, json=FORM).status_code == 403
    for i in range(10):
        assert api.post(CONTACT, headers=WEB, json={**FORM, "receipt": f"{i:032x}"}).is_success
    assert api.post(CONTACT, headers=WEB, json=FORM).status_code == 429
    assert api.get(INBOX, headers=auth(owner["token"])).json()["open"] == 10
