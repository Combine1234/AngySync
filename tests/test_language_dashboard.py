"""Change UI language without changing team content, drafts or the selected project."""

import os
import re

import httpx
import pytest
from conftest import auth, start
from test_exchanges import send
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")
from test_dashboard import shot  # noqa: E402
from test_project_dashboard import publish  # noqa: E402


def test_language_switch_and_nested_tasks(live):  # noqa: F811
    url, env = live
    errors = []
    with httpx.Client(base_url=url, trust_env=False) as api, pw.sync_playwright() as p:
        user = (
            api.post(
                "/v1/workspaces",
                headers=auth(env["ANGYSYNC_ADMIN_KEY"]),
                json={"name": "Projects", "display": "Owner"},
            )
            .raise_for_status()
            .json()
        )
        job = start(api, user, "Shared files", agent="Codex", source="mcp", device="Studio")
        send(
            api,
            user,
            job,
            "subagents",
            ref="review",
            agent="Review",
            task="Trash",
            progress="检查目录",
        ).raise_for_status()
        publish(api, user, b"test", "Delete")
        for name in ["Studio Orbit", "Research", "Sandbox", "Library", "Render Lab", "测试"]:
            api.post(
                "/v1/projects", headers=auth(user["token"]), json={"name": name}
            ).raise_for_status()
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        page = browser.new_page(locale="zh-CN", viewport={"width": 1366, "height": 900})
        page.set_default_timeout(10000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(url)
        page.get_by_role("heading", name="打开工作区").wait_for()
        # Check every translated message, including those outside this fixture.
        translations = page.evaluate("async () => (await import('/messages.js')).messages")
        for source, variants in translations.items():
            assert len(variants) == 3 and all(v.strip() for v in variants), source
            for variant in variants:
                assert sorted(re.findall(r"\{\w+\}", source)) == sorted(
                    re.findall(r"\{\w+\}", variant)
                ), source
        assert page.locator("#gateLanguage").input_value() == "zh-CN"
        page.locator('[data-mode="join"]').click()
        page.locator("#login [name=display]").fill("Example")
        page.locator("#login [name=key]").fill("keep this draft")
        page.locator("#gateLanguage").select_option("th")
        assert page.locator("#entryTitle").inner_text() == "เข้าร่วมพื้นที่ทำงาน"
        assert page.locator("#login [name=display]").input_value() == "Example"
        assert page.locator("#login [name=key]").input_value() == "keep this draft"
        page.locator('[data-mode="login"]').click()
        page.locator("#passwordLogin [name=username]").fill("LocalUser")
        page.locator("#gateLanguage").select_option("ja")
        assert page.locator("#passwordLogin [name=username]").input_value() == "LocalUser"
        assert page.locator("#passwordSubmit").inner_text() == "ログイン"
        page.locator("#passwordLogin [name=password]").fill("invalid test value")
        page.locator("#passwordSubmit").click()
        page.locator("#passwordError").get_by_text(
            "ユーザー名またはパスワードが正しくありません。"
        ).wait_for()
        page.locator("#gateLanguage").select_option("en")
        page.goto(url + "/#token=" + user["token"])
        page.reload()
        page.locator("#agentMap").wait_for()
        for lang, title, running, files, trash, log in [
            ("en", "Agent map", "Running", "Shared files", "Trash", "Work log"),
            ("th", "แผนผัง AI", "กำลังทำ", "ไฟล์ที่แชร์", "ถังขยะ", "ประวัติงาน"),
            ("zh-CN", "智能体关系图", "运行中", "共享文件", "回收站", "工作日志"),
            ("ja", "エージェントマップ", "実行中", "共有ファイル", "ゴミ箱", "作業履歴"),
        ]:
            page.locator('[data-view="map"]').click()
            page.locator("#language").select_option(lang)
            assert page.locator("html").get_attribute("lang") == lang
            assert page.locator("#title").inner_text() == title
            assert page.locator("#workLog").inner_text() == log
            assert page.locator("#roomName").inner_text() == "Projects"
            assert page.locator(".agent-node strong").inner_text() == "Codex"
            assert page.locator(".task-node strong").inner_text() == "Shared files"
            assert page.locator(".subagent-status").inner_text() == running
            assert "Trash" in page.locator(".subagent").inner_text()
            assert "检查目录" in page.locator(".subagent").inner_text()
            page.locator("#projects").press("ArrowDown")
            page.locator("#projectSearch").wait_for()
            assert page.locator("#projectSearch").evaluate("el => el === document.activeElement")
            page.locator("#projectSearch").fill("测试")
            assert page.locator("#projectList .project-row:visible").count() == 1
            page.locator("#projectSearch").fill("")
            shot(page, "lang-" + lang)
            page.keyboard.press("Escape")
            page.locator('[data-view="files"]').click()
            assert page.locator("#title").inner_text() == files
            assert page.locator("#cards .file-row strong").inner_text() == "Delete"
            assert page.locator("#trashTab").inner_text() == trash
            page.locator("#trashTab").click()
            page.locator("#cards .empty").wait_for()
        page.locator("#filesTab").click()
        page.locator("#cards .move-trash").click()
        page.locator("#trashCount").get_by_text("1", exact=True).wait_for()
        page.locator("#language").select_option("zh-CN")
        page.locator("#trashTab").click()
        page.locator("#cards .danger").click()
        assert page.locator("#fields .danger").inner_text() == "永久删除"
        assert "此操作无法撤销" in page.locator("#fields").inner_text()
        assert "Delete" in page.locator("#fields").inner_text()
        page.locator("#fields").get_by_role("button", name="取消").click()
        page.locator("#cards").get_by_role("button", name="恢复").click()
        page.locator("#cards .empty").wait_for()
        page.locator("#language").select_option("en")
        page.locator('[data-view="room"]').click()
        page.locator("#message").fill("Keep my draft")
        page.locator("#language").select_option("zh-CN")
        assert page.locator("#message").input_value() == "Keep my draft"
        page.reload()
        page.locator("#agentMap").wait_for()
        assert page.locator("#language").input_value() == "zh-CN"
        assert not errors
        browser.close()


def test_language_picker_on_small_screens(live):  # noqa: F811
    url, _ = live
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        page = browser.new_page(locale="de-DE", viewport={"width": 320, "height": 720})
        page.set_default_timeout(10000)
        page.goto(url)
        page.locator("#gateLanguage option").first.wait_for(state="attached")
        assert page.locator("#gateLanguage").input_value() == "en"
        for lang in ("zh-CN", "ja", "th", "en"):
            page.locator("#gateLanguage").select_option(lang)
            for width in (320, 360, 768):
                page.set_viewport_size({"width": width, "height": 780})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
                    lang,
                    width,
                )
                assert page.locator("#gateLanguage").is_visible()
                assert page.locator("#guide").is_visible()
                if width == 360:
                    shot(page, "login-" + lang)
        browser.close()
