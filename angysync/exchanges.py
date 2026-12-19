"""Public, job-addressed questions. Private messages never enter this stream."""

import asyncio
import hashlib
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from . import file_requests, presence
from .coordination import job_inbox, visible_offers
from .room import Body, Line, workspace_snapshot
from .store import BRIDGE_SECONDS, Auth, Session

router = APIRouter(prefix="/v1", tags=["Agent exchanges"])
Channel = Literal["mcp", "cli", "web", "api"]


class CheckIn(Body):
    channel: Literal["mcp", "watch"] | None = None


class Question(Body):
    to: str = Field(min_length=1, max_length=64)
    lease: str | None = Field(None, min_length=1, max_length=64)
    text: Line
    via: Channel = "api"


class Answer(Body):
    question: int = Field(gt=0, le=2**63 - 1)
    text: Line
    via: Channel | Literal["bridge"] = "api"


class Continuation(Body):
    question: int = Field(gt=0, le=2**63 - 1)
    to: str | None = Field(None, min_length=1, max_length=64)
    via: Channel = "api"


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
    unresolved: bool = False,
    q: str = "",
    available_for: str | None = None,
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
        if job.isascii() and job.isdigit() and len(job) < 20:
            conditions.append("(a.seq=? OR b.seq=?)")
        else:
            conditions.append("(e.sender=? OR e.recipient=?)")
        args.extend([job, job])
    if unresolved or available_for:
        conditions.append(
            "e.kind='question' AND e.answered IS NULL AND later.next IS NULL "
            "AND (a.ended IS NOT NULL OR b.ended IS NOT NULL)"
        )
    if available_for:
        conditions.append("b.member=? AND a.ended IS NULL AND a.last_seen>? AND e.sender<>?")
        args.extend([s.member, s.now - 3600, available_for])
    if q.strip():
        conditions.append(
            """instr(lower(e.question||' '||coalesce(e.answer,'')||' '||ma.display||' '||
                     mb.display||' '||a.agent||' '||b.agent),lower(?))>0"""
        )
        args.append(q.strip())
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
                  a.agent sender_agent,a.seq sender_seq,ma.display sender_name,a.member sender_member,
                  b.agent recipient_agent,b.seq recipient_seq,mb.display recipient_name,b.member recipient_member,
                  earlier.previous follow_up_of,earlier.actor continued_by_job,later.next continued_by,
                  CASE WHEN e.answered IS NOT NULL THEN 'answered'
                       WHEN a.ended IS NOT NULL OR b.ended IS NOT NULL THEN 'closed'
                       WHEN a.last_seen<=? OR b.last_seen<=? THEN 'idle'
                       WHEN e.received IS NOT NULL THEN 'received'
                       ELSE 'waiting' END AS status
           FROM exchanges e
           JOIN jobs a ON e.sender=a.id JOIN members ma ON a.member=ma.id
           JOIN jobs b ON e.recipient=b.id JOIN members mb ON b.member=mb.id
           LEFT JOIN exchange_followups earlier ON earlier.next=e.id
           LEFT JOIN exchange_followups later ON later.previous=e.id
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
    unresolved: bool = False,
    q: str = Query("", max_length=120),
):
    """Read workspace history without acknowledging a question on behalf of a job."""
    with access.session() as s:
        return _history(
            s, job, before, limit, pending, mine=mine, question=question, unresolved=unresolved, q=q
        )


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
        if body.lease:
            file_requests.review_question(s, body.lease, job_id, body.to)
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
        if body.lease:
            s.db.execute("INSERT INTO file_questions VALUES(?,?)", (cur.lastrowid, body.lease))
        if not access.browser and presence.activity(s, job_id, "asked", body.via):
            s.db.execute("INSERT INTO agent_questions(exchange) VALUES(?)", (cur.lastrowid,))
        question_id = cur.lastrowid
    access.store.notify_questions(body.to)
    return {"id": question_id, "status": "waiting"}


