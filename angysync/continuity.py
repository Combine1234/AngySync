"""One public workspace brief for the web dashboard and paired clients."""

from fastapi import APIRouter, FastAPI, Query
from pydantic import Field

from . import devices, draft_batch, draft_store, drafts, file_requests, goals, presence
from .room import Body, pending_count
from .store import Auth

router = APIRouter(prefix="/v1", tags=["Workspace brief"])
SCHEMA = """
CREATE TABLE IF NOT EXISTS brief_reads(
 member TEXT PRIMARY KEY REFERENCES members ON DELETE CASCADE,through INTEGER NOT NULL
);
"""


def install(app: FastAPI):
    with app.state.store.db() as db:
        db.executescript(presence.SCHEMA + file_requests.SCHEMA)
        db.executescript(SCHEMA + goals.SCHEMA + devices.SCHEMA + draft_store.SCHEMA)
    app.include_router(draft_batch.router)
    app.include_router(drafts.router)
    app.include_router(devices.router)
    app.include_router(goals.router)
    app.include_router(router)


def unread(s, after=None):
    seen = s.db.execute("SELECT through FROM brief_reads WHERE member=?", (s.member,)).fetchone()
    seen = seen[0] if seen else 0
    position = {} if after is None else {"page_after": after}
    if after is None:
        after = seen
    visible = """SELECT e.id,e.job,e.kind,e.label,e.status,e.created,e.file_id,m.display
        FROM flow_events e JOIN members m ON m.id=e.member
        WHERE e.room=? AND e.id>? AND e.kind IN ('task','file','review','test','exchange')"""
    pending = s.db.execute(visible + " ORDER BY e.id LIMIT 13", (s.room, after)).fetchall()
    # Acknowledgments always advance over a contiguous, visible page.
    page = [dict(row) for row in reversed(pending[:12])]
    latest = page[0] if page else None
    more = len(pending) > 12
    if more:
        latest = dict(
            s.db.execute(visible + " ORDER BY e.id DESC LIMIT 1", (s.room, after)).fetchone()
        )
    return dict(
        **position,
        seen=seen,
        changes=page,
        more_changes=more,
        latest_change=latest,
        cursor=page[0]["id"] if page else after,
    )


class Seen(Body):
    through: int = Field(ge=0, le=2**63 - 1)


@router.post("/brief/seen")
def mark_seen(body: Seen, access: Auth):
    with access.session(write=True) as s:
        s.db.execute(
            """INSERT INTO brief_reads VALUES(?,?) ON CONFLICT(member)
               DO UPDATE SET through=max(through,excluded.through)""",
            (s.member, min(unread(s)["cursor"], body.through)),
        )
        return {"ok": True}


@router.get("/overview")
def overview(access: Auth):
    """Read only the compact fields needed by a status check."""
    with access.session(write=True) as s:
        goals.settle(s)
        goal = s.db.execute(
            """SELECT version,title FROM goal_proposals WHERE room=? AND state='approved'
               ORDER BY version DESC LIMIT 1""",
            (s.room,),
        ).fetchone()
        jobs = s.db.execute(
            """SELECT j.id,j.seq,j.agent,j.title FROM jobs j JOIN members m ON j.member=m.id
               WHERE j.room=? AND m.room=j.room AND m.revoked IS NULL
               AND j.ended IS NULL AND j.last_seen>? ORDER BY j.seq""",
            (s.room, s.now - 3600),
        )
        return {
            "room": dict(
                s.db.execute("SELECT id,name FROM rooms WHERE id=?", (s.room,)).fetchone()
            ),
            "me": s.member,
            "role": s.role,
            "share_prompts": s.shares_prompts(),
            "questions": pending_count(s),
            "leases": s.db.execute(
                "SELECT count(*) FROM leases WHERE room=? AND expires>?", (s.room, s.now)
            ).fetchone()[0],
            "goal": dict(goal) if goal else None,
            "jobs": list(map(dict, jobs)),
        }


@router.get("/brief")
def brief(access: Auth, after: int | None = Query(None, ge=0, le=2**63 - 1)):
    # Finalize expired ballots inside the same transaction used to read the goal.
    with access.session(write=True) as s:
        current = goals.overview(s)
        room = dict(s.db.execute("SELECT id,name FROM rooms WHERE id=?", (s.room,)).fetchone())

        def rows(query, *params):
            return [dict(r) for r in s.db.execute(query, (s.room, *params))]

        # Never use prompts, private messages, tool input, or untrusted detail as instructions.
        fields = """SELECT j.id,j.seq,j.member,m.display,j.agent,j.title,j.last_seen,j.ended,
                    o.source,o.device,b.last_sync,(SELECT e.created FROM flow_events e WHERE e.room=j.room AND e.job=j.id
                      AND e.kind<>'prompt' ORDER BY e.id DESC LIMIT 1) AS last_activity
                    FROM jobs j JOIN members m ON m.id=j.member
                    LEFT JOIN agent_bridges b ON j.id=b.job
                    LEFT JOIN job_origins o ON o.job=j.id WHERE j.room=? AND """
        active = rows(
            fields
            + "j.ended IS NULL AND m.revoked IS NULL AND j.last_seen>? ORDER BY j.last_seen DESC LIMIT 50",
            s.now - 3600,
        )
        presence.decorate(s, active)
        finished = rows(fields + "j.ended IS NOT NULL ORDER BY j.ended DESC LIMIT 5")
        questions = rows(
            """SELECT e.id,e.question,e.sender,e.recipient,e.created FROM exchanges e
               JOIN jobs j ON j.id=e.recipient JOIN jobs a ON a.id=e.sender
               WHERE e.room=? AND e.kind='question' AND e.answered IS NULL
               AND j.ended IS NULL AND a.ended IS NULL AND j.last_seen>? AND a.last_seen>?
               ORDER BY e.id DESC LIMIT 10""",
            s.now - 3600,
            s.now - 3600,
        )
        reserved = rows(
            """SELECT l.job,l.path,l.expires FROM leases l WHERE l.room=? AND l.expires>?
               ORDER BY l.path_key LIMIT 150""",
            s.now,
        )
        return {
            **current,
            "room": room,
            "me": s.member,
            "role": s.role,
            "now": s.now,
            "devices": devices.list_devices(s),
            "drafts": draft_store.summaries(s),
            "assignments": draft_store.assignments(s),
            "published": draft_store.published(s),
            "active": active,
            "finished": finished,
            "questions": questions,
            "reserved": reserved,
            **unread(s, after),
        }
