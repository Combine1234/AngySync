"""Exercise the recoverable and permanent file actions in the real dashboard."""

import os

import httpx
import pytest
from conftest import auth, invite, join
from test_files import publish
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")
from test_dashboard import shot  # noqa: E402


def test_trash_dashboard(live):  # noqa: F811
    url, env = live
    with httpx.Client(base_url=url, trust_env=False) as api, pw.sync_playwright() as p:
        owner = (
            api.post(
                "/v1/workspaces",
                json={"name": "Studio Orbit", "display": "Mai"},
                headers=auth(env["ANGYSYNC_ADMIN_KEY"]),
            )
            .raise_for_status()
            .json()
        )
        peer = join(api, invite(api, owner), "Beam")
        publish(api, owner, b"old")
        latest = publish(api, owner, b"new", base=1)
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        a = browser.new_page(viewport={"width": 1280, "height": 800})
        b = browser.new_page(viewport={"width": 360, "height": 740})
        errors = []
        for page, who in ((a, owner), (b, peer)):
            page.set_default_timeout(12000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url + "/#token=" + who["token"])
            if page == b:
                page.locator("#menu").click()
            page.locator('[data-view="files"]').click()
            page.locator("#cards .file-row").wait_for()
        assert not b.locator("#cards .move-trash").count()
        a.locator("#cards .move-trash").click()
        a.locator("#cards .empty").wait_for()
        a.locator("#toast button").click()
        a.locator("#cards .file-row").get_by_text("v2", exact=False).wait_for()
        a.locator("#cards .move-trash").click()
        a.locator("#trashCount").get_by_text("1", exact=True).wait_for()
        for page in (a, b):
            page.locator("#trashTab").click()
            page.locator("#cards .trash-row").wait_for()
            assert "2 versions" in page.locator("#cards .trash-row").inner_text()
            assert page.locator("#detail").evaluate("n => n.scrollWidth <= n.clientWidth")
        assert not b.locator(".trash-row button").count()
        a.get_by_role("button", name="Restore", exact=True).click()
        a.locator("#cards .empty").wait_for()
        a.locator("#filesTab").click()
        a.locator("#cards .move-trash").click()
        a.locator("#cards .empty").wait_for()
        a.set_viewport_size({"width": 360, "height": 750})
        a.locator("#trashTab").click()
        a.locator("#cards .trash-row").wait_for()
        assert a.locator("#detail").evaluate("n => n.scrollWidth <= n.clientWidth")
        a.locator("#cards .danger").click()
        a.get_by_role("button", name="Cancel").click()
        assert api.get("/v1/trash", headers=auth(owner["token"])).json()["files"]
        a.set_viewport_size({"width": 1280, "height": 800})
        a.locator("#toast").wait_for(state="hidden")
        shot(a, "trash")
        a.locator("#cards .danger").click()
        assert latest["path"] in a.locator("#fields").inner_text()
        a.locator("#fields .danger").click()
        a.get_by_text("Trash is empty").wait_for()
        b.get_by_text("Trash is empty").wait_for()
        a.locator("#filesTab").click()
        a.get_by_text("Nothing shared yet").wait_for()
        assert not errors
        browser.close()
