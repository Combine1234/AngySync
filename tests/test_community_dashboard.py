"""Exercise the public survey, retries and the operator's private CSV on a disposable host."""

import csv
import os
from pathlib import Path

import pytest
from test_community import ENDPOINT, provider
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture(autouse=True)
def survey_owner(tmp_path):
    # Seed the same private data directory before the live server starts.
    owner, _, _ = provider(tmp_path / "private" / "server")
    return owner


def test_public_survey_and_private_results(live, survey_owner):  # noqa: F811
    url, _ = live
    errors, outside, attempts = [], [], []

    def flaky_connection(route):
        request = route.request
        attempts.append((request.post_data_json, request.all_headers()))
        if len(attempts) == 1:
            # Count the response on the server but simulate a lost confirmation.
            assert route.fetch().ok
            route.fulfill(status=503)
        else:
            route.continue_()

    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        page = browser.new_page(viewport={"width": 360, "height": 760}, locale="en-US")
        page.set_default_timeout(10000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "request", lambda r: outside.append(r.url) if not r.url.startswith(url + "/") else None
        )
        page.add_init_script(
            """Object.defineProperty(navigator, "clipboard", {
                value: {writeText: async text => { window.copiedLink = text }}
            })"""
        )
        page.goto(url)
        page.locator("#gate .team-link").click()
        team = page.locator(".team-panel")
        assert "Thanawat Sukamporn" in team.inner_text()
        assert "Tanakorn suansan" in team.inner_text()
        email = team.locator(".team-email")
        assert email.get_attribute("href") == "mailto:thanawatsukamporn@gmail.com"
        assert not team.locator(".team-support a").count()
        assert not team.get_by_role("button", name="Survey results").count()
        team.get_by_role("button", name="Copy survey link").click()
        assert page.evaluate("window.copiedLink") == url + "/survey/?lang=en"
        pw.expect(team.locator(".survey-link")).to_have_attribute("href", url + "/survey/?lang=en")
        assert page.locator("#modal").evaluate("el => el.scrollWidth <= el.clientWidth")

        page.goto(url + "/survey/?lang=th")
        page.locator("#next").click()
        assert "เลือกคำตอบ" in page.locator("#feedback").inner_text()
        page.locator('[value="full"]').check()
        page.locator('[data-language="en"]').click()
        assert page.url.endswith("/survey/?lang=en")
        assert page.locator('[value="full"]').is_checked()
        page.locator("#next").click()
        assert "Git commit or merge" in page.locator("#choices").inner_text()
        page.locator('[value="live"]').check()
        page.locator("#back").click()
        assert page.locator('[value="full"]').is_checked()
        page.locator("#next").click()
        assert page.locator('[value="live"]').is_checked()
        page.locator("#next").click()
        page.locator('[value="medium"]').check()
        page.locator("#next").click()
        for choice in ("assets", "agents", "discord", "budget"):
            page.locator(f'[value="{choice}"]').click()
        assert page.locator("#choices :checked").count() == 3
        assert "three" in page.locator("#feedback").inner_text()
        page.locator('[value="none"]').check()
        assert page.locator("#choices :checked").count() == 1
        for choice in ("restore", "permissions"):
            page.locator(f'[value="{choice}"]').check()
        assert not page.locator('[value="none"]').is_checked()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.route(url + ENDPOINT, flaky_connection)
        page.context.add_cookies([{"name": "test_cookie", "value": "omit", "url": url}])
        page.locator("#next").click()
        pw.expect(page.locator("#feedback")).to_contain_text("Try sending")
        page.locator("#next").click()
        page.get_by_text("Copy survey link").wait_for()
        assert len(attempts) == 2 and attempts[0][0] == attempts[1][0]
        for data, headers in attempts:
            assert set(data) == {"receipt", "hosting", "handoff", "storage", "priorities"}
            assert not {"cookie", "authorization"}.intersection(headers)
        page.reload()
        page.get_by_text("Copy survey link").wait_for()
        assert page.locator("#surveyForm").is_hidden()

        page.set_viewport_size({"width": 1180, "height": 850})
        page.goto(url + "/#token=" + survey_owner["token"])
        page.locator("#profile").click()
        page.locator("#fields .team-link").click()
        page.get_by_role("button", name="Survey results").click()
        pw.expect(page.locator(".survey-total")).to_contain_text("1 response")
        assert page.locator(".survey-tally").count() == 4
        assert page.locator(".survey-count progress").count() == 24
        assert page.locator("#modal").evaluate("el => el.scrollWidth <= el.clientWidth")
        page.locator(".survey-total").get_by_text("ไทย", exact=True).click()
        assert "1 คำตอบ" in page.locator(".survey-total").inner_text()
        assert "อยากให้เพื่อนรับงานต่อแบบไหน" in page.locator(".survey-summary").inner_text()
        if directory := os.environ.get("ANGYSYNC_SHOTS"):
            page.locator("#modal").screenshot(path=Path(directory) / "survey-results.png")
        with page.expect_download() as export:
            page.get_by_role("button", name="ดาวน์โหลด CSV").click()
        report = export.value
        assert report.suggested_filename == "angysync-workspace-survey.csv"
        with Path(report.path()).open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        assert len(rows) == 24
        assert "ฝากทั้งโปรเจกต์" in rows[0]["label"]
        assert {row["responses"] for row in rows} == {"1"}
        assert {row["choice"] for row in rows if row["votes"] == "1"} == {
            "full",
            "live",
            "medium",
            "restore",
            "permissions",
        }
        for language, button, label in [
            ("简体中文", "下载 CSV", "整个项目"),
            ("日本語", "CSV をダウンロード", "プロジェクト全体"),
        ]:
            page.locator(".survey-total").get_by_text(language, exact=True).click()
            assert label in page.locator(".survey-summary").inner_text()
            with page.expect_download() as translated:
                page.get_by_role("button", name=button).click()
            with Path(translated.value.path()).open(encoding="utf-8-sig", newline="") as file:
                report_rows = list(csv.DictReader(file))
            assert label in report_rows[0]["label"]
            keys = ("question", "choice", "votes", "responses")
            assert [[row[k] for k in keys] for row in report_rows] == [
                [row[k] for k in keys] for row in rows
            ]
        assert not errors and not outside
        browser.close()
