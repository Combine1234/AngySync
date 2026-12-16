"""Exercise projects and explicit file merges against a real server in Chromium."""

import os
import secrets

import httpx
import pytest
from conftest import auth, invite, join
from test_files import append, commit, upload
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")


def publish(api, user, data, path, base=0):
    uid = upload(api, user, data, path, base)["id"]
    append(api, user, uid, data).raise_for_status()
    commit(api, user, uid).raise_for_status()


def test_rename_workspace_updates_other_open_devices(live):  # noqa: F811
    url, env = live
    with httpx.Client(base_url=url, trust_env=False) as api, pw.sync_playwright() as p:
        owner = api.post(
            "/v1/workspaces",
            json={"name": "Home", "display": "Mai"},
            headers=auth(env["ANGYSYNC_ADMIN_KEY"]),
        ).json()
        guest = join(api, invite(api, owner), "Bee")
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        phone = browser.new_page(viewport={"width": 360, "height": 740}, locale="th")
        peer = browser.new_page(locale="en")
        for page, user in [(phone, owner), (peer, guest)]:
            page.set_default_timeout(12000)
            page.goto(url + "/#token=" + user["token"])
            page.locator("#agentMap").wait_for()
        peer.locator("#projects").click()
        peer.locator("#projectActions").wait_for()
        assert peer.locator("#projectRename").is_hidden()
        phone.locator("#menu").click()
        phone.locator("#projects").click()
        rename = phone.get_by_role("button", name="เปลี่ยนชื่อพื้นที่ทำงาน")
        rename.click()
        name = phone.locator("#modal").get_by_label("ชื่อพื้นที่ทำงาน", exact=True)
        assert name.input_value() == "Home"
        name.fill("Cancelled")
        phone.keyboard.press("Escape")
        assert phone.locator("#roomName").inner_text() == "Home"
        rename.click()
        name.fill("   ")
        phone.locator("#submit").click()
        phone.locator("#formError").get_by_text("กรุณาใส่ชื่อพื้นที่ทำงาน").wait_for()
        name.fill("  Robot Lab  ")
        phone.get_by_role("button", name="บันทึกชื่อ").click()
        phone.locator("#modal").wait_for(state="hidden")
        assert phone.locator("#nav").evaluate("el => el.scrollWidth <= el.clientWidth")
        for page in (phone, peer):
            pw.expect(page.locator("#roomName")).to_have_text("Robot Lab", timeout=10000)
            assert page.locator("#workspaceInitial").inner_text() == "R"
            assert "Robot Lab" in page.title()
        peer.reload()
        pw.expect(peer.locator("#subtitle")).to_contain_text("Robot Lab")
        browser.close()