@router.post("/jobs/{job_id}/continue", status_code=201)
def continue_question(job_id: str, body: Continuation, access: Auth):
    """Continue one closed question between the original two members, keeping its history."""
    with access.session(write=True) as s:
        _active(s, job_id)
        original = s.db.execute(
            """SELECT e.*,a.member author,b.member target,a.ended sender_end,b.ended recipient_end,
                      a.last_seen sender_seen,f.next
               FROM exchanges e JOIN jobs a ON a.id=e.sender JOIN jobs b ON b.id=e.recipient
               LEFT JOIN exchange_followups f ON f.previous=e.id
               WHERE e.room=? AND e.id=?""",
            (s.room, body.question),
        ).fetchone()
        if not original:
            raise HTTPException(404, "Question not found")
        if (
            original["kind"] != "question"
            or original["answered"] is not None
            or original["next"] is not None
            or (original["sender_end"] is None and original["recipient_end"] is None)
        ):
            raise HTTPException(409, "Only unanswered, closed questions can be continued once")
        if body.to is not None:
            if s.member != original["author"]:
                raise HTTPException(403, "Only the original sender can send a follow-up")
            sender, recipient = job_id, body.to
            if not s.db.execute(
                """SELECT 1 FROM jobs WHERE room=? AND id=? AND member=?
                   AND ended IS NULL AND last_seen>?""",
                (s.room, recipient, original["target"], s.now - 3600),
            ).fetchone():
                raise HTTPException(404, "Choose an active task of the original recipient")
            received = None
        else:
            if s.member != original["target"]:
                raise HTTPException(403, "Only the original recipient can pick up this question")
            if original["sender_end"] is not None or original["sender_seen"] <= s.now - 3600:
                raise HTTPException(409, "The original sender must be active to receive a reply")
            sender, recipient = original["sender"], job_id
            received = s.now
        if sender == recipient:
            raise HTTPException(422, "Choose two distinct tasks")
        # Keep both jobs' original records. The link records who resumed the question.
        new = s.db.execute(
            """INSERT INTO exchanges(room,sender,recipient,kind,via,question,created,received)
               VALUES(?,?,?,'question',?,?,?,?)""",
            (s.room, sender, recipient, body.via, original["question"], s.now, received),
        ).lastrowid
        s.db.execute(
            "INSERT INTO exchange_followups(previous,next,actor) VALUES(?,?,?)",
            (body.question, new, job_id),
        )
        if body.to is None:
            # A receiver picking up a question cannot turn a web sender into an agent.
            s.db.execute(
                """INSERT INTO agent_questions(exchange)
                         SELECT ? FROM agent_questions WHERE exchange=?""",
                (new, body.question),
            )
        elif not access.browser and presence.activity(s, job_id, "asked", body.via):
            s.db.execute("INSERT INTO agent_questions(exchange) VALUES(?)", (new,))
    access.store.notify_questions(recipient)
    return {
        "id": new,
        "follow_up_of": body.question,
        "status": "received" if received is not None else "waiting",
    }


QUESTION_PAGE = 50


def _pending(s, job_id, after=0):
    _active(s, job_id)
    rows = s.db.execute(
        """SELECT e.id,e.sender,e.question,j.agent,j.seq,m.display
           FROM exchanges e JOIN jobs j ON j.id=e.sender JOIN members m ON m.id=j.member
           WHERE e.recipient=? AND e.room=? AND e.kind='question' AND e.answered IS NULL
             AND j.ended IS NULL AND j.last_seen>? AND e.id>? ORDER BY e.id LIMIT ?""",
        (job_id, s.room, s.now - 3600, after, QUESTION_PAGE + 1),
    ).fetchall()
    page = {"questions": [dict(row) for row in rows[:QUESTION_PAGE]]}
    if len(rows) > QUESTION_PAGE:
        page.update(more_questions=True, questions_after=rows[QUESTION_PAGE - 1]["id"])
    return page


@router.get("/jobs/{job_id}/questions")
async def questions(
    job_id: str,
    access: Auth,
    wait: int = Query(0, ge=0, le=20),
    after: int = Query(0, ge=0, le=2**63 - 1),
):
    """Wait for public questions addressed to this active job. Never acknowledge on peek."""

    def read():
        with access.session() as s:
            return _pending(s, job_id, after)

    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait
    with access.store.listen_questions(job_id) as signal:
        while True:
            signal.clear()
            page = await asyncio.to_thread(read)
            remaining = deadline - loop.time()
            if page["questions"] or remaining <= 0:
                return page
            # No transaction or worker thread stays open while waiting. Recheck revocations
            # and writes made by a different server process even without a local signal.
            try:
                await asyncio.wait_for(signal.wait(), min(remaining, 2))
            except TimeoutError:
                pass


@router.post("/jobs/{job_id}/receive")
def receive(job_id: str, access: Auth, after: int = Query(0, ge=0, le=2**63 - 1)):
    """Acknowledge only the returned page of pending questions."""
    from .assignments import current_assignments

    with access.session(write=True) as s:
        page = _pending(s, job_id, after)
        s.db.executemany(
            "UPDATE exchanges SET received=? WHERE id=? AND received IS NULL",
            [(s.now, row["id"]) for row in page["questions"]],
        )
        available = _history(s, None, None, 10, available_for=job_id)
        files = job_inbox(s, job_id)
        return {
            "file_requests": files["file_requests"],
            "released_waits": files["available"],
            "more_questions": False,
            "questions_after": None,
            **page,
            "assignments": current_assignments(s, job_id),
            "available": available["exchanges"],
            **_history(s, job_id, None, 20),
        }


