"""Browser integration with a test account chooser and actual server-side JWT checks."""

import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from conftest import auth, invite, workspace
from test_accounts import LOGIN, PASS, enroll
from test_google_auth import configure, issuer  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")

# Only the external script is replaced. The iframe, nonce cookie, signature
# verification, membership checks and device sessions all run through the app.
SDK = """
window.google = {accounts: {id: {
    initialize(config) {
        if (this.options || config.auto_select || !config.nonce || config.ux_mode !== "popup")
            throw Error("Unexpected Google initialization");
        this.options = config;
    },
    renderButton(element, button) {
        const choice = document.createElement("button");
        choice.innerText = "Choose test account";
        choice.lang = button.locale;
        choice.onclick = async () => {
            const credential = await window.signTestIdentity(this.options.nonce);
            this.options.callback({credential});
        };
        element.append(choice);
    }
}}};
"""


@pytest.fixture
def origin(api):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        configure(api.app.state.store.root, url)
        server = uvicorn.Server(uvicorn.Config(api.app, log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            yield url
        finally:
            server.should_exit = True
            thread.join(timeout=8)
            assert not thread.is_alive()


@pytest.fixture
def pages(issuer):  # noqa: F811
    errors = []
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("ANGYSYNC_BROWSER") or None)

        def create(width=1280, *, offline=False):
            page = browser.new_page(viewport={"width": width, "height": 880}, locale="en")
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.expose_function("signTestIdentity", issuer)
            page.route(
                "https://accounts.google.com/gsi/client*",
                lambda route: (
                    route.abort()
                    if offline
                    else route.fulfill(content_type="application/javascript", body=SDK)
                ),
            )
            return page

        yield create
        browser.close()
        assert not errors


def chooser(page):
    return page.frame_locator("iframe.google-button").get_by_role(
        "button", name="Choose test account"
    )


def account_shot(page, name):
    if not os.getenv("ANGYSYNC_SHOTS"):
        return
    folder = Path(os.environ["ANGYSYNC_SHOTS"])
    folder.mkdir(parents=True, exist_ok=True)
    # Keep the account controls legible and omit the unrelated agent panel and host address.
    bounds = page.locator("#modal").bounding_box()
    profile = page.locator(".sign-profile").bounding_box()
    bounds["height"] = profile["y"] + profile["height"] - bounds["y"]
    page.screenshot(path=folder / (name + ".png"), clip=bounds)


def test_google_signup_creates_private_home_once_without_invitation(api, origin, pages):
    (api.app.state.store.root / "google-signup.enabled").touch()
    page = pages(360)
    page.goto(origin)
    page.locator("#gateLanguage").select_option("th")
    page.locator("#entryInfo").get_by_text("พื้นที่ทำงานส่วนตัว", exact=False).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    chooser(page).click()
    page.locator("#agentMap").wait_for()
    page.locator("#subtitle").get_by_text("My workspace", exact=False).wait_for()
    assert not page.evaluate("sessionStorage.getItem('angysync.member')")
    assert not page.locator("#modal").is_visible()
    another = pages()
    another.goto(origin)
    chooser(another).click()
    another.locator("#agentMap").wait_for()
    another.locator("#profile").click()
    another.get_by_text("2 browser sessions", exact=False).wait_for()
    with api.app.state.store.db() as db:
        assert db.execute("SELECT count(*) FROM rooms").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM members").fetchone()[0] == 1


def test_google_invitation_link_sign_in_from_mobile_and_join_another_workspace(api, origin, pages):
    first = workspace(api, "RoboTarn Lab")
    page = pages()
    page.goto(origin)
    chooser(page).click()
    page.locator("#googleLogin").get_by_text("not linked yet", exact=False).wait_for()
    assert page.locator("#passwordSubmit").is_enabled()
    page.goto(origin + "/#invite=" + invite(api, first))
    page.locator("#login [name=display]").fill("Alex")
    page.locator("#connect").click()
    link = page.get_by_role("button", name="Link Google", exact=True)
    link.wait_for()
    assert "#" not in page.url
    assert not page.locator("iframe.google-button").count()
    account_shot(page, "google-link-invited")
    link.click()
    chooser(page).click()
    page.locator(".google-status").get_by_text("m•••@example.test", exact=False).wait_for()
    assert page.get_by_role("button", name="Unlink Google").count() == 0
    page.locator("#close").click()
    another = workspace(api, "Weekend Project", "Kai")
    phone = pages(360)
    phone.goto(origin + "/#invite=" + invite(api, another))
    phone.get_by_role("button", name="Sign in and keep this invite").click()
    phone.locator("#gateLanguage").select_option("th")
    assert chooser(phone).get_attribute("lang") == "th"
    assert phone.locator("iframe.google-button").get_attribute("title") == "เข้าสู่ระบบด้วย Google"
    assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth")
    phone.locator("#gateLanguage").select_option("en")
    chooser(phone).click()
    phone.locator("#modalTitle").get_by_text("Join project").wait_for()
    assert phone.locator("#modal").get_by_label("Display name").input_value() == "Alex"
    assert phone.get_by_label("Invite link or code").input_value().startswith("join_")
    assert not phone.evaluate("JSON.stringify(sessionStorage).includes('join_')")
    phone.locator("#submit").click()
    phone.locator("#subtitle").get_by_text("Weekend Project", exact=False).wait_for()
    assert not phone.evaluate("sessionStorage.getItem('angysync.member')")
    assert not phone.evaluate("document.cookie.includes('angysync_local_')")
    assert not phone.evaluate("JSON.stringify(sessionStorage).includes('eyJ')")
    phone.reload()
    phone.locator("#subtitle").get_by_text("Weekend Project", exact=False).wait_for()
    phone.locator("#menu").click()
    phone.locator("#profile").click()
    phone.get_by_text("1 browser session", exact=False).wait_for()
    phone.get_by_role("button", name="Sign out of this device").click()
    chooser(phone).wait_for()
    assert not phone.locator("#agentMap").is_visible()


def test_existing_password_account_unlink_and_disabled_fallback(api, origin, pages):
    owner = workspace(api)
    assert enroll(api, owner).is_success
    page = pages(1180, offline=True)
    page.goto(origin)
    page.get_by_text("The Google button could not load.", exact=False).wait_for()
    page.locator("#passwordLogin [name=username]").fill(LOGIN["username"])
    page.locator("#passwordLogin [name=password]").fill(PASS)
    page.locator("#passwordSubmit").click()
    page.locator("#profile").click()
    page.get_by_role("button", name="Link Google", exact=True).click()
    page.get_by_label("Current password").fill("wrong")
    page.locator("#submit").click()
    page.get_by_text("Current password is incorrect").wait_for()
    assert not page.locator("iframe.google-button").count()
    page.route(
        "https://accounts.google.com/gsi/client*",
        lambda route: route.fulfill(content_type="application/javascript", body=SDK),
    )
    page.get_by_label("Current password").fill(PASS)
    page.locator("#submit").click()
    chooser(page).click()
    page.locator(".google-status").wait_for()
    account_shot(page, "google-linked-profile")
    second = pages()
    second.goto(origin)
    chooser(second).click()
    second.locator("#profile").click()
    second.get_by_role("button", name="Unlink Google", exact=True).click()
    second.get_by_label("Current password").fill(PASS)
    second.locator("#submit").click()
    chooser(second).wait_for()
    page.reload()
    chooser(page).wait_for()
    (api.app.state.store.root / "google.json").unlink()
    page.reload()
    page.locator("#passwordLogin").wait_for()
    assert not page.locator("iframe.google-button").count()
    assert api.get("/v1/state", headers=auth(owner["token"])).is_success
