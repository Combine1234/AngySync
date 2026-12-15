import hashlib
import io
import json

import pytest
from conftest import auth, claim, start, workspace
from PIL import Image
from test_exchanges import get
from test_files import publish
from test_pairing import link, redeem

from angysync import repository

HEAD = "a" * 40
REPO = "Example/demo"
SOURCE = "https://api.github.com/repos/" + REPO
LINK = {"repo": "https://github.com/" + REPO + ".git"}
FILE = {"path": "readme.md", "head": HEAD}
DATA = "พร้อมใช้งาน\n".encode()
BLOB = hashlib.sha1(
    b"blob " + str(len(DATA)).encode() + b"\0" + DATA, usedforsecurity=False
).hexdigest()


def post(api, user, path, /, **data):
    return api.post("/v1" + path, json=data, headers=auth(user["token"]))


def image_bytes():
    data = io.BytesIO()
    Image.new("RGB", (720, 360), "teal").save(data, "PNG")
    return data.getvalue()


@pytest.fixture
def github(monkeypatch):
    def read(url, limit, *, raw=False):
        if raw:
            assert url == f"https://raw.githubusercontent.com/{REPO}/{HEAD}/readme.md"
            assert limit == len(DATA)
            return DATA
        reply = {
            SOURCE: {"default_branch": "main"},
            SOURCE + "/commits?per_page=1&sha=main": [
                {"sha": HEAD, "commit": {"tree": {"sha": "f" * 40}}}
            ],
            SOURCE + "/git/trees/" + "f" * 40 + "?recursive=1": {
                "tree": [
                    {"type": "tree", "path": "lib"},
                    {"type": "blob", "mode": "120000", "path": "link"},
                    {"type": "commit", "mode": "160000", "path": "submodule"},
                    {"type": "blob", "mode": "100644", "path": "../outside"},
                    {
                        "type": "blob",
                        "mode": "100644",
                        "path": "readme.md",
                        "size": len(DATA),
                        "sha": BLOB,
                    },
                ]
            },
        }[url]
        return json.dumps(reply).encode()

    monkeypatch.setattr(repository, "_read", read)
    return read


def test_import_edit_handoff_and_unlink_are_isolated(github, api, team):
    owner, guest, _ = team
    another = workspace(api, "Another")
    assert post(api, guest, "/repository", **LINK).status_code == 403
    data = post(api, owner, "/repository", **LINK).raise_for_status().json()["repository"]
    assert (data["repo"], data["branch"], data["head"], data["files"]) == (REPO, "main", HEAD, 1)
    assert get(api, another, "/repository")["repository"] is None
    assert post(api, another, "/repository/import", **FILE).status_code == 409
    assert (
        post(api, guest, "/repository/import", head="b" * 40, path=FILE["path"]).status_code == 409
    )
    assert post(api, guest, "/repository/import", head=HEAD, path="untracked").status_code == 404
    path = "/repository/tree"
    assert get(api, guest, path)["files"][0]["base"] == 0
    version = post(api, guest, "/repository/import", **FILE).raise_for_status().json()
    assert version["revision"] == HEAD and version["version"] == 1
    assert get(api, owner, path)["files"][0]["imported"]
    assert post(api, guest, "/repository/import", **FILE).status_code == 409
    view = "/studio/text/" + version["id"]
    assert api.get("/v1" + view, headers=auth(another["token"])).status_code == 404
    assert get(api, owner, view)["text"] == DATA.decode()
    change = {"path": FILE["path"], "text": "new version", "base": 1}
    updated = post(api, owner, "/studio/save", **change).raise_for_status().json()
    assert updated["revision"] == HEAD and updated["version"] == 2
    detail = get(api, guest, "/studio/version/" + updated["id"])
    assert detail["source"] == {"repo": REPO, "head": HEAD, "version": 1}
    assert detail["latest"]["id"] == updated["id"]
    assert get(api, guest, "/studio/files", q="READme")["files"][0]["version"] == 2
    assert not get(api, guest, "/studio/files", q="unrelated")["files"]
    assert get(api, guest, "/studio/text/" + updated["id"])["text"] == "new version"
    assert not get(api, owner, path)["files"][0]["imported"]
    assert post(api, guest, "/studio/save", **change).status_code == 409
    assert get(api, guest, view)["text"] == DATA.decode()
    assert api.delete(
        "/v1/repository", headers=auth(owner["token"]), params={"head": HEAD}
    ).is_success
    assert get(api, guest, "/repository")["repository"] is None
    assert get(api, guest, view)["text"] == DATA.decode()


def test_trash_hides_all_studio_reads_until_restore_and_purge_frees_space(github, api, team):
    owner, guest, _ = team
    post(api, owner, "/repository", **LINK).raise_for_status()
    file = post(api, owner, "/repository/import", **FILE).raise_for_status().json()
    uid = file["id"]
    url = "/files/" + uid + "/trash"
    batch = post(api, owner, url).raise_for_status().json()["id"]
    for endpoint in ("text", "version", "preview"):
        assert (
            api.get("/v1/studio/" + endpoint + "/" + uid, headers=auth(guest["token"])).status_code
            == 404
        )
    assert not get(api, guest, "/studio/files")["files"]
    assert not get(api, guest, "/repository/tree")["files"][0]["file_id"]
    assert not any(e["file_id"] == uid for e in get(api, guest, "/flow")["events"])
    assert get(api, guest, "/files")["storage"]["used"] == len(DATA)
    post(api, owner, "/trash/" + batch + "/restore").raise_for_status()
    assert get(api, guest, "/studio/text/" + uid)["text"] == DATA.decode()
    assert get(api, guest, "/repository/tree")["files"][0]["imported"]
    assert any(e["file_id"] == uid for e in get(api, guest, "/flow")["events"])
    batch = post(api, owner, url).raise_for_status().json()["id"]
    api.delete("/v1/trash/" + batch, headers=auth(owner["token"])).raise_for_status()
    assert not get(api, guest, "/files")["storage"]["used"]
    changes = get(api, guest, "/flow", kind="storage")["events"]
    assert [event["label"] for event in changes] == [
        "Permanently deleted versions",
        "Moved to Trash",
        "Restored versions",
        "Moved to Trash",
    ]
    assert not any(e["file_id"] or e["path"] for e in changes)
    assert not get(api, guest, "/studio/files")["files"]


