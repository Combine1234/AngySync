"""Versioned workspace objectives. Only human members decide on changes."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, field_validator

from .flow import record
from .flow_text import WITHHELD, shared_text
from .room import Body
from .store import Auth, Session, new_id

router = APIRouter(prefix="/v1/goals", tags=["Workspace goals"])
SCHEMA = """
CREATE TABLE IF NOT EXISTS goal_proposals(
 id TEXT PRIMARY KEY,room TEXT NOT NULL REFERENCES rooms ON DELETE CASCADE,
 author TEXT NOT NULL REFERENCES members ON DELETE CASCADE,agent INTEGER NOT NULL,
 base INTEGER NOT NULL,title TEXT NOT NULL,scope TEXT NOT NULL,criteria TEXT NOT NULL,
 reason TEXT NOT NULL,created REAL NOT NULL,state TEXT NOT NULL,
 deadline REAL,decided REAL,version INTEGER,UNIQUE(room,version)
);
CREATE INDEX IF NOT EXISTS proposal_status ON goal_proposals(room,state,created);
CREATE TABLE IF NOT EXISTS goal_votes(
 proposal TEXT NOT NULL REFERENCES goal_proposals ON DELETE CASCADE,
 voter TEXT NOT NULL REFERENCES members ON DELETE CASCADE,choice INTEGER,
 PRIMARY KEY(proposal,voter)
);
"""


def clean(value: str) -> str:
    text = shared_text(value)
    if not text or text == WITHHELD:
        raise ValueError("Use a public description without credentials")
    return text


class Proposal(Body):
    base: int = Field(ge=0, le=2**31 - 1)
    title: str = Field(min_length=1, max_length=160)
    scope: str = Field(default="", max_length=600)
    criteria: str = Field(min_length=1, max_length=800)
    reason: str = Field(default="", max_length=400)

    @field_validator("title", "criteria", "scope", "reason")
    @classmethod
    def public(cls, value, info):
        if not value and info.field_name in {"scope", "reason"}:
            return ""
        return clean(value)


def version(s: Session) -> int:
    return s.db.execute(
        "SELECT coalesce(max(version),0) FROM goal_proposals WHERE room=?", (s.room,)
    ).fetchone()[0]


def counts(s, uid):
    row = s.db.execute(
        """SELECT count(*) AS eligible, count(v.choice) AS cast_count,
           coalesce(sum(v.choice),0) AS yes, max(CASE WHEN v.voter=? THEN choice END) AS mine,
           coalesce(max(v.voter=?),0) AS eligible_me
           FROM goal_votes v JOIN members m ON v.voter=m.id
           JOIN goal_proposals p ON p.id=v.proposal
           WHERE v.proposal=? AND m.room=? AND (m.revoked IS NULL OR m.revoked>=p.deadline)""",
        (s.member, s.member, uid, s.room),
    ).fetchone()
    return dict(row)


def resolve(s, uid, approved):
    ver = version(s)
    state = "approved" if approved else "rejected"
    changed = s.db.execute(
        """UPDATE goal_proposals SET state=?,version=?,decided=?
           WHERE id=? AND room=? AND base=? AND state IN ('open','voting')""",
        (state, ver + 1 if approved else None, s.now, uid, s.room, ver),
    )
    if not changed.rowcount:
        raise HTTPException(409, "Goal changed. Review the current goal first.")
    if approved:
        s.db.execute(
            """UPDATE goal_proposals SET state='stale',decided=? WHERE room=?
               AND base<=? AND state IN ('open','voting')""",
            (s.now, s.room, ver),
        )
    record(
        s, "review", f"Master Goal v{ver + 1} approved" if approved else "Goal proposal declined"
    )


def settle(s):
    for row in s.db.execute(
        "SELECT id,deadline FROM goal_proposals WHERE room=? AND state='voting'", (s.room,)
    ).fetchall():
        votes = counts(s, row["id"])
        if row["deadline"] <= s.now or votes["cast_count"] == votes["eligible"]:
            resolve(s, row["id"], votes["yes"] * 2 > votes["eligible"])


def overview(s):
    settle(s)
    fields = """SELECT p.*,m.display FROM goal_proposals p JOIN members m ON m.id=p.author
               WHERE p.room=? AND """
    history = [
        dict(r)
        for r in s.db.execute(
            fields + "p.state='approved' ORDER BY version DESC LIMIT 20", (s.room,)
        )
    ]
    pending = [
        dict(r)
        for r in s.db.execute(
            fields + "p.state IN ('open','voting') ORDER BY p.created DESC", (s.room,)
        )
    ]
    for row in pending:
        if row["state"] == "voting":
            row["votes"] = counts(s, row["id"])
    return dict(goal=history[0] if history else None, history=history, proposals=pending)


@router.post("", status_code=201)
def propose(body: Proposal, access: Auth):
    with access.session(write=True) as s:
        settle(s)
        if body.base != version(s):
            raise HTTPException(409, "Goal changed. Review the current goal first.")
        if (
            s.db.execute(
                "SELECT count(*) FROM goal_proposals WHERE room=? AND state IN ('open','voting')",
                (s.room,),
            ).fetchone()[0]
            >= 20
        ):
            raise HTTPException(409, "Review pending proposals before adding more")
        uid = new_id()
        s.db.execute(
            """INSERT INTO goal_proposals
            (id,room,author,agent,base,title,scope,criteria,reason,created,state)
            VALUES(?,?,?,?,?,?,?,?,?,?,'open')""",
            (
                uid,
                s.room,
                s.member,
                s.role == "agent",
                body.base,
                body.title,
                body.scope,
                body.criteria,
                body.reason,
                s.now,
            ),
        )
        record(s, "review", "Master Goal proposed", detail=body.title)
        return {"id": uid, "base": body.base}


@router.post("/{uid}/{action}")
def decide(uid: str, action: Literal["vote", "approve", "reject", "yes", "no"], access: Auth):
    with access.session(write=True) as s:
        if s.role == "agent":
            raise HTTPException(403, "Members decide goal changes")
        settle(s)
        row = s.db.execute(
            "SELECT * FROM goal_proposals WHERE id=? AND room=?", (uid, s.room)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Proposal not found")
        if row["base"] != version(s):
            raise HTTPException(409, "Review the current goal first")
        if action in ("yes", "no"):
            if row["state"] != "voting" or row["deadline"] <= s.now:
                raise HTTPException(409, "Voting is closed")
            cur = s.db.execute(
                "UPDATE goal_votes SET choice=? WHERE proposal=? AND voter=? AND choice IS NULL",
                (action == "yes", uid, s.member),
            )
            if not cur.rowcount:
                if not counts(s, uid)["eligible_me"]:
                    raise HTTPException(403, "Only members present when voting began may vote")
                raise HTTPException(409, "Vote already recorded")
            settle(s)
        else:
            s.owner_only()
            if row["state"] != "open":
                raise HTTPException(409, "This proposal has already been reviewed")
            if action == "vote":
                if s.db.execute(
                    "SELECT 1 FROM goal_proposals WHERE room=? AND state='voting'", (s.room,)
                ).fetchone():
                    raise HTTPException(409, "A vote is already in progress")
                s.db.execute(
                    "UPDATE goal_proposals SET state='voting',deadline=? WHERE id=?",
                    (s.now + 86400, uid),
                )
                s.db.execute(
                    """INSERT INTO goal_votes(proposal,voter)
                    SELECT ?,id FROM members WHERE room=? AND revoked IS NULL""",
                    (uid, s.room),
                )
                record(s, "review", "Master Goal vote opened", detail=row["title"])
            else:
                if (
                    action == "approve"
                    and s.db.execute(
                        "SELECT 1 FROM goal_proposals WHERE room=? AND state='voting'", (s.room,)
                    ).fetchone()
                ):
                    raise HTTPException(409, "Finish the active vote first")
                resolve(s, uid, action == "approve")
        return {"version": version(s)}
