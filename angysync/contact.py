"""Partnership inquiries stay in a separate, explicitly enabled operator inbox."""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from pydantic import AfterValidator, Field, field_validator

from .paths import public_text
from .room import Body
from .store import Auth, Session, check_browser, digest, new_id

router = APIRouter(prefix="/v1/contact", tags=["Partnerships"])
Address = Annotated[str, Field(min_length=5, max_length=254)]
_FIELDS = "id,topic,name,email,organization,message,created,closed"
_LIMIT = 300


class Inquiry(Body):
    receipt: str = Field(pattern="^[0-9a-f]{32}$")
    topic: Literal["sponsor", "project", "other"]
    name: Annotated[str, Field(max_length=90), AfterValidator(public_text)]
    email: Address
    organization: str = Field(default="", max_length=120)
    message: str = Field(min_length=10, max_length=2000)
    consent: Literal[True]

    @field_validator("email")
    @classmethod
    def address(cls, value):
        value = value.strip()
        # This becomes a mailto link in the operator's browser. No query or headers.
        match = re.fullmatch(r"([a-zA-Z0-9_+.'-]{1,64})@([a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+)", value)
        if match:
            user, domain = match.groups()
            if not (user.startswith(".") or user.endswith(".") or ".." in user) and all(
                len(label) <= 63 and not label.startswith("-") and not label.endswith("-")
                for label in domain.split(".")
            ):
                return user + "@" + domain.lower()
        raise ValueError("Use a valid reply email")

    @field_validator("organization")
    @classmethod
    def company(cls, value):
        return public_text(value) if value.strip() else ""

    @field_validator("message")
    @classmethod
    def description(cls, value):
        text = value.strip().replace("\r\n", "\n")
        if len(text) < 10:
            raise ValueError("Add a few more details")
        public_text(text.replace("\n", " "))
        return text

    @field_validator("consent", mode="before")
    @classmethod
    def agree(cls, value):
        if value is not True:
            raise ValueError("Confirm your permission to be contacted")
        return value


class Decision(Body):
    closed: bool


def configure(app: FastAPI, owner) -> None:
    if not isinstance(owner, str) or not re.fullmatch(r"[a-f0-9]{24}", owner):
        return
    with app.state.store.db() as db:
        if not db.execute(
            "SELECT 1 FROM members WHERE id=? AND role='owner' AND revoked IS NULL", (owner,)
        ).fetchone():
            return
        db.executescript("""
            CREATE TABLE IF NOT EXISTS inquiries(
                id TEXT PRIMARY KEY, recipient TEXT NOT NULL REFERENCES members,
                receipt TEXT NOT NULL UNIQUE, topic TEXT NOT NULL, name TEXT NOT NULL,
                email TEXT NOT NULL, organization TEXT NOT NULL, message TEXT NOT NULL,
                created REAL NOT NULL, closed REAL
            );
            CREATE INDEX IF NOT EXISTS inquiries_time ON inquiries(recipient,created);
        """)
    app.state.contact_owner = owner


@router.get("")
def contact_info(request: Request):
    return {"open": request.app.state.contact_owner is not None}


@router.post("", status_code=201)
def submit(request: Request, body: Inquiry):
    state = request.app.state
    owner = state.contact_owner
    if owner is None:
        raise HTTPException(404, "Inquiries are closed")
    check_browser(request)
    with state.store.db(write=True) as db:
        receipt = digest(owner + body.receipt)
        existing = db.execute("SELECT id FROM inquiries WHERE receipt=?", (receipt,)).fetchone()
        if existing:
            return {"reference": existing["id"]}
        now = state.store.clock()
        day, minute = db.execute(
            """SELECT count(*),count(*) FILTER(WHERE created>?) FROM inquiries
               WHERE recipient=? AND created>?""",
            (now - 60, owner, now - 86400),
        ).fetchone()
        if minute >= 10 or day >= _LIMIT:
            raise HTTPException(429, "Inbox busy. Try again later or contact the team by email.")
        uid = new_id()
        db.execute(
            """INSERT INTO inquiries(id,recipient,receipt,topic,name,email,organization,message,created)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                uid,
                owner,
                receipt,
                body.topic,
                body.name,
                body.email,
                body.organization,
                body.message,
                now,
            ),
        )
        return {"reference": uid}


def _authorized(s: Session, request: Request):
    s.owner_only()
    if s.member != request.app.state.contact_owner:
        raise HTTPException(403, "This inbox is private")


@router.get("/inbox")
def inbox(request: Request, access: Auth, closed: bool = False, skip: int = Query(0, ge=0)):
    with access.session() as s:
        _authorized(s, request)
        total, pending = s.db.execute(
            "SELECT count(*),count(*) FILTER(WHERE closed IS NULL) FROM inquiries WHERE recipient=?",
            (s.member,),
        ).fetchone()
        rows = s.db.execute(
            f"""SELECT {_FIELDS} FROM inquiries
               WHERE recipient=? AND (closed IS NOT NULL)=?
               ORDER BY created DESC,id DESC LIMIT 15 OFFSET ?""",
            (s.member, closed, skip),
        )
        return {"open": pending, "closed": total - pending, "items": list(map(dict, rows))}


@router.post("/inbox/{uid}")
def resolve(uid: str, body: Decision, request: Request, access: Auth):
    with access.session(write=True) as s:
        _authorized(s, request)
        result = s.db.execute(
            "UPDATE inquiries SET closed=? WHERE recipient=? AND id=?",
            (s.now if body.closed else None, s.member, uid),
        )
        if not result.rowcount:
            raise HTTPException(404, "Inquiry not found")
        return {"closed": body.closed}


@router.delete("/inbox/{uid}")
def remove(uid: str, request: Request, access: Auth):
    with access.session(write=True) as s:
        _authorized(s, request)
        result = s.db.execute("DELETE FROM inquiries WHERE recipient=? AND id=?", (s.member, uid))
        if not result.rowcount:
            raise HTTPException(404, "Inquiry not found")
        return {"removed": True}
