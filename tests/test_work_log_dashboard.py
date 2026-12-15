"""Follow a question from a closed task to its answer in a fresh task."""

import os
from contextlib import ExitStack

import pytest
from test_network import live  # noqa: F401

from angysync.client import Binding, Client

pw = pytest.importorskip("playwright.sync_api")
from test_dashboard import shot  # noqa: E402


def test_history_and_continuation_on_two_screens(live, tmp_path):  # noqa: F811
    url, env = live
    with ExitStack() as stack, pw.sync_playwright() as p:

        def connect(token):
            client = Client(Binding(tmp_path, url, token))
            stack.callback(client.close)
            return client

        admin = connect(env["ANGYSYNC_ADMIN_KEY"])
        owner = connect(admin.post("/workspaces", name="Studio Orbit", display="Mai")["token"])
        guest = connect(
            admin.post("/join", display="Beam", invite=owner.post("/invites")["invite"])["token"]
        )
        a = owner.post("/jobs", title="Build a model viewer", agent="Codex", mode="Build")
        first = guest.post(
            "/jobs",
            title="Review textures",
            agent="Claude",
            model="Example",
            device="Studio",
            mode="Plan",
            source="mcp",
        )
        start = "/jobs/" + first["id"]
        for n in range(16):
            guest.post(start + "/plan", title=f"Texture check {n}", role="Design", mode="Review")
        question = owner.post(
            f"/jobs/{a['id']}/ask", to=first["id"], text="Which texture? <img src=x>", via="mcp"
        )
        guest.post(start + "/finish")
        second = guest.post(
            "/jobs", title="Inspect materials", agent="Gemini CLI", device="Laptop", source="mcp"
        )
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        desktop = browser.new_page(viewport={"width": 1366, "height": 900})
        phone = browser.new_page(viewport={"width": 360, "height": 780})
        errors = []
        for page, client in [(desktop, owner), (phone, guest)]:
            page.set_default_timeout(12000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url + "/#token=" + client.binding.token)
            page.locator("#workLog").click()
            page.locator(".work-update.finished").wait_for()
            assert page.locator("#modal").evaluate("el => el.scrollWidth <= el.clientWidth")
            assert page.locator(".work-update").count() == 15
            page.locator(".older").click()
            page.locator(".work-update.started").filter(has_text="Review textures").wait_for()
            assert page.locator(".work-update").count() == 20
            page.get_by_label("Search work log").fill("missing task")
            page.get_by_text("No matching work updates.").wait_for()
            page.get_by_label("Search work log").fill("Review textures")
            page.locator(".work-update.started").wait_for()
            page.get_by_label("Search work log").fill("Texture check 1")
            page.locator(".work-update.finished").wait_for()
            shot(page, "work-log-mobile" if page == phone else "work-log")
            page.locator(".work-update.finished").get_by_text("Exchanges", exact=True).click()
            page.locator(".exchange-row.compact").click()
            assert "Which texture?" in page.locator("#fields").inner_text()
            assert not page.locator("#fields img").count()
            page.locator("#close").click()

        phone.locator("#historyLog").click()
        phone.locator(".history-filters select").select_option("unresolved")
        phone.get_by_label("Search exchanges").fill("texture")
        phone.locator(".exchange-row.compact").click()
        phone.get_by_role("button", name="Pick up question").click()
        assert phone.get_by_label("Your active task").input_value() == second["id"]
        phone.locator("#submit").click()
        phone.get_by_label("Public reply").fill("Use the normal map.")
        assert phone.get_by_text("Picked up from #" + str(question["id"])).is_visible()
        shot(phone, "resume-question")
        phone.locator("#submit").click()
        desktop.locator("#recent").get_by_text("Use the normal map.").wait_for()
        desktop.locator("#historyLog").click()
        desktop.get_by_label("Search exchanges").fill("normal map")
        desktop.locator(".exchange-row.compact").first.click()
        desktop.get_by_text("Picked up from #" + str(question["id"])).click()
        desktop.get_by_text("Continued in #", exact=False).click()
        assert "Use the normal map." in desktop.locator("#fields").inner_text()
        desktop.locator("#close").click()
        assert not guest.get("/exchanges", unresolved=True)["exchanges"]
        assert not errors
        browser.close()
