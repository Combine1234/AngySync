"""Invite-only password accounts attached to existing workspace memberships."""

import secrets
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field, SecretStr, field_validator

from .paths import public_text
from .room import Body
from .store import Auth, Store, check_browser, digest, issue, session_cookie

router = APIRouter(prefix="/v1/auth", tags=["Accounts"])
SESSION_SECONDS = 7 * 86400
MAX_SESSIONS = 12
_WINDOW = 300
_hash_slots = threading.BoundedSemaphore(4)


class Login(Body):
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=256)

    @field_validator("username")
    @classmethod
    def username_format(cls, value):
        name = public_text(unicodedata.normalize("NFKC", value))
        if not (3 <= len(name) <= 48 and any(c.isalnum() for c in name)) or any(
            not (c.isalnum() or c in "._-" or unicodedata.category(c).startswith("M")) for c in name
        ):
            raise ValueError("Use 3 to 48 letters, digits, periods, underscores or hyphens")
        return name


class Enroll(Login):
    password: SecretStr = Field(min_length=15, max_length=256)


class ChangePassword(Body):
    current: SecretStr = Field(min_length=1, max_length=256)
    password: SecretStr = Field(min_length=15, max_length=256)


@contextmanager
def _slot():
    if not _hash_slots.acquire(blocking=False):
        raise HTTPException(
            429, "Sign-in is busy. Try again shortly.", headers={"Retry-After": "3"}
        )
    try:
        yield
    finally:
        _hash_slots.release()


def _hash(secret: SecretStr) -> str:
    return Argon2id(
        salt=secrets.token_bytes(16), length=32, iterations=2, lanes=1, memory_cost=19456
    ).derive_phc_encoded(secret.get_secret_value().encode("utf-8"))


def _matches(value: SecretStr, encoded: str | None) -> bool:
    if not encoded:
        _hash(value)  # Unknown usernames still perform the same password work.
        return False
    try:
        Argon2id.verify_phc_encoded(value.get_secret_value().encode("utf-8"), encoded)
    except (InvalidKey, ValueError):
        return False
    return True


def _limit(store: Store, request: Request, username_key: str) -> tuple[str, str]:
    """Reserve attempts before hashing. Keep personal labels out of the limits table."""
    peer = request.client.host if request.client else "unknown"
    if store.public_url and peer in {"127.0.0.1", "::1"}:
        peer = request.headers.get("cf-connecting-ip", peer)
    subject = digest("user/" + username_key)
    network = digest("peer/" + peer)
    now = store.clock()
    with store.db(write=True) as db:
        db.execute("DELETE FROM login_limits WHERE expires<=?", (now,))
        for bucket, limit in ((subject, 10), (network, 50), ("total", 250)):
            row = db.execute(
                """INSERT INTO login_limits(bucket,attempts,expires) VALUES(?,1,?)
                   ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1
                   RETURNING attempts,expires""",
                (bucket, now + _WINDOW),
            ).fetchone()
            if row["attempts"] > limit:
                raise HTTPException(
                    429,
                    "Too many attempts. Try again later.",
                    headers={"Retry-After": str(max(1, int(row["expires"] - now) + 1))},
                )
    return subject, network


def _clear_limit(db, buckets):
    db.execute("DELETE FROM login_limits WHERE bucket=?", (buckets[0],))
    db.execute(
        "UPDATE login_limits SET attempts=max(0,attempts-1) WHERE bucket IN (?, 'total')",
        (buckets[1],),
    )


