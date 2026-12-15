"""Real dashboard flows. Run with uv run --group browser pytest tests/test_dashboard.py."""

import os
from pathlib import Path

import pytest
from test_host import running_host
from test_network import command, live  # noqa: F401

from angysync.bridge import Keeper
from angysync.client import Binding, Client

pw = pytest.importorskip("playwright.sync_api")


def shot(page, name):
    if os.environ.get("ANGYSYNC_SHOTS"):
        folder = Path(os.environ["ANGYSYNC_SHOTS"])
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(folder / (name + ".png")))


def test_private_host_owner_and_guest(tmp_path):
    settings = tmp_path / "settings"
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANGYSYNC_")}
    env.update(ANGYSYNC_HOME=str(settings), PYTHONUTF8="1")
    errors = []
    with running_host(env, tmp_path) as url, pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        owner = browser.new_page(viewport={"width": 1170, "height": 760})
        guest = browser.new_page(viewport={"width": 360, "height": 760})
        for page in (owner, guest):
            page.set_default_timeout(15000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.add_init_script(
                """Object.defineProperty(navigator, "clipboard", {
                    value: {writeText: async text => { window.copied = text }}
                })"""
            )
        token = command(tmp_path, env, "--local", "token")
        owner.goto(url + "/#token=" + token)
        owner.locator("#agentMap").wait_for()
        assert "#" not in owner.url
        owner.locator("[data-mode=create][hidden]").wait_for(state="attached")
        owner.locator("#connectAgent").click()
        owner.locator(".manual-mcp summary").click()
        assert "angysync --local mcp" in owner.locator("#fields").inner_text()
        owner.locator(".owner-access summary").click()
        assert "angysync host --rotate-owner" in owner.locator("#fields").inner_text()
        assert token not in owner.locator("#fields").inner_text()
        owner.locator("#close").click()
        guest.goto(command(tmp_path, env, "--local", "invite", "--link"))
        guest.locator("#displayField").wait_for()
        guest.locator("[data-mode=create][hidden]").wait_for(state="attached")
        assert "#" not in guest.url
        guest.locator('[name="display"]').fill("Guest")
        guest.locator("#connect").click()
        guest.get_by_role("button", name="Set up sign-in").wait_for()
        assert not guest.locator("#fields input[readonly]").count()
        guest.get_by_role("button", name="Copy for Codex").click()
        guest.locator(".pair-panel [role=status]").get_by_text("Copied.", exact=False).wait_for()
        prompt = guest.evaluate("window.copied")
        assert url + "/connect/codex#pair_" in prompt and "--codex" in prompt
        assert "angy_" not in prompt and "join_" not in prompt
        assert "agent receive" in prompt and "report_progress" in prompt
        guest.get_by_role("button", name="Copy link only").click()
        guest.get_by_role("button", name="Copy link only").wait_for()
        copied_link = guest.evaluate("window.copied")
        assert copied_link in prompt
        pairing = guest.request.post(
            url + "/v1/agent-pair", data={"code": copied_link.partition("#")[2], "agent": "Codex"}
        )
        assert pairing.status == 201
        guest.get_by_role("button", name="View on Agent map").click()
        assert "Guest / Codex" in guest.locator("#selection").inner_text()
        guest.locator(".inspect").click()
        guest.get_by_role("button", name="Disconnect agent").click()
        guest.locator(".agent-node").wait_for(state="detached")
        assert (
            guest.request.get(
                url + "/v1/state", headers={"Authorization": "Bearer " + pairing.json()["token"]}
            ).status
            == 401
        )
        guest.locator("#connectAgent").click()
        guest.locator(".manual-mcp summary").click()
        assert "angysync --local" not in guest.locator("#fields").inner_text()
        guest.get_by_role("button", name="Copy angysync connect", exact=False).click()
        assert guest.evaluate("window.copied") == "angysync connect --server " + url
        assert guest.locator("#modal").evaluate("el => el.scrollWidth <= el.clientWidth")
        guest.locator("#close").click()
        guest.locator("#roster").click()
        assert not guest.locator(".roster-item .remove").count()
        guest.locator("#close").click()
        owner.locator("#roster").get_by_text("2 members").wait_for()
        owner.locator("#roster").click()
        owner.get_by_role("button", name="Remove Guest").click()
        owner.get_by_role("button", name="Cancel").click()
        owner.get_by_role("button", name="Remove Guest").click()
        owner.get_by_role("button", name="Remove member", exact=True).click()
        guest.locator("#gate").wait_for()
        assert not guest.evaluate("sessionStorage.getItem('angysync.member')")
        assert not errors
        browser.close()


def test_terminal_entry_and_sidebar(live):  # noqa: F811
    url, env = live
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        page = browser.new_page(viewport={"width": 360, "height": 760})
        page.set_default_timeout(10000)
        errors, requests = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("request", lambda request: requests.append(request.url))
        # Don't touch the user's real clipboard or copy a credential.
        page.add_init_script(
            """Object.defineProperty(navigator, "clipboard", {
                value: {writeText: async text => { window.copiedCommand = text }}
            })"""
        )
        page.goto(url)
        page.evaluate("document.fonts.ready")
        assert page.evaluate("""document.fonts.check('600 23px "Pixelify Sans"')""")
        assert url + "/vendor/pixelify-sans-latin.woff2" in requests
        assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(0, 0, 0)"
        assert page.locator("#passwordLogin").is_visible()
        page.locator("#tokenMode").click()
        page.locator('[name="key"]').fill("not-a-real-credential")
        page.locator("#copyCommand").click()
        assert page.evaluate("window.copiedCommand") == "angysync token"
        page.locator("#guide").click()
        assert (
            page.get_by_role("button", name="Run locally").get_attribute("aria-pressed") == "true"
        )
        assert "angysync --local open" in page.locator("#modal").inner_text()
        assert page.locator("#modal").evaluate("el => el.scrollWidth <= el.clientWidth")
        page.get_by_role("button", name="Use a service").click()
        assert "Join your team" in page.locator("#modal").inner_text()
        assert "angysync host" not in page.locator("#modal").inner_text()
        page.get_by_text("Optional member CLI", exact=True).click()
        assert "angysync connect" in page.locator("#modal").inner_text()
        page.keyboard.press("Escape")
        page.locator("#otherMode").click()
        assert page.locator('[data-mode="join"]').get_attribute("aria-current") == "page"
        assert page.locator('[name="key"]').input_value() == ""
        assert page.locator("#commandStep").is_hidden()
        assert page.locator("#displayField").is_visible()
        page.locator("#otherMode").click()
        assert page.locator("#passwordLogin").is_visible()
        page.locator("#tokenMode").click()
        assert page.locator("#commandStep").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        created = page.request.post(
            url + "/v1/workspaces",
            headers={"Authorization": "Bearer " + env["ANGYSYNC_ADMIN_KEY"]},
            data={"name": "ห้องทำงาน" + "x" * 50, "display": "ใหม่"},
        )
        assert created.status == 201
        page.locator('[name="key"]').fill(created.json()["token"])
        page.locator("#connect").click()
        page.locator("#agentMap").wait_for()
        assert page.locator("#message").is_hidden()
        assert page.locator("#network .empty-network").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#menu").click()
        assert page.locator("#navClose").evaluate("e => e === document.activeElement")
        assert page.locator(".main").evaluate("e => e.inert")
        page.keyboard.press("Escape")
        assert page.locator("#menu").evaluate("e => e === document.activeElement")
        page.locator("#menu").click()
        page.set_viewport_size({"width": 1260, "height": 760})
        # Desktop CSS can hide the backdrop before the media-query handler runs.
        page.locator("#shade[hidden]").wait_for(state="attached")
        assert not page.locator(".main").evaluate("e => e.inert")
        page.locator("#navClose").click()
        assert page.locator("#nav").is_hidden()
        page.locator("#menu").click()
        assert page.locator("#nav").is_visible()
        assert page.locator("#rail").is_hidden()
        page.locator('[data-view="room"]').click()
        assert page.locator("#rail").is_visible()
        assert all(request.startswith(url + "/") for request in requests)
        assert not errors
        browser.close()


def test_workspace_dashboard(live, tmp_path):  # noqa: F811
    url, env = live
    errors = []
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        a = browser.new_page(viewport={"width": 1380, "height": 856})
        b = browser.new_page(viewport={"width": 390, "height": 844})
        a.add_init_script(
            """Object.defineProperty(navigator, "clipboard", {
                value: {writeText: async text => { window.copiedLink = text }}
            })"""
        )
        for page in (a, b):
            page.set_default_timeout(20000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url)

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
        assert a.locator("#fields input").get_attribute("type") == "password"
        a.get_by_role("button", name="Show invite code").click()
        assert a.locator("#fields input").get_attribute("type") == "text"
        a.get_by_role("button", name="Hide invite code").click()
        assert a.locator("#fields input").get_attribute("type") == "password"
        a.get_by_text("Copy invite link", exact=True).click()
        invite_url = a.evaluate("window.copiedLink")
        assert invite_url == url + "/#invite=" + invite
        b.goto(invite_url)
        b.locator("#displayField").wait_for()
        assert "#" not in b.url
        assert b.locator('[name="key"]').input_value() == invite
        b.locator('[name="display"]').fill("Beam")
        b.locator("#connect").click()
        b.locator("#modal[open], #loginError:not(:empty)").wait_for()
        assert not b.locator("#loginError").inner_text()
        b.locator("#close").click()
        a.locator('[data-view="room"]').click()
        b.locator("#menu").click()
        b.locator('[data-view="room"]').click()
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
        a.get_by_label("What are you working on?").fill("Prepare scene models")
        a.locator("#fields textarea").fill("assets/scene.blend")
        a.locator("#submit").click()
        a.locator("#cards .job").wait_for()
        b.locator("#menu").click()
        b.locator('[data-view="work"]').click()
        b.locator("#action").click()
        b.get_by_label("What are you working on?").fill("Tune studio lighting")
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


def test_agent_map_and_task_exchanges(live, tmp_path):  # noqa: F811
    url, env = live
    credentials = []

    def connect(token):
        client = Client(Binding(tmp_path, url, token))
        credentials.append(client)
        return client

    admin = connect(env["ANGYSYNC_ADMIN_KEY"])
    mai = connect(admin.post("/workspaces", name="Studio Orbit", display="Mai")["token"])

    def guest(name):
        return connect(
            admin.post("/join", display=name, invite=mai.post("/invites")["invite"])["token"]
        )

    beam, nira = guest("Beam"), guest("Nira")

    def task(client, agent, device, title, model, mode, path, source="mcp"):
        job = client.post(
            "/jobs", title=title, agent=agent, device=device, model=model, mode=mode, source=source
        )["id"]
        if path:
            client.post(f"/jobs/{job}/claim", paths=[path])
        return job

    api = task(
        mai, "Codex", "Studio PC", "Build the upload API", "GPT-5", "Build", "src/api/uploads.py"
    )
    plan = task(
        mai, "Gemini CLI", "Studio PC", "Review storage limits", "Gemini Pro", "Review", None, "cli"
    )
    ui = task(
        beam,
        "Claude Code",
        "MacBook Pro",
        "Design the file browser",
        "Sonnet",
        "Plan",
        "web/files.tsx",
    )
    tests = task(
        nira,
        "Codex",
        "Linux laptop",
        "Test resumable uploads",
        "GPT-5",
        "Test",
        "tests/uploads.py",
        "codex-hook",
    )
    agent = Keeper(mai)
    agent.sync_plan(api)
    Keeper(beam).sync_plan(ui)
    agent.sync_plan(api)
    q = nira.post(
        f"/jobs/{tests}/ask", to=api, text="How do we resume an interrupted upload?", via="mcp"
    )
    mai.post(
        f"/jobs/{api}/answer",
        question=q["id"],
        text="Read the saved offset, then send the next chunk.",
        via="mcp",
    )
    q = mai.post(
        f"/jobs/{api}/ask",
        to=ui,
        text="Can the file browser show progress for each upload?",
        via="mcp",
    )
    errors = []
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)
        desktop = browser.new_page(viewport={"width": 1440, "height": 960})
        mobile = browser.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
        for page, client in [(desktop, mai), (mobile, beam)]:
            page.set_default_timeout(12000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url + "/#token=" + client.binding.token)
            page.locator(".wires .exchange-wire").first.wait_for(state="attached")
            assert page.locator("#message").is_hidden()
            assert page.locator(".owner-node").count() == 3
            assert page.locator(".agent-node").count() == 4
            assert page.locator(".route-wire").count() == (8 if page == desktop else 4)
            assert page.locator("#recent .exchange-row").count() == 3
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.locator("#agentMap").evaluate("e => e.scrollWidth <= e.clientWidth")
        assert desktop.locator(".wires .packet").count() == 1
        assert mobile.locator(".wires .packet").count() == 0
        assert mobile.locator("#questionCount").text_content() == "1"
        shot(desktop, "agent-map")
        shot(mobile, "agent-map-mobile")
        assert "Beam / Claude Code" in desktop.locator(".chosen-exchange").inner_text()
        desktop.locator(".chosen-exchange").click()
        assert "progress for each upload" in desktop.locator("#fields").inner_text()
        desktop.keyboard.press("Escape")
        desktop.locator(f'.agent-node[data-job="{tests}"]').focus()
        desktop.keyboard.press("Enter")
        assert "Nira / Codex" in desktop.locator("#selection").inner_text()
        desktop.locator(".inspect").click()
        info = desktop.locator("#fields").inner_text()
        assert "Linux laptop" in info and "tests/uploads.py" in info and "Codex hook" in info
        desktop.keyboard.press("Escape")
        desktop.locator("#navClose").click()
        desktop.locator("#menu").click()
        assert beam.get("/exchanges")["exchanges"][0]["status"] == "waiting"
        mobile.locator("#recent .exchange-row").first.click()
        mobile.get_by_label("Public reply").fill("Yes, each row will show its own progress.")
        mobile.locator("#submit").click()
        desktop.locator("#recent").get_by_text("Yes, each row", exact=False).wait_for()
        assert "Nira / Codex" in desktop.locator("#selection").inner_text()
        assert mai.get("/exchanges")["exchanges"][0]["reply_via"] == "web"
        desktop.locator("#askAgent").click()
        assert desktop.get_by_label("Send to").input_value() == tests
        desktop.get_by_label("Your task").select_option(plan)
        desktop.get_by_label("Question", exact=True).fill("Limit test? <script>fail()</script>")
        desktop.locator("#submit").click()
        desktop.locator("#recent").get_by_text("Limit test?", exact=False).wait_for()
        assert not desktop.locator("#recent script").count()
        assert nira.post(f"/jobs/{tests}/receive")["questions"][0]["sender"] == plan
        nira.post(f"/jobs/{tests}/finish")
        desktop.locator(f'.agent-node[data-job="{tests}"]').wait_for(state="detached")
        desktop.locator("#historyLog").click()
        desktop.locator(".exchange-history .exchange-row").first.click()
        assert "Closed" in desktop.locator("#modal").inner_text()
        assert desktop.locator("#submit").is_hidden()
        desktop.keyboard.press("Escape")
        desktop.locator("#startMap").click()
        desktop.get_by_label("What are you working on?").fill("Prepare a prototype")
        desktop.locator(".origin-fields summary").click()
        desktop.locator("[name=agent]").fill("ChatGPT")
        desktop.locator("[name=device]").fill("แท็บเล็ต")
        desktop.locator("[name=mode]").fill("Research")
        desktop.locator("#submit").click()
        desktop.locator("#selection").get_by_text("Mai / ChatGPT").wait_for()
        assert "แท็บเล็ต" in desktop.locator("#selection").inner_text()
        assert "Research" in desktop.locator("#selection").inner_text()
        assert not errors
        browser.close()
    for client in credentials:
        client.close()
