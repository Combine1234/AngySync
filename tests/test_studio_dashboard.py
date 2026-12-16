"""Render real UI against a disposable, managed server and deterministic GitHub files."""

import os
import socket
import threading
import time
from contextlib import closing

import httpx
import pytest
import uvicorn
from conftest import ADMIN, auth, invite, join, start, workspace
from test_exchanges import get, send
from test_studio import DATA, REPO, github, image_bytes, post  # noqa: F401

from angysync.server import create_app

pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def managed(tmp_path, github):  # noqa: F811
    (tmp_path / "hosted.enabled").touch()
    app = create_app(tmp_path, ADMIN)
    with closing(socket.socket()) as server_socket:
        server_socket.bind(("127.0.0.1", 0))
        port = server_socket.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", access_log=False)
        )
        worker = threading.Thread(target=lambda: server.run(sockets=[server_socket]), daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    pytest.fail("Test provider did not start")
                time.sleep(0.05)
            with httpx.Client(base_url=url, trust_env=False, timeout=10) as api:
                owner = workspace(api)
                friend = join(api, invite(api, owner), "Beam")
                job = start(api, owner, "Cover release", agent="Codex", mode="Build", source="mcp")
                yield url, api, owner, friend, job
        finally:
            server.should_exit = True
            worker.join(5)


def test_flow_permissions_studio_import_and_shared_history(managed):
    url, api, owner, friend, job = managed
    errors = []
    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        page = browser.new_page(viewport={"width": 1320, "height": 890}, locale="en-US")
        page.set_default_timeout(9000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + "/#token=" + owner["token"])
        el = page.locator

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        el('[data-view="flow"]').click()
        pw.expect(el("#sharePrompts")).to_have_attribute("aria-checked", "false")
        el("#sharePrompts").click()
        click("Enable sharing")
        pw.expect(el("#sharePrompts")).to_have_attribute("aria-checked", "true")
        assert not get(api, friend, "/state")["share_prompts"]
        prompt = "Make a cover for the team. <b>Keep this as text</b>."
        send(api, owner, job, "prompt", text=prompt).raise_for_status()
        send(
            api,
            owner,
            job,
            "events",
            kind="image",
            status="running",
            progress=65,
            label="Generate cover",
        ).raise_for_status()
        pw.expect(el(".flow-description")).to_have_text(prompt, timeout=9000)
        assert not el(".flow-description b").count()
        pw.expect(el(".flow-progress progress")).to_have_attribute("value", "65")
        el("#sharePrompts").click()
        pw.expect(el("#sharePrompts")).to_have_attribute("aria-checked", "false")
        assert not send(api, owner, job, "prompt", text="unshared").json()["shared"]
        el(".flow-filters select").first.select_option("prompt")
        click("Remove prompt")
        click("Remove from Flow")
        pw.expect(el(".flow-description")).to_have_count(0)
        assert not get(api, friend, "/flow", kind="prompt")["events"]
        api.post(
            "/v1/jobs/" + job + "/outputs",
            headers={**auth(owner["token"]), "Content-Type": "application/octet-stream"},
            params={"name": "cover.png"},
            content=image_bytes(),
        ).raise_for_status()
        el(".flow-filters select").first.select_option("image")
        pw.expect(el(".flow-output img")).to_be_visible()
        el(".flow-output.has-image").click()
        pw.expect(el(".studio-editor img")).to_be_visible()
        click("Process")
        click("Run and save")
        pw.expect(el(".editor-name h3")).to_contain_text("cover.thumb.png")
        assert len(get(api, friend, "/files")["files"]) == 2
        click("Link GitHub")
        el("#fields input").first.fill(REPO)
        click("Read repository")
        el(".studio-entry").filter(has_text="readme.md").click()
        click("Import file")
        # The editor can render under the modal while the workspace list refreshes.
        # Chromium ignores input there until the dialog has actually closed.
        pw.expect(el("#modal")).not_to_be_visible()
        pw.expect(el(".editor-text")).to_have_value(DATA.decode())
        pw.expect(el(".editor-meta a")).to_contain_text(REPO)
        el(".studio-job").select_option(job)
        el(".editor-text").fill("First edit on the host")
        pw.expect(el(".editor-text")).to_have_value("First edit on the host")
        click("Save version")
        pw.expect(el(".editor-name span")).to_have_text("v2")
        target = next(f for f in get(api, friend, "/files")["files"] if f["path"] == "readme.md")
        assert get(api, friend, "/studio/text/" + target["id"])["text"] == "First edit on the host"
        assert any(
            e["file_id"] == target["id"] for e in get(api, friend, "/flow", job=job)["events"]
        )
        el(".editor-text").fill("My working draft")
        post(
            api, friend, "/studio/save", path=target["path"], base=2, text="Other edit"
        ).raise_for_status()
        click("Save version")
        pw.expect(el(".studio-editor .studio-error")).to_be_visible()
        pw.expect(el(".editor-text")).to_have_value("My working draft")
        click("Save a copy")
        el("#fields input").fill("notes/review.md")
        click("Create copy")
        pw.expect(el(".editor-name h3")).to_have_text("notes/review.md")
        el(".studio-entry").filter(has_text="readme.md").click()
        pw.expect(el(".editor-text")).to_have_value("Other edit")
        click("Versions")
        el(".editor-version").filter(has_text="v1").click()
        pw.expect(el(".editor-text")).to_have_value(DATA.decode())
        pw.expect(el(".editor-note")).to_be_visible()
        click("New file")
        el(".editor-path").fill("launch.json")
        el(".editor-text").fill('{"release":true}')
        for code, title in [
            ("th", "สตูดิโอไฟล์"),
            ("ja", "ファイルスタジオ"),
            ("zh-CN", "工作区文件"),
            ("en", "Workspace studio"),
        ]:
            el("#language").select_option(code)
            pw.expect(el(".studio-title h2")).to_have_text(title)
            pw.expect(el(".editor-path")).to_have_value("launch.json")
            pw.expect(el(".editor-text")).to_have_value('{"release":true}')
        # Sample the real button before the saved text can finish loading.
        process = page.get_by_role("button", name="Process", exact=True)
        disabled_on_reload = []

        def observe_reload(route):
            disabled_on_reload.append(process.is_disabled())
            route.continue_()

        page.route("**/v1/studio/text/*", observe_reload, times=1)
        el(".editor-text").press("Control+s")
        pw.expect(el(".editor-name h3")).to_have_text("launch.json")
        pw.expect(el(".editor-text")).to_have_value('{"release":true}')
        assert disabled_on_reload == [True]
        process.click()
        click("Run and save")
        pw.expect(el(".editor-name h3")).to_have_text("launch.formatted.json")
        pw.expect(el(".editor-text")).to_have_value('{\n  "release": true\n}\n')
        page.set_viewport_size({"width": 390, "height": 844})
        assert el("#studioView").evaluate("el => el.scrollWidth<=el.clientWidth")
        el("#menu").click()
        el('[data-view="flow"]').click()
        pw.expect(el(".flow-filters")).to_be_visible()
        assert el("#flowView").evaluate("el => el.scrollWidth<=el.clientWidth")
        assert not errors
        browser.close()