@router.post("/account", status_code=201)
def enroll(body: Enroll, access: Auth):
    """A member can enable password sign-in once. Membership and work are preserved."""
    with access.session() as s:
        if s.db.execute("SELECT 1 FROM accounts WHERE member=?", (s.member,)).fetchone():
            raise HTTPException(409, "This membership already has a sign-in account")
    with _slot():
        hashed = _hash(body.password)
    with access.session(write=True) as s:
        try:
            s.db.execute(
                """INSERT INTO accounts(member,username,username_key,password_hash,changed)
                   VALUES(?,?,?,?,?)""",
                (s.member, body.username, body.username.casefold(), hashed, s.now),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "That username or membership already has an account") from exc
        return {"username": body.username, "member": s.member}


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    """Begin a browser session without sending the member's API key to that device."""
    check_browser(request)
    store: Store = request.app.state.store
    key = body.username.casefold()
    with _slot():
        buckets = _limit(store, request, key)
        with store.db() as db:
            row = db.execute(
                """SELECT a.member,a.username,a.password_hash,m.digest FROM accounts a
                   JOIN members m ON m.id=a.member WHERE a.username_key=? AND m.revoked IS NULL""",
                (key,),
            ).fetchone()
        if not _matches(body.password, row["password_hash"] if row else None):
            raise HTTPException(401, "Incorrect username or password")
    token = issue("session")
    cookie = session_cookie(request)
    with store.db(write=True) as db:
        now = store.clock()
        # A reset, revocation or owner rotation wins over an in-flight login.
        if not db.execute(
            """SELECT 1 FROM accounts a JOIN members m ON a.member=m.id WHERE m.id=?
               AND m.revoked IS NULL AND m.digest=? AND a.password_hash=?""",
            (row["member"], row["digest"], row["password_hash"]),
        ).fetchone():
            raise HTTPException(401, "Incorrect username or password")
        _clear_limit(db, buckets)
        db.execute("DELETE FROM browser_sessions WHERE expires<=?", (now,))
        if previous := request.cookies.get(cookie):
            db.execute("DELETE FROM browser_sessions WHERE digest=?", (digest(previous),))
        db.execute(
            """DELETE FROM browser_sessions WHERE digest IN (
               SELECT digest FROM browser_sessions WHERE member=?
               ORDER BY created DESC,rowid DESC LIMIT -1 OFFSET ?)""",
            (row["member"], MAX_SESSIONS - 1),
        )
        db.execute(
            """INSERT INTO browser_sessions(digest,member,member_digest,created,expires)
               VALUES(?,?,?,?,?)""",
            (digest(token), row["member"], row["digest"], now, now + SESSION_SECONDS),
        )
    response.set_cookie(
        cookie,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=cookie.startswith("__Host-"),
        path="/",
    )
    return {"username": row["username"], "member": row["member"]}


@router.get("/session")
def session(access: Auth):
    """Describe this login without returning a reusable credential."""
    with access.session() as s:
        row = s.db.execute("SELECT username FROM accounts WHERE member=?", (s.member,)).fetchone()
        count = s.db.execute(
            """SELECT count(*) FROM browser_sessions b JOIN members m ON m.id=b.member
               WHERE b.member=? AND b.member_digest=m.digest AND b.expires>?""",
            (s.member, s.now),
        ).fetchone()[0]
        return {
            "member": s.member,
            "username": row["username"] if row else None,
            "browser": access.browser,
            "devices": count,
        }


def _expire(request: Request, response: Response):
    name = session_cookie(request)
    response.delete_cookie(
        name, path="/", secure=name.startswith("__Host-"), httponly=True, samesite="strict"
    )


@router.post("/logout")
def logout(request: Request, response: Response):
    check_browser(request)
    if token := request.cookies.get(session_cookie(request)):
        with request.app.state.store.db(write=True) as db:
            db.execute("DELETE FROM browser_sessions WHERE digest=?", (digest(token),))
    _expire(request, response)
    return {"signed_out": True}


@router.post("/logout-all")
def logout_all(access: Auth, request: Request, response: Response):
    with access.session(write=True) as s:
        s.db.execute("DELETE FROM browser_sessions WHERE member=?", (s.member,))
    if access.browser:
        _expire(request, response)
    return {"signed_out": True}


@router.post("/password")
def change_password(body: ChangePassword, access: Auth, request: Request, response: Response):
    with access.session() as s:
        row = s.db.execute("SELECT * FROM accounts WHERE member=?", (s.member,)).fetchone()
        if not row:
            raise HTTPException(409, "Set up an account first")
    with _slot():
        buckets = _limit(access.store, request, row["username_key"])
        if not _matches(body.current, row["password_hash"]):
            raise HTTPException(403, "Current password is incorrect")
        if body.current == body.password:
            raise HTTPException(422, "Choose a different password")
        hashed = _hash(body.password)
    with access.session(write=True) as s:
        if (
            s.db.execute(
                "UPDATE accounts SET password_hash=?,changed=? WHERE member=? AND password_hash=?",
                (hashed, s.now, s.member, row["password_hash"]),
            ).rowcount
            != 1
        ):
            raise HTTPException(409, "Password already changed. Sign in again.")
        _clear_limit(s.db, buckets)
        s.db.execute("DELETE FROM browser_sessions WHERE member=?", (s.member,))
    if access.browser:
        _expire(request, response)
    return {"changed": True}
