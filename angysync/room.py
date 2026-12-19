"""Workspace membership and the human/agent message stream."""

import secrets
import sqlite3
import unicodedata
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from . import presence
from .paths import public_text
from .store import (
    BRIDGE_SECONDS,
    INVITE_SECONDS,
    LEASE_SECONDS,
    Auth,
    Session,
    Store,
    digest,
    issue,
    new_id,
)

router = APIRouter(prefix="/v1", tags=["Workspace"])
Name = Annotated[str, Field(min_length=1, max_length=64), AfterValidator(public_text)]
Line = Annotated[str, Field(min_length=1, max_length=2000), AfterValidator(public_text)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Workspace(Body):
    name: Name
    display: Name


class Join(Body):
    invite: str = Field(max_length=128)
    display: Name


class Message(Body):
    text: Line
    to: str | None = Field(default=None, max_length=64)


def add_member(db, room, display, role, *, token_factory=None):
    member = new_id()
    token = token_factory(member) if token_factory else issue("angy")
    try:
        db.execute(
            "INSERT INTO members(id,room,display,display_key,role,digest) VALUES(?,?,?,?,?,?)",
            (
                member,
                room,
                display,
                unicodedata.normalize("NFKC", display).casefold(),
                role,
                digest(token),
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "That name is in use. Choose another name.") from exc
    name = db.execute("SELECT name FROM rooms WHERE id=?", (room,)).fetchone()[0]
    return {
        "room": room,
        "name": name,
        "display": display,
        "role": role,
        "id": member,
        "token": token,
    }


def create_home(db, name: str, display: str, now: float):
    """Provision a standalone room and its owner inside the caller's transaction."""
    room = new_id()
    db.execute("INSERT INTO rooms(id,name,created) VALUES(?,?,?)", (room, name, now))
    return add_member(db, room, display, "owner")


@router.post("/workspaces", status_code=201)
def create_workspace(body: Workspace, access: Auth):
    """Operator key only. Returns an owner token once."""
    store = access.store
    if not secrets.compare_digest(digest(access.token), store.admin_digest):
        raise HTTPException(403, "Operator key required to provision a workspace")
    with store.db(write=True) as db:
        return create_home(db, body.name, body.display, store.clock())


@router.post("/invites", status_code=201)
def invite(access: Auth):
    """Create a single-use invitation valid for an hour."""
    with access.session(write=True) as s:
        s.owner_only()
        code = issue("join")
        expires = s.now + INVITE_SECONDS
        s.db.execute("DELETE FROM invites WHERE expires<=?", (s.now,))
        s.db.execute("INSERT INTO invites VALUES(?,?,?)", (digest(code), s.room, expires))
        return {"invite": code, "expires": expires}


def redeem(db, invite, now):
    row = db.execute(
        "DELETE FROM invites WHERE digest=? AND expires>? RETURNING room",
        (digest(invite), now),
    ).fetchone()
    if not row:
        raise HTTPException(403, "Invalid, used or expired invite")
    return row["room"]


@router.post("/join", status_code=201)
def join(body: Join, request: Request):
    """Redeem an invitation. The resulting bearer token is shown once."""
    store: Store = request.app.state.store
    with store.db(write=True) as db:
        return add_member(db, redeem(db, body.invite, store.clock()), body.display, "member")


def end_membership(s: Session, member_id: str):
    from .goals import settle

    s.db.execute("UPDATE members SET revoked=? WHERE id=?", (s.now, member_id))
    settle(s)
    s.db.execute("DELETE FROM google_identities WHERE member=?", (member_id,))
    s.db.execute("DELETE FROM browser_sessions WHERE member=?", (member_id,))
    s.db.execute("UPDATE jobs SET ended=? WHERE member=? AND ended IS NULL", (s.now, member_id))
    s.db.execute(
        "DELETE FROM leases WHERE job IN (SELECT id FROM jobs WHERE member=?)", (member_id,)
    )
    s.db.execute(
        "DELETE FROM waits WHERE requester IN (SELECT id FROM jobs WHERE member=?)",
        (member_id,),
    )
    s.db.execute("DELETE FROM offers WHERE recipient=?", (member_id,))
    s.db.execute("UPDATE uploads SET expires=? WHERE member=?", (s.now, member_id))


@router.delete("/members/{member_id}")
def revoke(member_id: str, access: Auth):
    with access.session(write=True) as s:
        s.owner_only()
        s.find_member(member_id)
        if s.member == member_id:
            raise HTTPException(409, "The workspace owner cannot revoke themselves")
        end_membership(s, member_id)
        return {"revoked": member_id}


def attach_subagents(s: Session, parents: dict[str, dict]):
    """Attach children to the already room-scoped tasks in start order, in bounded batches."""
    ids = list(parents)
    for parent in parents.values():
        parent["subagents"] = []
    for offset in range(0, len(ids), 500):
        batch = ids[offset : offset + 500]
        placeholders = ",".join("?" for _ in batch)
        rows = s.db.execute(
            f"SELECT * FROM job_subagents WHERE job IN ({placeholders}) ORDER BY rowid", batch
        )
        for row in rows:
            child = dict(row)
            parents[child.pop("job")]["subagents"].append(child)


@router.get("/state")
def state(access: Auth):
    """Current roster, active plans, live file reservations and storage usage."""
    from .assignments import current_assignments

    with access.session() as s:
        return {**workspace_snapshot(s), "assignments": current_assignments(s)}


def pending_count(s: Session):
    return s.db.execute(
        """SELECT count(*) FROM exchanges e
           JOIN jobs a ON a.id=e.sender JOIN jobs b ON b.id=e.recipient
           WHERE e.room=? AND b.member=? AND e.answered IS NULL AND e.kind='question'
           AND a.ended IS NULL AND b.ended IS NULL AND a.last_seen>? AND b.last_seen>?""",
        (s.room, s.member, s.now - 3600, s.now - 3600),
    ).fetchone()[0]


def workspace_snapshot(s: Session, *, include_leases=True):
    room = s.db.execute("SELECT id,name FROM rooms WHERE id=?", (s.room,)).fetchone()
    members = s.db.execute(
        "SELECT id,display,role FROM members WHERE room=? AND revoked IS NULL ORDER BY rowid",
        (s.room,),
    )
    jobs = s.db.execute(
        """SELECT j.id,j.member,j.title,j.agent,j.seq,j.created,j.last_seen,
                  o.source,o.device,o.model,o.mode,coalesce(b.last_sync>?,0) AS bridge,
                  b.last_sync,
                  (SELECT e.created FROM flow_events e WHERE e.room=j.room AND e.job=j.id
                   AND e.kind<>'prompt' ORDER BY e.id DESC LIMIT 1) AS last_activity
           FROM jobs j LEFT JOIN job_origins o ON o.job=j.id
           LEFT JOIN agent_bridges b ON b.job=j.id
           LEFT JOIN agent_sessions p ON p.job=j.id
           JOIN members m ON m.id=j.member AND m.room=j.room
           WHERE j.room=? AND j.ended IS NULL AND m.revoked IS NULL
             AND (j.last_seen>? OR p.job IS NOT NULL OR b.job IS NOT NULL
                  OR o.source IN ('mcp','codex-hook'))
           ORDER BY j.seq""",
        (s.now - BRIDGE_SECONDS, s.room, s.now - 3600),
    )
    tasks, quiet = [], []
    for job in jobs:
        (tasks if job["last_seen"] > s.now - 3600 else quiet).append(dict(job))
    presence.decorate(s, tasks + quiet)
    attach_subagents(s, {task["id"]: task for task in tasks})
    leases = (
        []
        if not include_leases
        else s.db.execute(
            """SELECT l.id,l.job,l.path,l.expires,j.member FROM leases l JOIN jobs j ON l.job=j.id
           WHERE l.room=? AND l.expires>? ORDER BY l.path_key""",
            (s.room, s.now),
        )
    )
    return {
        "room": dict(room),
        "demo_agents": s.store.demo_agents,
        "public_url": s.store.public_url,
        "me": s.member,
        "role": s.role,
        "share_prompts": s.shares_prompts(),
        "hosted": s.store.hosted,
        "members": list(map(dict, members)),
        "jobs": tasks,
        "quiet_jobs": quiet,
        "questions": pending_count(s),
        "leases": list(map(dict, leases)),
        "lease_seconds": LEASE_SECONDS,
        "storage": s.store.usage(s.db, s.room),
        "now": s.now,
    }


@router.post("/messages", status_code=201, tags=["Chat"])
def send_message(body: Message, access: Auth):
    """Send a room message or a private message addressed to a member ID."""
    with access.session(write=True) as s:
        if body.to is not None:
            s.find_member(body.to)
        cur = s.db.execute(
            "INSERT INTO messages(room,sender,recipient,text,created) VALUES(?,?,?,?,?)",
            (s.room, s.member, body.to, body.text, s.now),
        )
        return {"id": cur.lastrowid, "created": s.now}


@router.get("/messages", tags=["Chat"])
def messages(
    access: Auth, after: int | None = Query(None, ge=0), limit: int = Query(60, ge=1, le=200)
):
    """Without a cursor, return the latest page. Otherwise read forward from after."""
    with access.session() as s:
        order = "DESC" if after is None else "ASC"
        rows = s.db.execute(
            f"""SELECT m.id,m.sender,m.recipient AS 'to',m.text,m.created,u.display
                FROM messages m JOIN members u ON u.id=m.sender
                WHERE m.room=? AND (m.recipient IS NULL OR m.sender=? OR m.recipient=?)
                AND m.id>? ORDER BY m.id {order} LIMIT ?""",
            (s.room, s.member, s.member, after or 0, limit),
        )
        items = list(map(dict, rows))
        if after is None:
            items.reverse()
        return {"messages": items, "cursor": items[-1]["id"] if items else after or 0}
