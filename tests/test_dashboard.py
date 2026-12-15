"""Real dashboard flows. Run with uv run --group browser pytest tests/test_dashboard.py."""

import os
from pathlib import Path

import pytest
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")


def test_workspace_dashboard(live, tmp_path):  # noqa: F811
    url, env = live
    errors = []
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        a = browser.new_page(viewport={"width": 1380, "height": 856})
        b = browser.new_page(viewport={"width": 390, "height": 844})
        for page in (a, b):
            page.set_default_timeout(20000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url)

        def shot(page, name):
            if os.environ.get("ANGYSYNC_SHOTS"):
                folder = Path(os.environ["ANGYSYNC_SHOTS"])
                folder.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(folder / (name + ".png")))

        shot(a, "signin")
        a.locator('[data-mode="create"]').click()
        a.locator('[name="room"]').fill("Studio Orbit")
        a.locator('[name="display"]').fill("Mai")
        a.locator('[name="key"]').fill(env["ANGYSYNC_ADMIN_KEY"])
        a.locator("#connect").click()
        a.locator("#profile").wait_for()
        a.locator("#close").click()
        a.locator("#invite").click()
        a.get_by_text("Invite a teammate", exact=True).wait_for()
        invite = a.locator("#fields input").input_value()
        assert invite.startswith("join_")
        a.locator("#close").click()
        b.locator('[data-mode="join"]').click()
        b.locator('[name="display"]').fill("Beam")
        b.locator('[name="key"]').fill(invite)
        b.locator("#connect").click()
        b.locator("#modal[open], #loginError:not(:empty)").wait_for()
        assert not b.locator("#loginError").inner_text()
        b.locator("#close").click()
        for page, text in [
            (a, "I'm preparing the models for the new scene. Can you take the lighting?"),
            (b, "Yes. I'll keep all the light presets under assets/lighting."),
            (a, "Great, I'll share the scene here when it's ready."),
        ]:
            page.locator("#message").fill(text)
            page.locator("#message").press("Enter")
            for other in (a, b):
                other.get_by_text(text, exact=True).wait_for()
        a.locator("#start").click()
        a.locator("#fields input[type=text]").fill("Prepare scene models")
        a.locator("#fields textarea").fill("assets/scene.blend")
        a.locator("#submit").click()
        a.locator("#cards .job").wait_for()
        b.locator("#menu").click()
        b.locator('[data-view="work"]').click()
        b.locator("#action").click()
        b.locator("#fields input[type=text]").fill("Tune studio lighting")
        b.locator("#fields textarea").fill("assets/scene.blend\nassets/lighting/key.json")
        b.locator("#fields input[type=checkbox]").check()
        b.locator("#submit").click()
        b.locator("#warning").wait_for()
        b.locator("#warning").click()
        b.get_by_text("Reservation paused", exact=True).wait_for()
        assert a.locator("#warning").is_hidden()
        assert b.evaluate("document.documentElement.scrollWidth<=innerWidth")
        a.locator('[data-view="files"]').click()
        a.locator("#action").click()
        file = b"tiny synthetic scene" * 500
        a.locator("#fields input[type=file]").set_input_files(
            {"name": "scene.blend", "mimeType": "application/octet-stream", "buffer": file}
        )
        a.locator("#fields input[type=text]").first.fill("assets/scene.blend")
        a.locator("#submit").click()
        a.locator("#cards .file-row").wait_for()
        b.locator("#menu").click()
        b.locator('[data-view="files"]').click()
        with b.expect_download() as info:
            b.locator("#cards .file-row .bare").click()
        assert info.value.path().read_bytes() == file
        a.locator('[data-view="room"]').click()
        b.locator("#menu").click()
        b.locator('[data-view="room"]').click()
        a.locator("#message").fill("Version 1 is ready. Check the scale before you start.")
        a.locator("#message").press("Enter")
        b.get_by_text(
            "Version 1 is ready. Check the scale before you start.", exact=True
        ).wait_for()
        a.locator("#toast").wait_for(state="hidden")
        b.locator("#toast").wait_for(state="hidden")
        a.locator("#message").blur()
        shot(a, "room")
        shot(b, "mobile")
        b.locator("#menu").click()
        b.locator("#people button").first.click()
        b.locator("#message").fill("ทดสอบข้อความส่วนตัว <script>bad()</script>")
        b.locator("#message").press("Enter")
        b.locator("#feed").get_by_text("ทดสอบข้อความส่วนตัว", exact=False).wait_for()
        a.locator("#people .unread").wait_for()
        a.locator("#people button").first.click()
        a.locator("#feed").get_by_text("ทดสอบข้อความส่วนตัว", exact=False).wait_for()
        a.locator('[data-view="room"]').click()
        assert "ทดสอบ" not in a.locator("#feed").inner_text()
        assert not errors
        browser.close()
