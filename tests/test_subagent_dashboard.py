"""Real dashboard rendering of child work and live updates at two viewport sizes."""

import os

import httpx
import pytest
from conftest import auth, start
from test_exchanges import send
from test_network import live  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")
from test_dashboard import shot  # noqa: E402


def test_nested_subagents(live):  # noqa: F811
    url, env = live
    with httpx.Client(base_url=url, trust_env=False) as api, pw.sync_playwright() as p:
        owner = api.post(
            "/v1/workspaces",
            headers=auth(env["ANGYSYNC_ADMIN_KEY"]),
            json={"name": "Studio Orbit", "display": "Mai"},
        ).json()
        first = start(
            api, owner, "Build a model viewer", agent="Codex", source="mcp", device="Studio"
        )
        start(api, owner, "Plan a material library", agent="Codex", source="mcp", device="Studio")
        for ref, agent, task, status, progress in [
            ("qa", "Reviewer", "Check keyboard navigation", "running", "Testing the focus order"),
            (
                "a11y",
                "Explorer",
                "Inspect screen reader labels",
                "completed",
                "Reviewed 12 controls",
            ),
        ]:
            send(
                api,
                owner,
                first,
                "subagents",
                ref=ref,
                agent=agent,
                task=task,
                status=status,
                progress=progress,
            ).raise_for_status()
        errors = []
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        desktop, phone = [
            browser.new_page(viewport={"width": w, "height": h})
            for w, h in ((1366, 900), (360, 780))
        ]
        for page in (desktop, phone):
            page.set_default_timeout(12000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url + "/#token=" + owner["token"])
            page.locator("#network .subagent").first.wait_for()
            assert page.locator("#network .agent-node").count() == 2
            assert page.locator("#network .subagents").count() == 1
            route = page.locator("#network .route").filter(
                has=page.locator(f'.agent-node[data-job="{first}"]')
            )
            assert route.locator(".subagent").count() == 2
            assert "Check keyboard navigation" in route.inner_text()
            assert "Testing the focus order" in route.inner_text()
            assert "Completed" in route.inner_text()
            assert (
                route.locator(".subagent").first.bounding_box()["y"]
                > route.locator(".agent-node").bounding_box()["y"]
            )
            assert page.locator("#network").evaluate("n => n.scrollWidth <= n.clientWidth")
            shot(page, "subagents" if page == desktop else "subagents-mobile")
        desktop.locator("#network .subagents summary").press("Enter")
        desktop.locator("#network .subagent").first.wait_for(state="hidden")
        send(
            api,
            owner,
            first,
            "subagents",
            ref="qa",
            status="blocked",
            progress="Missing <img> asset",
        ).raise_for_status()
        phone.locator("#network .blocked").wait_for()
        desktop.locator("#network .blocked").wait_for(state="attached")
        assert desktop.locator("#network .subagent").first.is_hidden()
        desktop.locator("#network .subagents summary").click()
        assert desktop.locator("#network .subagent").first.is_visible()
        assert not desktop.locator(".subagent img").count()
        assert "Missing <img> asset" in desktop.locator("#network").inner_text()
        desktop.locator('[data-view="work"]').click()
        assert desktop.locator(f'#cards [data-job="{first}"] .subagent').count() == 2
        send(api, owner, first, "finish").raise_for_status()
        phone.locator("#network .subagents").wait_for(state="detached")
        phone.locator("#workLog").click()
        phone.locator(".work-update.finished .subagent .stopped").wait_for()
        assert not errors
        browser.close()
