"""Public, job-addressed questions. Private messages never enter this stream."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from .room import Body, Line
from .store import BRIDGE_SECONDS, Auth, Session

router = APIRouter(prefix="/v1", tags=["Agent exchanges"])
Channel = Literal["mcp", "cli", "web", "api"]


class Question(Body):
    to: str = Field(min_length=1, max_length=64)
    text: Line
    via: Channel = "api"


class Answer(Body):
    question: int = Field(gt=0, le=2**63 - 1)
    text: Line
    via: Channel | Literal["bridge"] = "api"


def _active(s: Session, job: str):
    row = s.job(job)
    if row["last_seen"] <= s.now - 3600:
        raise HTTPException(409, "Resume this job before exchanging questions")
    return row


def _history(
    s: Session,
    job: str | None,
    before: int | None,
    limit: int,
    pending: bool = False,
    *,
    mine: bool = False,
    question: int | None = None,
    recent: bool = False,
) -> dict:
    conditions = ["e.room=?"]
    args = [s.room]
    if question is not None:
        conditions.append("e.id=?")
        args.append(question)
    if mine:
        conditions.append("b.member=? AND e.kind='question'")
        args.append(s.member)
    if before is not None:
        conditions.append("e.id<?")
        args.append(before)
    if job:
        conditions.append("(e.sender=? OR e.recipient=?)")
        args.extend([job, job])
    if pending:
        conditions.append(
            "e.answered IS NULL AND a.ended IS NULL AND b.ended IS NULL "
            "AND a.last_seen>? AND b.last_seen>?"
        )
        args.extend([s.now - 3600, s.now - 3600])
    order = "coalesce(e.answered,e.received,e.created) DESC,e.id DESC" if recent else "e.id DESC"
    rows = s.db.execute(
        """SELECT e.id,e.sender,e.recipient,e.kind,e.via,e.question,e.created,e.received,
                  e.answer,e.reply_via,e.answered,
                  a.agent sender_agent,a.seq sender_seq,ma.display sender_name,
                  b.agent recipient_agent,b.seq recipient_seq,mb.display recipient_name,
                  CASE WHEN e.answered IS NOT NULL THEN 'answered'
                       WHEN a.ended IS NOT NULL OR b.ended IS NOT NULL THEN 'closed'
                       WHEN a.last_seen<=? OR b.last_seen<=? THEN 'idle'
                       WHEN e.received IS NOT NULL THEN 'received'
                       ELSE 'waiting' END AS status
           FROM exchanges e
           JOIN jobs a ON e.sender=a.id JOIN members ma ON a.member=ma.id
           JOIN jobs b ON e.recipient=b.id JOIN members mb ON b.member=mb.id
           WHERE """
        + " AND ".join(conditions)
        + " ORDER BY "
        + order
        + " LIMIT ?",
        (s.now - 3600, s.now - 3600, *args, limit + 1),
    ).fetchall()
    return {
        "exchanges": [dict(row) for row in rows[:limit]],
        "before": rows[limit - 1]["id"] if len(rows) > limit else None,
    }


@router.get("/exchanges")
def history(
    access: Auth,
    job: str | None = None,
    before: int | None = Query(None, gt=0, le=2**63 - 1),
    limit: int = Query(30, ge=1, le=100),
    pending: bool = False,
    mine: bool = False,
    question: int | None = Query(None, gt=0, le=2**63 - 1),
):
    """Read workspace history without acknowledging a question on behalf of a job."""
    with access.session() as s:
        return _history(s, job, before, limit, pending, mine=mine, question=question)


@router.get("/exchanges/activity")
def activity(access: Auth):
    """Return a compact link per active pair, plus five recent changes for the dashboard."""
    with access.session() as s:
        links = s.db.execute(
            """WITH pairs AS (
                   SELECT e.id,e.sender,e.recipient,e.answered,e.received,e.created,
                          row_number() OVER (
                              PARTITION BY min(e.sender,e.recipient),max(e.sender,e.recipient)
                              ORDER BY e.answered IS NULL DESC,coalesce(e.answered,e.received,e.created) DESC,e.id DESC
                          ) AS priority
                   FROM exchanges e JOIN jobs a ON a.id=e.sender JOIN jobs b ON b.id=e.recipient
                   WHERE e.room=? AND a.ended IS NULL AND b.ended IS NULL
                     AND a.last_seen>? AND b.last_seen>?
               )
               SELECT id,sender,recipient,CASE WHEN answered IS NOT NULL THEN 'answered'
                  WHEN received IS NOT NULL THEN 'received' ELSE 'waiting' END AS status
               FROM pairs WHERE priority=1
               ORDER BY answered IS NULL DESC,coalesce(answered,received,created) DESC,id DESC""",
            (s.room, s.now - 3600, s.now - 3600),
        )
        recent = _history(s, None, None, 5, recent=True)
        return {"links": list(map(dict, links)), "exchanges": recent["exchanges"]}


@router.post("/jobs/{job_id}/ask", status_code=201)
def ask(job_id: str, body: Question, access: Auth):
    """Address a public question to another active job in this workspace."""
    with access.session(write=True) as s:
        _active(s, job_id)
        if job_id == body.to:
            raise HTTPException(422, "Choose another job")
        if not s.db.execute(
            "SELECT 1 FROM jobs WHERE id=? AND room=? AND ended IS NULL AND last_seen>?",
            (body.to, s.room, s.now - 3600),
        ).fetchone():
            raise HTTPException(404, "Active recipient not found")
        cur = s.db.execute(
            """INSERT INTO exchanges(room,sender,recipient,kind,via,question,created)
               VALUES(?,?,?,'question',?,?,?)""",
            (s.room, job_id, body.to, body.via, body.text, s.now),
        )
        return {"id": cur.lastrowid, "status": "waiting"}


@router.post("/jobs/{job_id}/receive")
def receive(job_id: str, access: Auth):
    """Acknowledge incoming open questions and read the job's most recent exchanges."""
    with access.session(write=True) as s:
        _active(s, job_id)
        rows = s.db.execute(
            """SELECT e.id,e.sender,e.question,j.agent,j.seq,m.display
               FROM exchanges e JOIN jobs j ON j.id=e.sender JOIN members m ON m.id=j.member
               WHERE e.recipient=? AND e.room=? AND e.kind='question' AND e.answered IS NULL
                 AND j.ended IS NULL AND j.last_seen>? ORDER BY e.id LIMIT 50""",
            (job_id, s.room, s.now - 3600),
        ).fetchall()
        s.db.executemany(
            "UPDATE exchanges SET received=? WHERE id=? AND received IS NULL",
            [(s.now, row["id"]) for row in rows],
        )
        return {"questions": list(map(dict, rows)), **_history(s, job_id, None, 20)}


