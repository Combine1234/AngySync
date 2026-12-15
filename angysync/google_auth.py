"""Google sign-in with optional private workspaces for first-time users."""

import json
import secrets
import sqlite3

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field, SecretStr

from . import accounts
from .google_identity import GoogleConfig, configuration, verify
from .room import Body, create_home
from .store import Auth, Session, check_browser, digest, session_cookie

router = APIRouter(prefix="/v1/auth/google", tags=["Accounts"])
CHALLENGE_SECONDS = 600
_DISABLED = "Google sign-in is not enabled at this address."
_AGAIN = "Your Google sign-in request expired. Please try again."
_CONFLICT = "This membership or Google account is already linked."
_UNLINKED = (
    "This Google account is not linked yet. Join with an invite or sign in first, "
    "then link Google in your profile."
)


class Proof(Body):
    nonce: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    credential: SecretStr = Field(min_length=1, max_length=16384)


class Confirmation(Body):
    current: SecretStr | None = Field(default=None, min_length=1, max_length=256)


def _config(request: Request):
    check_browser(request)
    config = configuration(request)
    if not config:
        raise HTTPException(404, _DISABLED)
    if request.headers.get("origin") != config.origin:
        raise HTTPException(403, "The sign-in origin does not match this workspace")
    return config


def _key(config: GoogleConfig, nonce: str, cookie: str, binding: str):
    return digest(json.dumps([config.origin, config.client_id, nonce, cookie, binding]))


def _challenge(request, response, config, binding):
    store = request.app.state.store
    name = session_cookie(request) + "-google"
    browser = request.cookies.get(name) or secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    with store.db(write=True) as db:
        now = store.clock()
        db.execute("DELETE FROM google_challenges WHERE expires<=?", (now,))
        if db.execute("SELECT count(*) FROM google_challenges").fetchone()[0] >= 2048:
            raise HTTPException(429, "Sign-in is busy. Try again shortly.")
        db.execute(
            "INSERT INTO google_challenges(digest,expires) VALUES(?,?)",
            (_key(config, nonce, browser, binding), now + CHALLENGE_SECONDS),
        )
    response.set_cookie(
        name,
        browser,
        max_age=CHALLENGE_SECONDS,
        secure=name.startswith("__Host-"),
        httponly=True,
        samesite="strict",
        path="/",
    )
    return {"client_id": config.client_id, "nonce": nonce}


def _identity(request, config, proof, binding):
    store = request.app.state.store
    browser = request.cookies.get(session_cookie(request) + "-google")
    if not browser:
        raise HTTPException(403, _AGAIN)
    # Consume once, including on failed verification. Never hold a database lock
    # during a network call or allow a sign-in challenge to authorize linking.
    with store.db(write=True) as db:
        used = db.execute(
            "DELETE FROM google_challenges WHERE digest=? AND expires>?",
            (_key(config, proof.nonce, browser, binding), store.clock()),
        ).rowcount
    if used != 1:
        raise HTTPException(403, _AGAIN)
    buckets = accounts._limit(store, request, None)
    identity = verify(
        request.app.state.google_keys, proof.credential, config.client_id, proof.nonce
    )
    return identity, buckets


def _password(s: Session):
    row = s.db.execute("SELECT password_hash FROM accounts WHERE member=?", (s.member,)).fetchone()
    return row[0] if row else None


def _binding(access, password):
    return "link/" + digest(access.token) + "/" + (password or "")


def _signup_enabled(store):
    # A private operator setting. Existing self-hosted rooms remain invite-only.
    return (store.root / "google-signup.enabled").is_file()


def _link_identity(db, member, identity, now):
    try:
        db.execute(
            "INSERT INTO google_identities(member,subject,email_hint,created) VALUES(?,?,?,?)",
            (member, identity.subject, identity.email_hint, now),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, _CONFLICT) from exc


@router.get("")
def availability(request: Request):
    enabled = configuration(request) is not None
    return {
        "enabled": enabled,
        "invite_only": not (enabled and _signup_enabled(request.app.state.store)),
    }


@router.post("/start")
def start(request: Request, response: Response):
    return _challenge(request, response, _config(request), "login")


@router.post("/login")
def login(body: Proof, request: Request, response: Response):
    identity, buckets = _identity(request, _config(request), body, "login")
    store = request.app.state.store
    # BEGIN IMMEDIATE serializes simultaneous first logins. The room, its owner,
    # Google identity and browser session must either all commit or all roll back.
    with store.db(write=True) as db:
        now = store.clock()
        row = db.execute(
            """SELECT m.id,m.digest,m.revoked FROM google_identities g JOIN members m ON m.id=g.member
               WHERE g.subject=?""",
            (identity.subject,),
        ).fetchone()
        if row:
            if row["revoked"] is not None:
                raise HTTPException(403, _UNLINKED)
            member, member_digest = row["id"], row["digest"]
            db.execute(
                "UPDATE google_identities SET email_hint=? WHERE member=?",
                (identity.email_hint, member),
            )
        else:
            if not _signup_enabled(store):
                raise HTTPException(403, _UNLINKED)
            display = identity.given_name or "Member-" + secrets.token_hex(3)
            owner = create_home(db, "My workspace", display, now)
            member, member_digest = owner["id"], digest(owner["token"])
            _link_identity(db, member, identity, now)
        accounts._clear_limit(db, buckets)
        accounts.begin_session(db, request, response, member, member_digest, now)
    return {"member": member} if row else {"member": member, "created": True}


@router.post("/link/start")
def start_link(body: Confirmation, access: Auth, request: Request, response: Response):
    config = _config(request)
    password = accounts.confirm_password(access, request, body.current)
    return _challenge(request, response, config, _binding(access, password))


@router.post("/link")
def link(body: Proof, access: Auth, request: Request):
    config = _config(request)
    with access.session() as s:
        password = _password(s)
    identity, buckets = _identity(request, config, body, _binding(access, password))
    with access.session(write=True) as s:
        if _password(s) != password:
            raise HTTPException(403, _AGAIN)
        _link_identity(s.db, s.member, identity, s.now)
        accounts._clear_limit(s.db, buckets)
    return {"linked": True, "email_hint": identity.email_hint}


@router.post("/unlink")
def unlink(body: Confirmation, access: Auth, request: Request, response: Response):
    # Members may remove an existing link even if the operator turned Google off.
    check_browser(request)
    password = accounts.confirm_password(access, request, body.current)
    if not password:
        raise HTTPException(409, "Set up a password before unlinking Google.")
    with access.session(write=True) as s:
        if _password(s) != password:
            raise HTTPException(409, "Password already changed. Sign in again.")
        if not s.db.execute("DELETE FROM google_identities WHERE member=?", (s.member,)).rowcount:
            raise HTTPException(409, "No Google account is linked.")
        s.db.execute("DELETE FROM browser_sessions WHERE member=?", (s.member,))
    if access.browser:
        accounts._expire(request, response)
    return {"linked": False}
