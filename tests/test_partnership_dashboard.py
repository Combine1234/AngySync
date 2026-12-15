"""A browser can send an inquiry without sharing a workspace session."""

import json
import os
import re

import pytest
from test_community import provider
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture(autouse=True)
def contacts(tmp_path):
    root = tmp_path / "private" / "server"
    owner, guest, _ = provider(root)
    (root / "community.json").write_text(
        json.dumps({"contact_owner": owner["id"]}), encoding="utf-8"
    )
    return owner, guest


def test_private_inquiries_across_mobile_and_desktop(live, contacts):  # noqa: F811
    url, _ = live
    owner, guest = contacts
    sent = []
    errors = []

    def deliver(route):
        if route.request.method != "POST":
            return route.continue_()
        headers = route.request.all_headers()
        assert "cookie" not in headers and "authorization" not in headers
        sent.append(route.request.post_data_json)
        if len(sent) == 1:
            assert route.fetch().ok
            return route.abort()
        return route.continue_()

    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.set_default_timeout(7000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route(url + "/v1/contact", deliver)
        page.context.add_cookies([{"name": "example", "value": "omit", "url": url}])
        page.goto(url + "/sponsor/?lang=th")
        pw.expect(page.locator("#proposal")).to_be_visible()
        assert "ร่วมงาน" in page.locator("h1").inner_text()
        page.locator('[data-topic="project"]').click()
        page.locator("#name").fill("Mai")
        page.locator("#organization").fill("Example Team")
        page.locator("#email").fill("mai@example.org")
        note = "Could we work on a new version together? <demo>"
        page.locator("#message").fill(note)
        page.locator("#submit").click()
        assert not sent
        page.locator("#consent").check()
        page.locator("#submit").click()
        pw.expect(page.locator("#feedback")).to_contain_text("ยังยืนยัน")
        page.locator('[data-lang="en"]').click()
        assert page.locator("#message").input_value() == note
        page.locator("#submit").click()
        pw.expect(page.locator("#reference")).to_have_text(re.compile("#[0-9a-f]{24}"))
        reference = page.locator("#reference").inner_text()
        assert sent[0] == sent[1] and sent[1]["topic"] == "project"
        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        page.goto(url + "/#token=" + guest["token"])
        page.locator("#menu").click()
        page.locator("#profile").click()
        page.locator("#fields .team-link").click()
        pw.expect(page.locator("#fields .work-link")).to_be_visible()
        assert "Partnership inbox" not in page.locator("#fields").inner_text()
        page.set_viewport_size({"width": 1200, "height": 810})
        page.goto(url + "/sponsor/")
        page.goto(url + "/#token=" + owner["token"])
        page.locator("#profile").click()
        page.locator("#fields .team-link").click()
        page.get_by_role("button", name="Partnership inbox (1)").click()
        inbox = page.locator(".partnership-inbox")
        inbox.locator("summary").click()
        pw.expect(inbox.locator(".inquiry-message")).to_have_text(note)
        assert reference in inbox.inner_text()
        assert inbox.locator("a").get_attribute("href").startswith("mailto:mai@example.org?")
        inbox.get_by_text("Mark closed").click()
        inbox.get_by_text("Closed (1)").click()
        inbox.locator("summary").click()
        inbox.get_by_text("Reopen").click()
        inbox.get_by_text("Open (1)").click()
        inbox.locator("summary").click()
        page.once("dialog", lambda dialog: dialog.accept())
        inbox.get_by_text("Delete", exact=True).click()
        pw.expect(inbox).to_contain_text("No open inquiries")
        assert not errors
        browser.close()
