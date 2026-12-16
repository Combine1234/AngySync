from concurrent.futures import ThreadPoolExecutor

from conftest import auth, claim, invite, join, start, workspace
from fastapi.testclient import TestClient
from test_files import publish

from angysync.server import create_app


def create(api, user, name):
    response = api.post("/v1/projects", json={"name": name}, headers=auth(user["token"]))
    assert response.status_code == 201, response.text
    return response.json()


def projects(api, user):
    response = api.get("/v1/projects", headers=auth(user["token"]))
    assert response.status_code == 200
    return response.json()["projects"]


def test_projects_are_private_and_persistent(api, team):
    owner, guest, other = team
    project = create(api, guest, "  ระบบจอง  ")
    assert project["role"] == "owner" and project["name"] == "ระบบจอง"
    assert project["display"] == guest["display"]
    assert [p["room"] for p in projects(api, guest)] == [guest["room"], project["room"]]
    assert len(projects(api, owner)) == len(projects(api, other)) == 1
    assert len(projects(api, project)) == 1
    assert all("token" not in item for item in projects(api, guest))
    url = f"/v1/projects/{project['room']}/open"
    for stranger in [owner, other]:
        assert api.post(url, headers=auth(stranger["token"])).status_code == 404
    assert api.post("/v1/projects", json={"name": "x"}).status_code == 401
    assert (
        api.post("/v1/projects", json={"name": " "}, headers=auth(guest["token"])).status_code
        == 422
    )
    assert (
        api.post("/v1/projects", json={"name": "ระบบจอง"}, headers=auth(guest["token"])).status_code
        == 409
    )
    store = api.app.state.store
    with TestClient(create_app(store.root, "test")) as restarted:
        assert restarted.post(url, headers=auth(guest["token"])).json()["token"] == project["token"]
    with store.db() as db:
        assert project["token"] not in "".join(db.iterdump())


def test_rename_preserves_home_members_invites_files_and_work(api, team):
    owner, guest, _ = team
    room = owner["room"]
    url = f"/v1/projects/{room}/rename"
    code = invite(api, owner)
    job = start(api, guest, "Review")
    publish(api, owner, b"keep this version")
    headers = auth(owner["token"])
    files = api.get("/v1/files", headers=headers).json()["files"]
    assert api.post(url, json={"name": "Other"}).status_code == 401
    assert api.post(url, json={"name": "Other"}, headers=auth(guest["token"])).status_code == 403
    for invalid in ("   ", "a\nb", "x" * 65, "pair_" + "x" * 43):
        assert api.post(url, json={"name": invalid}, headers=headers).status_code == 422
    before = projects(api, owner)[0]["name"]
    result = api.post(url, json={"name": "  ห้องทดลอง  ", "previous": before}, headers=headers)
    assert result.json() == {"room": room, "name": "ห้องทดลอง"}
    stale = api.post(url, json={"name": "Outdated", "previous": before}, headers=headers)
    assert stale.status_code == 409
    assert api.get("/v1/files", headers=headers).json()["files"] == files
    assert join(api, code, "New teammate")["room"] == room
    with TestClient(create_app(api.app.state.store.root, "test")) as restarted:
        state = restarted.get("/v1/state", headers=auth(guest["token"])).json()
        assert state["room"] == {"id": room, "name": "ห้องทดลอง"}
        assert state["jobs"][0]["id"] == job
        assert projects(restarted, owner)[0]["name"] == "ห้องทดลอง"


def test_rename_uses_target_role_and_account_directory(api, team):
    owner, guest, _ = team
    project = create(api, guest, "Build")
    url = f"/v1/projects/{project['room']}/rename"
    assert api.post(url, headers=auth(owner["token"]), json={"name": "Other"}).status_code == 404
    headers = auth(guest["token"])
    create(api, guest, "Lab")
    fullwidth = "\uff2c\uff21\uff22"
    assert api.post(url, headers=headers, json={"name": fullwidth}).status_code == 409
    for name in ("BUILD", "BUILD", "Release"):
        assert api.post(url, headers=headers, json={"name": name}).json()["name"] == name
    assert projects(api, project)[0]["name"] == "Release"
    assert projects(api, guest)[0]["name"] == projects(api, owner)[0]["name"]
    assert len(projects(api, guest)) == 3


def test_project_join_revoke_and_rejoin(api, team):
    owner, guest, other = team
    project = create(api, owner, "New")
    code = invite(api, project)

    def redeem(user, display):
        return api.post(
            "/v1/projects/join",
            json={"invite": code, "display": display},
            headers=auth(user["token"]),
        )

    assert redeem(owner, "Different").status_code == 409
    assert redeem(guest, owner["display"]).status_code == 409
    member = redeem(guest, "Guest").json()
    assert member["role"] == "member" and member["room"] == project["room"]
    assert redeem(other, "Other").status_code == 403
    assert api.post("/v1/invites", headers=auth(member["token"])).status_code == 403
    assert len(projects(api, guest)) == 2
    assert api.delete("/v1/members/" + member["id"], headers=auth(project["token"])).is_success
    assert len(projects(api, guest)) == 1
    assert api.get("/v1/state", headers=auth(member["token"])).status_code == 401
    code = invite(api, project)
    replacement = redeem(guest, "Guest").json()
    assert replacement["token"] != member["token"]
    assert api.get("/v1/state", headers=auth(member["token"])).status_code == 401


def test_invite_is_atomic_even_across_flows(api, team):
    owner, guest, other = team
    project = create(api, owner, "New")
    code = invite(api, project)
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda user: (
                    api.post(
                        "/v1/projects/join",
                        headers=auth(user["token"]),
                        json={"invite": code, "display": user["display"]},
                    ).status_code
                ),
                [guest, other],
            )
        )
    assert sorted(results) == [201, 403]
    assert api.post("/v1/join", json={"invite": code, "display": "late"}).status_code == 403


def test_project_boundaries_and_shared_budget(api, team):
    owner, guest, _ = team
    api.app.state.store.quota = 8
    project = create(api, guest, "New")
    sibling = create(api, project, "Sibling")
    original = publish(api, owner, b"data")
    publish(api, project, b"abc")
    assert api.get("/v1/files/" + original["id"], headers=auth(project["token"])).status_code == 404
    assert api.get("/v1/files", headers=auth(sibling["token"])).json()["files"] == []
    for user in [sibling, owner, project]:
        response = api.post(
            "/v1/uploads",
            headers=auth(user["token"]),
            json={"path": "a", "size": 2, "sha256": "0" * 64},
        )
        assert response.status_code == 413
    independent = workspace(api, "Unrelated")
    publish(api, independent, b"12345678")
    for user in [owner, project]:
        job = start(api, user)
        assert claim(api, user, job, ["same.py"])["ok"]
    api.post("/v1/messages", headers=auth(project["token"]), json={"text": "private"})
    assert api.get("/v1/messages", headers=auth(guest["token"])).json()["messages"] == []
    assert join(api, invite(api, project), "External")["room"] == project["room"]