def test_no_untrusted_hosts_or_git_paths_and_no_unverified_content(github, api, team, monkeypatch):
    owner = team[0]
    for address in [
        "file:///etc",
        "https://github.com.evil.example/u/r",
        "https://token@github.com/u/r",
        "https://localhost/repo",
        "https://github.com/A/b?x=y",
        "a/b/../c",
        "https://github.com/u/.git",
    ]:
        assert post(api, owner, "/repository", repo=address).status_code == 422
    for branch in ["-b", "../b", "x?query", "a\\b"]:
        assert post(api, owner, "/repository", branch=branch, **LINK).status_code == 422
    assert post(api, owner, "/repository", **LINK).is_success
    monkeypatch.setattr(repository, "_read", lambda *_a, **_k: b"tampered")
    assert post(api, owner, "/repository/import", **FILE).status_code == 502
    assert not get(api, owner, "/files")["files"]
    assert get(api, owner, "/flow", kind="git")["events"][0]["status"] == "failed"


def test_text_jobs_versions_reservations_and_quota(api, team):
    a, b, _ = team
    text = "name,hours\r\nPim,5\r\n"
    path = "reports/time.csv"
    version = post(api, a, "/studio/save", path=path, text=text, base=0).raise_for_status().json()
    assert post(api, b, "/studio/save", path="../bad", text="x", base=0).status_code == 422
    assert post(api, b, "/studio/save", path="bad", text="x\0", base=0).status_code == 422
    assert post(api, b, "/studio/save", path=path, text="new", base=0).status_code == 409
    json_path = "reports/time.json"
    job = start(api, b)
    assert claim(api, b, job, [json_path])["ok"]
    args = {"path": json_path, "operation": "csv-json", "source": version["id"]}
    assert post(api, a, "/studio/process", **args).status_code == 409
    converted = post(api, b, "/studio/process", **args, job=job).raise_for_status().json()
    assert json.loads(get(api, a, "/studio/text/" + converted["id"])["text"]) == [
        {"name": "Pim", "hours": "5"}
    ]
    assert get(api, b, "/flow", job=job)["events"][0]["file_id"] == converted["id"]
    assert (
        post(
            api, b, "/studio/process", source=version["id"], path=path, operation="normalize"
        ).status_code
        == 409
    )
    api.app.state.store.quota = len(text.encode()) + converted["size"]
    assert post(api, a, "/studio/save", path="more", text="x", base=0).status_code == 413
    assert (
        post(
            api,
            b,
            "/studio/process",
            source=converted["id"],
            path="another.json",
            operation="format-json",
        ).status_code
        == 413
    )
    assert get(api, b, "/flow")["events"][0]["status"] == "failed"
    assert len(list(api.app.state.store.objects.iterdir())) == 2


def test_generated_image_real_preview_and_transformation(api, team):
    owner, guest, _ = team
    other = workspace(api, "Another")
    pair = redeem(api, link(api, owner)).json()

    def send(uid, name, data):
        return api.post(
            "/v1/jobs/" + uid + "/outputs",
            headers={**auth(pair["token"]), "Content-Type": "application/octet-stream"},
            params={"name": name},
            content=data,
        )

    valid = image_bytes()
    assert send(start(api, guest), "x.png", valid).status_code == 403
    assert send(pair["id"], "../x.png", valid).status_code == 422
    assert send(pair["id"], "x.png", b"not a picture").status_code == 422
    shared = send(pair["id"], "x.png", valid).raise_for_status().json()
    assert shared["path"].startswith("outputs/task-")
    assert send(pair["id"], "x.png", valid).status_code == 409
    url = "/v1/studio/preview/" + shared["id"]
    for stranger in [other, pair]:
        assert api.get(url, headers=auth(stranger["token"])).status_code in [403, 404]
    preview = api.get(url, headers=auth(guest["token"])).raise_for_status()
    assert preview.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(preview.content)).size == (640, 320)
    transformed = (
        post(
            api, guest, "/studio/process", source=shared["id"], operation="webp", path="final.webp"
        )
        .raise_for_status()
        .json()
    )
    assert Image.open(api.app.state.store.objects / transformed["id"]).format == "WEBP"
    assert len(get(api, owner, "/files")["files"]) == 2
    assert (
        get(api, owner, "/flow", job=pair["id"], kind="image")["events"][0]["file_id"]
        == shared["id"]
    )
    assert get(api, guest, "/state")["storage"]["used"] == len(valid) + transformed["size"]


def test_no_processing_other_rooms_data(api, team):
    file = publish(api, team[0], b"secret")
    assert (
        post(
            api,
            workspace(api, "No access"),
            "/studio/process",
            source=file["id"],
            operation="normalize",
            path="out.txt",
        ).status_code
        == 404
    )
