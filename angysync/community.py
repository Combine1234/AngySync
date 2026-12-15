"""Opt-in hosting survey. Record totals without tying answers to accounts or projects."""

import json
import logging
import re
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Request
from pydantic import Field, field_validator

from . import contact
from .room import Body
from .store import Auth, Store, check_browser, digest

router = APIRouter(prefix="/v1/community", tags=["Community"])
RECEIPT_TTL = 86400
MINUTE_LIMIT = 60
DAY_LIMIT = 5000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS survey_counts(
 question TEXT NOT NULL, choice TEXT NOT NULL, total INTEGER NOT NULL,
 PRIMARY KEY(question,choice)
);
CREATE TABLE IF NOT EXISTS survey_receipts(
 digest TEXT PRIMARY KEY, expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS survey_expiry ON survey_receipts(expires);
"""


class Survey(Body):
    receipt: str = Field(pattern=r"^[0-9a-f]{32}$")
    hosting: Literal["full", "selected", "metadata", "self", "unsure"]
    handoff: Literal["live", "snapshot", "git", "mixed", "unsure"]
    storage: Literal["small", "medium", "large", "extra", "unsure"]
    priorities: list[
        Literal[
            "restore",
            "permissions",
            "export",
            "remote",
            "assets",
            "agents",
            "discord",
            "budget",
            "none",
        ]
    ] = Field(min_length=1, max_length=3)

    @field_validator("priorities")
    @classmethod
    def distinct_priorities(cls, items):
        if len(set(items)) != len(items) or ("none" in items and len(items) > 1):
            raise ValueError("Choose different priorities or only 'none'")
        return items


def install(app: FastAPI) -> None:
    """Only an operator with access to the private data directory can open a survey."""
    store: Store = app.state.store
    app.state.survey_owner = None
    app.state.contact_owner = None
    app.state.donation_url = None
    app.include_router(router)
    app.include_router(contact.router)
    try:
        config = json.loads((store.root / "community.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return
    except (OSError, UnicodeError, ValueError):
        logging.getLogger(__name__).warning(
            "Cannot read community.json. Community features are off."
        )
        return
    if not isinstance(config, dict):
        return
    contact.configure(app, config.get("contact_owner"))
    handle = config.get("ko_fi")
    if isinstance(handle, str) and re.fullmatch(r"[a-zA-Z0-9_]{1,40}", handle):
        app.state.donation_url = "https://ko-fi.com/" + handle
    owner = config.get("survey_owner")
    if not isinstance(owner, str) or not re.fullmatch(r"[a-f0-9]{24}", owner):
        return
    with store.db() as db:
        if not db.execute(
            "SELECT 1 FROM members WHERE id=? AND role='owner' AND revoked IS NULL", (owner,)
        ).fetchone():
            return
        db.executescript(_SCHEMA)
    app.state.survey_owner = owner


@router.get("")
def public_settings(request: Request):
    """Public information only. Never disclose the designated owner ID."""
    state = request.app.state
    return {"survey": state.survey_owner is not None, "donation_url": state.donation_url}


@router.post("/survey")
def respond(request: Request, body: Survey):
    """Submit fixed choices without an account. Retrying a receipt counts at most once."""
    if not request.app.state.survey_owner:
        raise HTTPException(404, "Survey unavailable")
    check_browser(request)
    store: Store = request.app.state.store
    receipt = digest(body.receipt)
    with store.db(write=True) as db:
        now = int(store.clock())
        db.execute("DELETE FROM survey_receipts WHERE expires<=?", (now,))
        if db.execute("SELECT 1 FROM survey_receipts WHERE digest=?", (receipt,)).fetchone():
            return {"accepted": True}
        # Bound unauthenticated writes without recording IP addresses or browser fingerprints.
        daily, recent = db.execute(
            "SELECT count(*),count(*) FILTER(WHERE expires>?) FROM survey_receipts",
            (now + RECEIPT_TTL - 60,),
        ).fetchone()
        if daily >= DAY_LIMIT or recent >= MINUTE_LIMIT:
            raise HTTPException(
                429, "Survey busy. Please try again later.", headers={"Retry-After": "60"}
            )
        db.execute("INSERT INTO survey_receipts VALUES(?,?)", (receipt, now + RECEIPT_TTL))
        choices = [
            ("hosting", body.hosting),
            ("handoff", body.handoff),
            ("storage", body.storage),
            *(("priorities", choice) for choice in body.priorities),
        ]
        db.executemany(
            """INSERT INTO survey_counts(question,choice,total) VALUES(?,?,1)
               ON CONFLICT(question,choice) DO UPDATE SET total=total+1""",
            choices,
        )
    return {"accepted": True}


@router.get("/results")
def results(request: Request, access: Auth):
    """Only the designated membership can see totals, including across project switches."""
    with access.session() as s:
        s.owner_only()
        if s.member != request.app.state.survey_owner:
            raise HTTPException(403, "Survey results are private")
        counts = {"hosting": {}, "handoff": {}, "storage": {}, "priorities": {}}
        for row in s.db.execute("SELECT question,choice,total FROM survey_counts"):
            counts[row["question"]][row["choice"]] = row["total"]
        return {"total": sum(counts["hosting"].values()), "counts": counts}