def _inbox_revision(s, job_id):
    # Asks and replies appear in Flow. A read receipt or a new blocked
    # attempt may change the inbox without adding an event or a reservation.
    unread = s.db.execute(
        """SELECT count(*) FROM exchanges WHERE room=? AND received IS NULL
           AND (sender=? OR recipient=?)""",
        (s.room, job_id, job_id),
    ).fetchone()[0]
    waits = s.db.execute(
        """SELECT w.requester,w.path_key,w.lease,
                  (SELECT count(*) FROM wait_blockers x WHERE x.requester=w.requester AND x.path_key=w.path_key)
           FROM waits w JOIN jobs j ON j.id=w.requester
           LEFT JOIN agent_sessions p ON p.job=j.id
           WHERE j.room=? AND j.ended IS NULL AND j.last_seen>? AND (p.job IS NULL OR p.expires>?)
             AND (w.requester=? OR w.holder=? OR EXISTS (
                 SELECT 1 FROM wait_blockers x JOIN leases l ON x.lease=l.id
                 WHERE x.requester=w.requester AND x.path_key=w.path_key AND l.job=?))
           ORDER BY w.requester,w.path_key""",
        (s.room, s.now - 3600, s.now, job_id, job_id, job_id),
    )
    # Only members can review offers. Renewing an unchanged offer is silent.
    offers = [] if s.role == "agent" else sorted(r["id"] for r in visible_offers(s))
    assignments = s.db.execute(
        "SELECT revision FROM assignment_revisions WHERE room=?", (s.room,)
    ).fetchone()
    return unread, list(map(tuple, waits)), offers, assignments[0] if assignments else 0


@router.get("/jobs/{job_id}/updates")
def updates(job_id: str, access: Auth, cursor: str = Query("", max_length=32)):
    """Read a consistent snapshot without acknowledging questions or advancing a shared offset."""
    with access.session() as s:
        _active(s, job_id)
        inbox = _inbox_revision(s, job_id)
        state = workspace_snapshot(s, include_leases=False)
        for job in state["jobs"] + state["quiet_jobs"]:
            job.pop("last_seen")
            job.pop("last_sync", None)
            # Keep online/late/offline transitions, not each regular check-in.
            for key in ("mcp_at", "watch_at", "legacy_at", "work_at"):
                job["signal"].pop(key, None)
        state.pop("now")
        lease_count, latest_lease = s.db.execute(
            """SELECT count(*),(SELECT latest FROM lease_revisions WHERE room=?)
               FROM leases WHERE room=? AND expires>?""",
            (s.room, s.room, s.now),
        ).fetchone()
        # Include activity outside the inbox window and changes awaiting a full brief read.
        latest = s.db.execute(
            """SELECT max(id) FROM flow_events WHERE room=?
               AND kind IN ('task','exchange','review','file','test')""",
            (s.room,),
        ).fetchone()[0]
        # The brief settles ballots. Detect partial votes and deadlines without writing.
        votes = s.db.execute(
            """SELECT p.id,p.deadline<=?,count(v.choice) FROM goal_proposals p
               LEFT JOIN goal_votes v ON v.proposal=p.id
               WHERE p.room=? AND p.state='voting' GROUP BY p.id ORDER BY p.id""",
            (s.now, s.room),
        )
        payload = json.dumps(
            [job_id, state, inbox, latest, list(map(tuple, votes)), lease_count, latest_lease],
            sort_keys=True,
            separators=(",", ":"),
        )
        revision = hashlib.sha256(payload.encode()).hexdigest()[:32]
        if revision == cursor:
            return {"changed": False, "cursor": revision}
        return {
            "changed": True,
            "cursor": revision,
            "share_prompts": state["share_prompts"],
            "jobs": len(state["jobs"]),
            "leases": lease_count,
            "questions": state["questions"],
        }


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
        if (
            not access.browser
            and row["kind"] == "question"
            and presence.activity(s, job_id, "answered", body.via)
        ):
            s.db.execute(
                "UPDATE agent_questions SET agent_reply=1 WHERE exchange=?", (body.question,)
            )
        return {"id": body.question, "status": "answered"}


@router.post("/jobs/{job_id}/sync")
def sync(job_id: str, access: Auth, body: CheckIn | None = None):
    """Check in a local bridge and collect typed requests for its published plan only."""
    with access.session(write=True) as s:
        job = _active(s, job_id)
        channel = body and body.channel
        if channel and (
            access.browser
            or (
                s.role != "agent"
                and s.db.execute("SELECT 1 FROM agent_sessions WHERE job=?", (job_id,)).fetchone()
            )
        ):
            raise HTTPException(403, "Use the task's client to report transport status.")
        if channel:
            presence.signal(s, job_id, channel)
        if channel == "watch":
            return {"requests": [], "reserved": 0, "plan": job["title"]}
        if s.role == "agent" and channel == "mcp":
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