@pytest.mark.parametrize("password_login", [False, True], ids=["member-key", "password"])
def test_project_dashboard(live, password_login):  # noqa: F811
    url, env = live
    errors = []
    with httpx.Client(base_url=url, trust_env=False) as api, pw.sync_playwright() as p:

        def workspace(name):
            return api.post(
                "/v1/workspaces",
                json={"name": name, "display": name},
                headers=auth(env["ANGYSYNC_ADMIN_KEY"]),
            ).json()

        owner, guest = workspace("Home"), workspace("Guest")
        publish(api, owner, b"second\n", "notes.txt")
        publish(api, owner, b"\x00\xff", "art.bin")
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        a = browser.new_page(viewport={"width": 1220, "height": 800})
        b = browser.new_page(viewport={"width": 360, "height": 740})
        for page, user in [(a, owner), (b, guest)]:
            page.set_default_timeout(20000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            if password_login:
                password = secrets.token_urlsafe(24)
                credentials = {"username": user["display"], "password": password}
                api.post(
                    "/v1/auth/account", headers=auth(user["token"]), json=credentials
                ).raise_for_status()
                page.goto(url)
                page.locator("#passwordLogin [name=username]").fill(user["display"])
                page.locator("#passwordLogin [name=password]").fill(password)
                page.locator("#passwordSubmit").click()
            else:
                page.goto(url + "/#token=" + user["token"])
            page.locator("#agentMap, #loginError:not(:empty)").wait_for()
            assert not page.locator("#loginError").inner_text(), errors
        a.locator("#projects").click()
        assert a.locator("#projects").get_attribute("aria-expanded") == "true"
        assert a.locator("#modal").is_hidden()
        a.locator("#nav #projectPanel").wait_for()
        a.get_by_role("button", name="Create project").click()
        a.get_by_label("Project name").fill("Draft")
        a.locator("#submit").click()
        pw.expect(a.locator("#roomName")).to_have_text("Draft")
        a.locator("#projects").click()
        a.get_by_role("button", name="Rename workspace").click()
        name = a.locator("#modal").get_by_label("Workspace name", exact=True)
        name.fill("Home")
        a.locator("#submit").click()
        pw.expect(a.locator("#formError")).to_contain_text("already have a project")
        name.fill("Team")
        a.locator("#submit").click()
        a.locator("#modal").wait_for(state="hidden")
        a.locator("#projects").click()
        a.locator("#roomName").get_by_text("Team", exact=True).wait_for()
        if password_login:
            directory = api.get("/v1/projects", headers=auth(owner["token"])).json()["projects"]
            team = api.post(
                "/v1/projects/" + directory[1]["room"] + "/open", headers=auth(owner["token"])
            ).json()
            assert not a.evaluate("sessionStorage.getItem('angysync.project')")
        else:
            team = {"token": a.evaluate("sessionStorage.getItem('angysync.project')")}
        publish(api, team, b"first\n", "notes.txt")
        code = api.post("/v1/invites", headers=auth(team["token"])).json()["invite"]
        b.locator("#menu").click()
        b.locator("#projects").click()
        b.get_by_role("button", name="Join project").click()
        b.get_by_label("Invite link or code").fill(url + "/#invite=" + code)
        b.locator("#submit").click()
        b.locator("#subtitle").get_by_text("Team", exact=False).wait_for()
        assert b.locator("#invite").is_hidden()
        b.reload()
        b.locator("#agentMap").wait_for()
        b.locator("#menu").click()
        b.locator("#projects").click()
        b.locator("#nav .project-row").wait_for()
        assert b.locator("#modal").is_hidden()
        assert b.locator("#nav").evaluate("el => el.scrollWidth <= el.clientWidth")
        assert b.locator("#projects").get_attribute("aria-expanded") == "true"
        assert b.locator("#menu").get_attribute("aria-expanded") == "true"
        assert b.locator(".main").evaluate("e => e.inert")
        assert "Guest" in b.locator(".project-row").inner_text()
        b.keyboard.press("Escape")
        assert b.locator("#projectPanel").is_hidden()
        assert b.locator("#nav").is_visible()
        assert b.locator("#projects").evaluate("e => e === document.activeElement")
        b.keyboard.press("Enter")
        b.locator(".project-row").first.click()
        b.locator("#subtitle").get_by_text("Guest", exact=False).wait_for()
        a.locator('[data-view="files"]').click()

        def review(path, version=1):
            a.locator("#merge").click()
            a.get_by_label("Source project").select_option(owner["room"])
            a.get_by_role("combobox", name="Shared file").select_option(
                label=f"{path} · v{version} · Home"
            )
            a.locator("#submit").click()
            a.locator("#modalTitle").get_by_text("Review merge").wait_for()

        review("notes.txt")
        assert a.get_by_label("Current", exact=True).input_value() == "first\n"
        a.get_by_role("button", name="Append incoming").click()
        assert a.get_by_label("Merged result").input_value() == "first\nsecond\n"
        a.locator("#submit").click()
        a.locator("#modal").wait_for(state="hidden")
        headers = auth(team["token"])

        def versions(path):
            return api.get("/v1/files", headers=headers, params={"path": path}).json()["files"]

        def read(file):
            return api.get("/v1/files/" + file["id"], headers=headers).content

        assert list(map(read, versions("notes.txt"))) == [b"first\nsecond\n", b"first\n"]
        review("art.bin")
        a.locator("#submit").click()
        a.locator("#modal").wait_for(state="hidden")
        assert read(versions("art.bin")[0]) == b"\x00\xff"
        review("notes.txt")
        a.get_by_role("button", name="Append incoming").click()
        publish(api, team, b"newer\n", "notes.txt", base=2)
        a.locator("#submit").click()
        a.locator("#formError").get_by_text("Shared version is now 3", exact=False).wait_for()
        assert read(versions("notes.txt")[0]) == b"newer\n"
        a.locator("#close").click()
        for user in (owner, team):
            publish(api, user, b"a\nb\nc\n", "code.txt")
        publish(api, owner, b"A\nb\nc\n", "code.txt", base=1)
        publish(api, team, b"a\nb\nC\n", "code.txt", base=1)
        review("code.txt", 2)
        assert a.get_by_label("Merged result").input_value() == "A\nb\nC\n"
        a.locator("#submit").click()
        a.locator("#modal").wait_for(state="hidden")
        assert read(versions("code.txt")[0]) == b"A\nb\nC\n"
        publish(api, owner, b"other\nb\nc\n", "code.txt", base=2)
        review("code.txt", 3)
        a.get_by_text("Changes overlap", exact=False).wait_for()
        assert a.get_by_label("Merged result").input_value() == "A\nb\nC\n"
        a.locator("#close").click()
        toggle = a.locator("#projects")
        before = toggle.bounding_box()
        toggle.click()
        row = a.locator("#nav .project-row")
        row.wait_for()
        assert toggle.bounding_box() == before
        target = row.bounding_box()
        assert 0 <= target["y"] - (before["y"] + before["height"]) <= 10
        assert target["x"] <= before["x"] + before["width"] / 2 <= target["x"] + target["width"]
        row.click()
        a.locator("#roomName").get_by_text("Home", exact=True).wait_for()
        a.locator("#profile").click()
        exit_text = "Sign out of this device" if password_login else "Sign out of this tab"
        a.get_by_role("button", name=exit_text).click()
        a.locator("#gate").wait_for()
        assert not a.evaluate("sessionStorage.getItem('angysync.project')")
        assert not a.evaluate("sessionStorage.getItem('angysync.member')")
        assert not a.evaluate("sessionStorage.getItem('angysync.browserProject')")
        assert not errors
        browser.close()
