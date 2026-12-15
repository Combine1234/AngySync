"""The public forms share language settings without sharing drafts or project credentials."""

import json
import os

import pytest
from test_community import provider
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")
from test_dashboard import shot  # noqa: E402


@pytest.fixture(autouse=True)
def public_pages(tmp_path):
    root = tmp_path / "private" / "server"
    owner, _, _ = provider(root)
    (root / "community.json").write_text(
        json.dumps({"survey_owner": owner["id"], "contact_owner": owner["id"]}), encoding="utf-8"
    )


def test_form_language_links_and_draft_retention(live):  # noqa: F811
    url, _ = live
    errors, outgoing = [], []
    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        page = browser.new_page(viewport={"width": 320, "height": 760}, locale="en-GB")
        page.set_default_timeout(12000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda r: (
                outgoing.append(r.url)
                if r.method != "GET" or not r.url.startswith(url + "/")
                else None
            ),
        )
        page.goto(url)
        page.locator("#gateLanguage").select_option("zh-CN")
        for selector, target in ((".survey-link", "survey"), (".work-link", "sponsor")):
            pw.expect(page.locator("#gate " + selector)).to_have_attribute(
                "href", url + "/" + target + "/?lang=zh-CN"
            )

        page.goto(url + "/survey/")
        page.get_by_role("heading", name="你想在 RoboTarn 存储哪些内容").wait_for()
        page.locator('input[value="selected"]').check()
        for lang in ("en", "th", "zh-CN", "ja"):
            page.locator('[data-language="' + lang + '"]').click()
            assert page.locator("html").get_attribute("lang") == lang
            assert page.locator('input[value="selected"]').is_checked()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), lang
            assert page.locator("#status").evaluate(
                "el => el.clientHeight <= Math.ceil(parseFloat(getComputedStyle(el).lineHeight))"
            )
        assert page.locator("#next").inner_text() == "次へ →"
        page.locator("#next").click()
        page.get_by_role("heading", name="チーム内でどのように作業を引き継ぎたいですか").wait_for()
        shot(page, "survey-ja")
        page.goto(url + "/sponsor/?lang=zh-CN&topic=project")
        page.locator("#proposal").wait_for()
        assert page.locator("#brief").inner_text().startswith("你希望我们开发什么")
        page.locator("#name").fill("Mai")
        page.locator("#message").fill("Testing a draft in 日本語")
        page.locator("#consent").check()
        for lang in ("th", "en", "zh-CN", "ja"):
            page.locator('[data-lang="' + lang + '"]').click()
            assert page.locator("html").get_attribute("lang") == lang
            assert page.locator("#name").input_value() == "Mai"
            assert page.locator("#message").input_value() == "Testing a draft in 日本語"
            assert page.locator("#consent").is_checked()
            assert page.url.endswith("?lang=" + lang + "&topic=project")
            for width in (320, 390, 768, 1280):
                page.set_viewport_size({"width": width, "height": 850})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
                    lang,
                    width,
                )
            if lang == "zh-CN":
                shot(page, "contact-zh")
        assert page.locator("#submit").inner_text() == "問い合わせを送信"
        page.goto(url)
        pw.expect(page.locator("#gateLanguage")).to_have_value("ja")
        assert not errors
        assert not outgoing
        browser.close()
