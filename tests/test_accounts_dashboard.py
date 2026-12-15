"""Sign in from a fresh device and find the same completed tasks."""

import os
import secrets

import pytest
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")
from test_dashboard import shot  # noqa: E402


def test_sign_in_two_devices_same_history_and_owner(live):  # noqa: F811
    url, env = live
    errors = []
    password = secrets.token_urlsafe(24)
    replacement = secrets.token_urlsafe(24)
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        primary = browser.new_page(viewport={"width": 1280, "height": 820})
        desktop = browser.new_page(viewport={"width": 1280, "height": 820})
        phone = browser.new_page(viewport={"width": 360, "height": 760})
        for page in [primary, phone, desktop]:
            page.set_default_timeout(12000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
        owner = primary.request.post(
            url + "/v1/workspaces",
            headers={"Authorization": "Bearer " + env["ANGYSYNC_ADMIN_KEY"]},
            data={"name": "Studio Orbit", "display": "Mai"},
        ).json()
        headers = {"Authorization": "Bearer " + owner["token"]}
        task = primary.request.post(
            url + "/v1/jobs", headers=headers, data={"title": "ตัวอย่างแผนเดิม", "agent": "Codex"}
        ).json()
        assert primary.request.post(url + "/v1/jobs/" + task["id"] + "/finish", headers=headers).ok
        primary.goto(url + "/#token=" + owner["token"])
        primary.locator("#profile").click()
        primary.get_by_role("button", name="Set up sign-in").click()
        assert primary.locator("#modal").get_by_label("Username").input_value() == "Mai"
        shot(primary, "set-up-account")
        primary.get_by_label("New password", exact=True).fill(password)
        primary.get_by_label("Confirm password", exact=True).fill(replacement)
        primary.locator("#submit").click()
        primary.locator("#formError").get_by_text("do not match", exact=False).wait_for()
        primary.get_by_label("Confirm password", exact=True).fill(password)
        primary.locator("#submit").click()
        primary.locator("#modal").wait_for(state="hidden")

        def sign_in(page, secret):
            page.locator("#passwordLogin [name=username]").fill("mai")
            page.locator("#passwordLogin [name=password]").fill(secret)
            page.locator("#passwordSubmit").click()

        for page in [desktop, phone]:
            page.goto(url)
            shot(page, "account-desktop" if page == desktop else "account-mobile")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            sign_in(page, "incorrect")
            page.locator("#passwordError").get_by_text("Incorrect", exact=False).wait_for()
            sign_in(page, password)
            page.locator("#agentMap").wait_for()
            assert page.locator("#invite").is_visible()
            assert not page.evaluate("sessionStorage.getItem('angysync.member')")
            assert not page.evaluate("document.cookie.includes('angysync_local_')")
            page.reload()
            page.locator("#workLog").click()
            page.locator(".history-filters select").select_option("finished")
            page.locator(".work-update.finished").get_by_text("ตัวอย่างแผนเดิม").wait_for()
            assert page.locator(".work-update").count() == 1
            page.locator("#close").click()
        # Creating a child with a cookie must never leave a reusable key in the tab.
        desktop.locator("#projects").click()
        desktop.get_by_role("button", name="Create project").click()
        desktop.get_by_label("Project name").fill("Orbit Assets")
        desktop.locator("#submit").click()
        desktop.locator("#roomName").get_by_text("Orbit Assets", exact=True).wait_for()
        desktop.reload()
        desktop.locator("#roomName").get_by_text("Orbit Assets", exact=True).wait_for()
        assert not desktop.evaluate("sessionStorage.getItem('angysync.project')")
        assert not desktop.evaluate("sessionStorage.getItem('angysync.member')")
        phone.locator("#menu").click()
        phone.locator("#projects").click()
        phone.locator(".project-row").filter(has_text="Orbit Assets").click()
        phone.locator("#subtitle").get_by_text("Orbit Assets", exact=False).wait_for()
        desktop.locator("#profile").click()
        desktop.get_by_text("2 browser sessions", exact=False).wait_for()
        assert not desktop.get_by_text("Show private member token").count()
        desktop.get_by_role("button", name="Change password").click()
        desktop.get_by_label("Current password", exact=True).fill(password)
        desktop.get_by_label("New password", exact=True).fill(replacement)
        desktop.get_by_label("Confirm password", exact=True).fill(replacement)
        desktop.locator("#submit").click()
        for page in [desktop, phone]:
            page.locator("#passwordLogin").wait_for()
        sign_in(desktop, replacement)
        desktop.locator("#profile").click()
        desktop.get_by_role("button", name="Sign out of this device").click()
        desktop.locator("#passwordLogin").wait_for()
        assert primary.locator("#agentMap").is_visible()
        assert not errors
        browser.close()