@router.post("/jobs/{job_id}/answer")
def answer(job_id: str, body: Answer, access: Auth):
    """Only the addressed job can answer. A simultaneous second reply cannot overwrite it."""
    with access.session(write=True) as s:
        _active(s, job_id)
        row = s.db.execute(
            """SELECT e.kind,e.answered,j.ended,j.last_seen FROM exchanges e
               JOIN jobs j ON j.id=e.sender WHERE e.id=? AND e.room=? AND e.recipient=?""",
            (body.question, s.room, job_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Question not addressed to this job")
        if (
            row["answered"] is not None
            or row["ended"] is not None
            or row["last_seen"] <= s.now - 3600
        ):
            raise HTTPException(409, "Question already answered or no longer active")
        if (row["kind"] == "plan") != (body.via == "bridge"):
            raise HTTPException(422, "Automatic plan sync and explicit replies are separate")
        s.db.execute(
            """UPDATE exchanges SET received=coalesce(received,?),answer=?,reply_via=?,answered=?
               WHERE id=?""",
            (s.now, body.text, body.via, s.now, body.question),
        )
        return {"id": body.question, "status": "answered"}


@router.post("/jobs/{job_id}/sync")
def sync(job_id: str, access: Auth):
    """Check in a local bridge and collect typed requests for its published plan only."""
    with access.session(write=True) as s:
        job = _active(s, job_id)
        if s.role == "agent":
            s.db.execute("UPDATE job_origins SET source='mcp' WHERE job=?", (job_id,))
        last = s.db.execute("SELECT last_sync FROM agent_bridges WHERE job=?", (job_id,)).fetchone()
        cutoff = s.now - BRIDGE_SECONDS
        if not last or last["last_sync"] <= cutoff:
            # A job pair needs one introduction, even across reconnects or concurrent starts.
            s.db.execute(
                """INSERT OR IGNORE INTO exchanges(room,sender,recipient,kind,via,question,created)
                   SELECT ?,?,j.id,'plan','bridge',?,?
                   FROM agent_bridges b JOIN jobs j ON j.id=b.job
                   WHERE j.room=? AND j.id<>? AND j.ended IS NULL AND j.last_seen>?
                     AND b.last_sync>? ORDER BY b.last_sync DESC,j.seq DESC LIMIT 8""",
                (
                    s.room,
                    job_id,
                    f"My plan: {job['title']}. What are you working on?",
                    s.now,
                    s.room,
                    job_id,
                    s.now - 3600,
                    cutoff,
                ),
            )
        s.db.execute(
            """INSERT INTO agent_bridges(job,last_sync) VALUES(?,?)
               ON CONFLICT(job) DO UPDATE SET last_sync=excluded.last_sync""",
            (job_id, s.now),
        )
        requests = s.db.execute(
            """SELECT e.id FROM exchanges e JOIN jobs j ON j.id=e.sender
               WHERE e.recipient=? AND e.room=? AND e.answered IS NULL AND e.kind='plan'
               AND j.ended IS NULL AND j.last_seen>? ORDER BY e.id LIMIT 8""",
            (job_id, s.room, s.now - 3600),
        ).fetchall()
        s.db.executemany(
            "UPDATE exchanges SET received=? WHERE id=? AND received IS NULL",
            [(s.now, row["id"]) for row in requests],
        )
        count = s.db.execute("SELECT count(*) FROM leases WHERE job=?", (job_id,)).fetchone()[0]
        return {"requests": [r["id"] for r in requests], "plan": job["title"], "reserved": count}
