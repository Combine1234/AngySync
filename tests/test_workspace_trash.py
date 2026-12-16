"""Workspace trash is distinct from file trash and from account removal."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from conftest import ADMIN, auth, claim, invite, join, start, workspace
from fastapi.testclient import TestClient
from test_accounts import device, enroll, login
from test_files import publish, upload
from test_google_auth import configure, issuer, sign_in  # noqa: F401
from test_pairing import link, redeem
from test_projects import create

from angysync import workspace_trash
from angysync.server import create_app
from angysync.workspace_trash import RETENTION, sweep


def directory(api, actor):
    return api.get("/v1/projects", headers=auth(actor["token"])).raise_for_status().json()


def action(api, actor, target, verb, **body):
    return api.post(
        f"/v1/projects/{target['room']}/{verb}", headers=auth(actor["token"]), json=body
    )


def remove(api, actor, target):
    return action(api, actor, target, "delete", name=target["name"]).raise_for_status().json()


def attach(api, actor, owner, display):
    return (
        api.post(
            "/v1/projects/join",
            headers=auth(actor["token"]),
            json={"invite": invite(api, owner), "display": display},
        )
        .raise_for_status()
        .json()
    )


def test_exact_confirmation_owner_scope_and_permissions(api, team):
    owner, guest, _ = team
    other = workspace(api, "Other")
    # A member who owns their home workspace cannot delete somebody else's.
    attach(api, other, owner, "Teammate")
    for actor in (guest, other):
        assert action(api, actor, owner, "delete", name=owner["name"]).status_code == 403
    assert action(api, owner, other, "delete", name=other["name"]).status_code == 404
    assert action(api, owner, owner, "delete").status_code == 422
    for wrong in ("studio", "Studio ", "old"):
        assert action(api, owner, owner, "delete", name=wrong).status_code == 409
    assert action(api, owner, owner, "rename", name="Renamed").is_success
    assert action(api, owner, owner, "delete", name="Studio").status_code == 409
    owner["name"] = "Renamed"
    trash = remove(api, owner, owner)
    assert trash["expires"] - trash["deleted"] == RETENTION == 604800
    assert action(api, owner, owner, "delete", name="Renamed").status_code == 404
    assert action(api, owner, owner, "open").status_code == 404
    assert action(api, owner, owner, "rename", name="Other").status_code == 404
    for actor in (guest, other):
        assert directory(api, actor)["deleted"] == []
        assert action(api, actor, owner, "restore").status_code == 404
    assert directory(api, owner)["projects"] == []
    assert directory(api, owner)["deleted"][0]["name"] == "Renamed"


def test_stop_agents_cancel_grants_and_recover_history(api, team):
    owner, guest, other = team
    agent = redeem(api, link(api, guest)).raise_for_status().json()
    job = start(api, owner)
    claim(api, owner, job, ["work.py"])
    up = upload(api, guest, b"partial")
    saved = publish(api, owner, b"saved")
    code = invite(api, owner)
    pairing = link(api, other)
    assert action(api, agent, owner, "delete", name=owner["name"]).status_code == 403
    remove(api, owner, owner)
    for person in (owner, guest):
        headers = auth(person["token"])
        for path in ("state", "files", "uploads", "files/" + saved["id"]):
            res = api.get("/v1/" + path, headers=headers)
            assert res.status_code == 410 and "X-AngySync-Workspace-Removed" in res.headers
        assert api.post("/v1/agent-links", headers=headers).status_code == 410
    assert api.get("/v1/state", headers=auth(agent["token"])).status_code == 401
    sweep(api.app.state.store)
    assert not (api.app.state.store.objects / up["id"]).exists()
    assert action(api, owner, owner, "restore").json()["reinvite"] == []
    assert action(api, owner, owner, "restore").status_code == 404
    assert api.get("/v1/state", headers=auth(agent["token"])).status_code == 401
    assert redeem(api, pairing).status_code == 403
    assert api.post("/v1/join", json={"invite": code, "display": "Fresh"}).status_code == 403
    state = api.get("/v1/state", headers=auth(guest["token"])).json()
    assert state["jobs"] == state["leases"] == []
    assert len(state["members"]) == 3
    assert api.get("/v1/files/" + saved["id"], headers=auth(guest["token"])).content == b"saved"
    with api.app.state.store.db() as db:
        assert db.execute("SELECT ended FROM jobs WHERE id=?", (job,)).fetchone()[0]
        assert db.execute("SELECT count(*) FROM flow_events").fetchone()[0] > 0


@pytest.fixture
def hosted(tmp_path):
    (tmp_path / "hosted.enabled").touch()
    with TestClient(create_app(tmp_path, ADMIN)) as client:
        yield client


def test_quota_returns_immediately_and_recovery_skips_full_guests(hosted):
    api = hosted
    owner = workspace(api)
    guest = workspace(api, "Home", "Bee")
    guest_room = attach(api, guest, owner, "Bee")
    direct = join(api, invite(api, owner), "Cee")
    other = join(api, invite(api, owner), "Dee")
    create(api, owner, "Second")
    create(api, owner, "Third")
    remove(api, owner, owner)
    assert directory(api, owner)["slots"]["used"] == 2
    assert directory(api, guest)["slots"]["used"] == 1
    for person in (guest, direct):
        create(api, person, "A")
        create(api, person, "B")
    create(api, direct, "C")
    extra = create(api, owner, "Studio")
    assert action(api, owner, owner, "restore").status_code == 409
    assert len(directory(api, owner)["deleted"]) == 1
    remove(api, owner, extra)
    assert action(api, owner, owner, "restore").json()["reinvite"] == ["Bee", "Cee"]
    for person in (owner, guest, direct):
        assert directory(api, person)["slots"]["used"] == 3
    assert api.get("/v1/state", headers=auth(guest_room["token"])).status_code == 401
    assert api.get("/v1/state", headers=auth(direct["token"])).status_code == 410
    assert api.get("/v1/state", headers=auth(other["token"])).is_success
    slots = directory(api, guest)["projects"]
    remove(api, guest, slots[-1])
    new = attach(api, guest, owner, "Bee")
    assert new["id"] != guest_room["id"] and directory(api, guest)["slots"]["used"] == 3
    assert api.get("/v1/state", headers=auth(guest_room["token"])).status_code == 401


def test_recovery_name_conflict_and_last_slot_race(hosted):
    api = hosted
    owner = workspace(api)
    child = create(api, owner, "Specs")
    remove(api, owner, child)
    create(api, owner, "SPECS")
    assert action(api, owner, child, "restore").status_code == 409
    with ThreadPoolExecutor(2) as pool:
        one = pool.submit(action, api, owner, child, "restore", name="Restored")
        two = pool.submit(
            api.post, "/v1/projects", headers=auth(owner["token"]), json={"name": "New"}
        )
        statuses = [one.result().status_code, two.result().status_code]
    assert 409 in statuses and set(statuses) & {200, 201}
    assert directory(api, owner)["slots"]["used"] == 3


def test_expiry_preserves_account_and_siblings_retries_object_deletion(api, team, monkeypatch):
    owner, guest, _ = team
    store = api.app.state.store
    assert enroll(api, owner).is_success
    browser = device(api)
    assert login(browser).is_success
    sibling = create(api, owner, "Keep")
    another = create(api, guest, "Unrelated")
    saved = publish(api, sibling, b"unrelated")
    first = publish(api, owner, b"first")
    second = publish(api, guest, b"second", base=1)
    start(api, guest)
    assert api.post("/v1/messages", headers=auth(owner["token"]), json={"text": "Test"}).is_success
    with store.db(write=True) as db:
        db.execute(
            "INSERT INTO sources VALUES(?,?,?,?,?,?)",
            (owner["room"], "example/repo", "main", "a" * 40, 42, owner["id"]),
        )
        db.execute("INSERT INTO prompt_settings VALUES(?,?,?)", (owner["id"], 1, 42))
    deadline = remove(api, owner, owner)["expires"]
    store.clock = lambda: deadline - 0.1
    sweep(store)
    assert action(api, owner, owner, "restore").is_success
    deadline = remove(api, owner, owner)["expires"]
    store.clock = lambda: deadline
    assert not directory(api, owner)["deleted"]
    assert action(api, owner, owner, "restore").status_code == 404
    path = store.objects / second["id"]
    unlink = Path.unlink

    def locked(self, **kwargs):
        if self == path:
            raise PermissionError()
        return unlink(self, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", locked)
        sweep(store)
        assert path.exists()
        assert not (store.objects / first["id"]).exists()
        with store.db() as db:
            assert db.execute("SELECT id FROM discarded_objects").fetchone()[0] == second["id"]
    # Startup catches up on deferred unlinks, even across a restart.
    with TestClient(create_app(store.root, ADMIN)) as again:
        assert not path.exists()
        assert (store.objects / saved["id"]).read_bytes() == b"unrelated"
        assert [p["room"] for p in directory(again, owner)["projects"]] == [sibling["room"]]
        assert [p["room"] for p in directory(again, guest)["projects"]] == [another["room"]]
        assert login(device(again)).is_success
        assert again.get("/v1/state", headers=auth(owner["token"])).status_code == 410
        assert action(again, owner, owner, "restore").status_code == 404
        assert action(again, owner, sibling, "open").json()["token"] == sibling["token"]
        assert create(again, owner, "Studio")["display"] == owner["display"]
        with store.db() as db:
            for table in (
                "rooms",
                "members",
                "jobs",
                "flow_events",
                "files",
                "messages",
                "sources",
            ):
                column = "id" if table == "rooms" else "room"
                assert not db.execute(
                    f"SELECT 1 FROM {table} WHERE {column}=?", (owner["room"],)
                ).fetchone()
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert store.storage_root(db, sibling["room"]) == store.storage_root(
                db, another["room"]
            )


def test_startup_purges_expired_linked_room_without_affecting_owner(api):
    owner = workspace(api)
    child = create(api, owner, "Disposable")
    new = create(api, child, "Nested")
    member = workspace(api, "Elsewhere")
    guest = attach(api, member, child, "Pim")
    remove(api, owner, child)
    store = api.app.state.store
    with store.db(write=True) as db:
        db.execute("UPDATE workspace_trash SET expires=0")
    with TestClient(create_app(store.root, ADMIN)) as again:
        assert directory(again, owner)["deleted"] == []
        assert directory(again, child)["projects"][0]["room"] == new["room"]
        assert len(directory(again, member)["projects"]) == 1
        with store.db() as db:
            assert not db.execute("SELECT 1 FROM members WHERE id=?", (guest["id"],)).fetchone()
            assert not db.execute("SELECT 1 FROM rooms WHERE id=?", (child["room"],)).fetchone()
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_google_account_can_return_after_expiry_and_create_again(hosted, issuer):  # noqa: F811
    store = hosted.app.state.store
    configure(store.root)
    (store.root / "google-signup.enabled").touch()
    first = device(hosted)
    original = sign_in(first, issuer).raise_for_status().json()["member"]
    home = first.get("/v1/state").json()["room"]
    path = "/v1/projects/" + home["id"]
    first.post(path + "/delete", json={"name": home["name"]}).raise_for_status()
    second = device(hosted)
    assert sign_in(second, issuer).json() == {"member": original}
    assert second.get("/v1/projects").json()["slots"]["used"] == 0
    assert second.get("/v1/state").status_code == 410
    second.post(path + "/restore").raise_for_status()
    assert first.get("/v1/state").json()["room"] == home
    second.post(path + "/delete", json={"name": home["name"]}).raise_for_status()
    with store.db(write=True) as db:
        db.execute("UPDATE workspace_trash SET expires=0")
    sweep(store)
    third = device(hosted)
    assert sign_in(third, issuer).json() == {"member": original}
    status = third.get("/v1/projects").json()
    assert status["projects"] == status["deleted"] == []
    assert status["slots"]["used"] == 0
    assert third.post(path + "/restore").status_code == 404
    next_room = third.post("/v1/projects", json={"name": "Fresh start"}).raise_for_status().json()
    scope = {"X-AngySync-Project": next_room["id"], "X-AngySync-Member": original}
    assert third.get("/v1/state", headers=scope).json()["room"]["name"] == "Fresh start"


def test_running_provider_sweeps_expired_rooms_without_traffic(tmp_path, monkeypatch):
    app = create_app(tmp_path, ADMIN)
    store = app.state.store
    purged = Event()
    monkeypatch.setattr(workspace_trash, "SWEEP_SECONDS", 0.05)
    original = workspace_trash.sweep

    def observed(current):
        original(current)
        if target and not target.exists():
            purged.set()

    target = None
    monkeypatch.setattr(workspace_trash, "sweep", observed)
    with TestClient(app) as client:
        room = workspace(client)
        target = store.objects / publish(client, room, b"document")["id"]
        assert target.exists()
        expiry = remove(client, room, room)["expires"]
        store.clock = lambda: expiry
        assert purged.wait(timeout=5)
        with store.db() as db:
            assert not db.execute("SELECT 1 FROM rooms WHERE id=?", (room["room"],)).fetchone()
            assert not db.execute("SELECT 1 FROM discarded_objects").fetchone()
