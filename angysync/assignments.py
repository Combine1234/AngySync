"""An assignment is a public request between two jobs, never a command or a file lease."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from .coordination import Title
from .room import Body, Line, Name
from .store import Auth, Session

router = APIRouter(prefix="/v1", tags=["Agent assignments"])
Change = Literal["running", "blocked", "completed", "declined", "cancelled"]
MAX_ID = 2**63 - 1
TRANSITIONS = {
    "pending": {"running", "declined", "cancelled"},
    "running": {"running", "blocked", "completed", "cancelled"},
    "blocked": {"blocked", "running", "cancelled"},
}


class WorkItem(Body):
    to: str = Field(pattern=r"^[a-f0-9]{24}$")
    ref: Annotated[Name, Field(pattern=r"^[A-Za-z0-9._:-]+$")]
    task: Title


class WorkPlan(Body):
    tasks: list[WorkItem] = Field(min_length=1, max_length=16)


class Update(Body):
    status: Change
    note: Line | None = None
    revision: int | None = Field(default=None, ge=1, le=MAX_ID)


_SELECT = """
 SELECT w.*, a.seq sender_seq, b.seq recipient_seq,
        a.agent sender_agent,b.agent recipient_agent,
        a.member sender_member,b.member recipient_member,
        oa.model sender_model,ob.model recipient_model
 FROM job_assignments w
 JOIN jobs a ON a.id=w.sender AND a.room=w.room
 JOIN jobs b ON b.id=w.recipient AND b.room=w.room
 LEFT JOIN job_origins oa ON oa.job=a.id
 LEFT JOIN job_origins ob ON ob.job=b.id
 WHERE w.room=?
"""


def current_assignments(s: Session, job: str | None = None):
    """Include every outstanding item for visible jobs and a separate window of results."""
    clause, args = (
        (" AND (w.sender=? OR w.recipient=?)", [job, job])
        if job
        else (
            " AND ((a.ended IS NULL AND a.last_seen>?) OR (b.ended IS NULL AND b.last_seen>?))",
            [s.now - 3600, s.now - 3600],
        )
    )
    base = _SELECT + clause
    order = " ORDER BY w.updated DESC,w.id DESC"
    params = [s.room, *args]
    statuses = " ('pending','running','blocked')"
    # Open work is bounded per job. Applying one 100-item room limit can hide the
    # only assignment of a smaller team behind another team's busy queue.
    pending = s.db.execute(base + " AND w.status IN" + statuses + order, params)
    recent = s.db.execute(base + " AND w.status NOT IN" + statuses + order + " LIMIT 100", params)
    return [dict(row) for rows in (pending, recent) for row in rows]


@router.get("/assignments")
def history(
    access: Auth,
    job: str | None = Query(None, max_length=64),
    before: int | None = Query(None, ge=1, le=MAX_ID),
    limit: int = Query(50, ge=1, le=100),
    active: bool = False,
):
    """Room-scoped assignment history, including terminal results."""
    where = ""
    args = []
    if job:
        where += (
            " AND (a.seq=? OR b.seq=?)"
            if job.isascii() and job.isdecimal() and len(job) < 20
            else " AND (w.sender=? OR w.recipient=?)"
        )
        args.extend([job, job])
    if before:
        where += " AND w.id<?"
        args.append(before)
    if active:
        where += " AND w.status IN ('pending','running','blocked')"
    with access.session() as s:
        rows = s.db.execute(
            _SELECT + where + " ORDER BY w.id DESC LIMIT ?", [s.room, *args, limit + 1]
        ).fetchall()
        return {
            "assignments": list(map(dict, rows[:limit])),
            "before": rows[limit - 1]["id"] if len(rows) > limit else None,
        }


def _active(s: Session, job: str):
    if s.job(job)["last_seen"] <= s.now - 3600:
        raise HTTPException(409, "Resume your job before assigning or updating work.")


@router.post("/jobs/{job_id}/assignments", status_code=201)
def assign(job_id: str, body: WorkPlan, access: Auth):
    """Send all parts of a plan together. Repeating an identical ref returns the original row."""
    with access.session(write=True) as s:
        _active(s, job_id)
        if len({w.ref for w in body.tasks}) != len(body.tasks):
            raise HTTPException(422, "Use one unique reference per assignment.")
        ids = []
        for item in body.tasks:
            if item.to == job_id:
                raise HTTPException(422, "Choose another agent.")
            previous = s.db.execute(
                "SELECT * FROM job_assignments WHERE room=? AND sender=? AND ref=?",
                (s.room, job_id, item.ref),
            ).fetchone()
            if previous:
                if previous["recipient"] != item.to or previous["task"] != item.task:
                    raise HTTPException(
                        409, "Assignment reference already used for different work."
                    )
                ids.append(previous["id"])
                continue
            recipient = s.db.execute(
                """SELECT j.id FROM jobs j JOIN members m ON m.id=j.member
                   LEFT JOIN agent_sessions a ON a.job=j.id
                   WHERE j.room=? AND j.id=? AND j.ended IS NULL AND j.last_seen>?
                   AND m.revoked IS NULL AND (a.job IS NULL OR a.expires>?)""",
                (s.room, item.to, s.now - 3600, s.now),
            ).fetchone()
            if not recipient:
                raise HTTPException(404, "Active recipient not found.")
            if s.db.execute(
                """SELECT 1 FROM (SELECT ? AS job UNION ALL SELECT ?) actors
                JOIN job_assignments w ON w.sender=actors.job OR w.recipient=actors.job
                WHERE w.room=? AND w.status IN ('pending','running','blocked')
                GROUP BY actors.job HAVING count(*)>=100""",
                (job_id, item.to, s.room),
            ).fetchone():
                raise HTTPException(409, "Resolve outstanding assignments before adding more.")
            cursor = s.db.execute(
                """INSERT INTO job_assignments(room,sender,recipient,ref,task,status,created,updated)
                      VALUES(?,?,?,?,?,'pending',?,?)""",
                (s.room, job_id, item.to, item.ref, item.task, s.now, s.now),
            )
            ids.append(cursor.lastrowid)
        return {
            "assignments": [
                dict(s.db.execute(_SELECT + " AND w.id=?", (s.room, i)).fetchone()) for i in ids
            ]
        }


@router.post("/jobs/{job_id}/assignments/{assignment_id}")
def update(
    job_id: str, assignment_id: Annotated[int, Field(gt=0, le=MAX_ID)], body: Update, access: Auth
):
    """The recipient owns execution and reporting. Only the planner can cancel."""
    with access.session(write=True) as s:
        _active(s, job_id)
        row = s.db.execute(
            "SELECT * FROM job_assignments WHERE room=? AND id=?", (s.room, assignment_id)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Assignment not found.")
        required = "sender" if body.status == "cancelled" else "recipient"
        if row[required] != job_id:
            raise HTTPException(403, "This job cannot make that change.")
        if body.revision is not None and body.revision != row["revision"]:
            raise HTTPException(409, "Assignment changed. Refresh before updating.")
        if body.status not in TRANSITIONS.get(row["status"], set()):
            raise HTTPException(409, "This assignment cannot move to that status.")
        if body.status in ("blocked", "completed") and not body.note:
            raise HTTPException(422, "Include the blocker or a short result.")
        s.db.execute(
            """UPDATE job_assignments SET status=?,note=?,updated=?,revision=revision+1
                     WHERE room=? AND id=?""",
            (body.status, body.note, s.now, s.room, assignment_id),
        )
        return dict(s.db.execute(_SELECT + " AND w.id=?", (s.room, assignment_id)).fetchone())
