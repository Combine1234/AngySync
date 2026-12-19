"""Actions on the exact waiting task and reservation a member reviewed."""

import json

from fastapi import HTTPException

from .paths import key
from .store import Session, new_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS file_questions(
 exchange INTEGER PRIMARY KEY REFERENCES exchanges ON DELETE CASCADE,
 lease TEXT NOT NULL REFERENCES leases ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS questions_by_lease ON file_questions(lease,exchange);
CREATE TABLE IF NOT EXISTS offer_targets(
 offer TEXT PRIMARY KEY REFERENCES offers ON DELETE CASCADE,
 job TEXT NOT NULL REFERENCES jobs ON DELETE CASCADE
);
"""


def validate_wait(s: Session, lease: str, requester: str, holder: str, member: str):
    if not s.db.execute(
        """SELECT 1 FROM leases l JOIN jobs j ON j.room=l.room
           LEFT JOIN agent_sessions p ON p.job=j.id
           WHERE l.room=? AND l.id=? AND l.expires>? AND l.job=? AND j.id=?
             AND (EXISTS(SELECT 1 FROM waits WHERE requester=j.id AND lease=l.id)
               OR EXISTS(SELECT 1 FROM wait_blockers WHERE requester=j.id AND lease=l.id))
             AND j.member=? AND j.ended IS NULL AND j.last_seen>?
             AND (p.job IS NULL OR p.expires>?)""",
        (s.room, lease, s.now, holder, requester, member, s.now - 3600, s.now),
    ).fetchone():
        raise HTTPException(409, "Reservation or waiting task changed. Refresh your inbox.")


def review_question(s, lease, sender, recipient):
    validate_wait(s, lease, sender, recipient, s.member)
    if s.db.execute(
        """SELECT 1 FROM file_questions q JOIN exchanges e ON e.id=q.exchange
           WHERE q.lease=? AND e.room=? AND e.sender=? AND e.recipient=? AND e.answered IS NULL""",
        (lease, s.room, sender, recipient),
    ).fetchone():
        raise HTTPException(
            409, "There is already a question for this reservation. Check the reply."
        )


def check_offer(s, lease, recipient, waiting_job):
    if waiting_job:
        validate_wait(s, lease["id"], waiting_job, lease["job"], recipient)
    draft = s.db.execute(
        """SELECT paths FROM workspace_drafts WHERE room=? AND holder=? AND state='editing'""",
        (s.room, lease["job"]),
    ).fetchone()
    if draft and any(key(path) == lease["path_key"] for path in json.loads(draft["paths"])):
        raise HTTPException(
            409, "This file belongs to an active draft. Sync and pause the draft first."
        )


def make_offer(s, lease, recipient, waiting_job):
    check_offer(s, lease, recipient, waiting_job)
    old = s.db.execute(
        """SELECT o.id,t.job FROM offers o LEFT JOIN offer_targets t ON t.offer=o.id
           WHERE o.lease=? AND o.recipient=?""",
        (lease["id"], recipient),
    ).fetchone()
    if old:
        if old["job"] == waiting_job:
            return old["id"]
        # Buttons pointing at the old offer must fail instead of transferring to a new task.
        s.db.execute("DELETE FROM offers WHERE id=?", (old["id"],))
    uid = new_id()
    s.db.execute("INSERT INTO offers VALUES(?,?,?)", (uid, lease["id"], recipient))
    if waiting_job:
        s.db.execute("INSERT INTO offer_targets VALUES(?,?)", (uid, waiting_job))
    return uid


def check_draft(s, request, holder, paths):
    """Recheck a handoff started from the inbox inside the draft transaction."""
    if not request:
        return
    row = s.db.execute(
        """SELECT j.member,l.path_key FROM jobs j JOIN leases l ON l.room=j.room
           WHERE j.id=? AND l.id=? AND l.room=?""",
        (request.requester, request.lease, s.room),
    ).fetchone()
    if not row or row["path_key"] not in {key(path) for path in paths}:
        raise HTTPException(409, "Reservation or waiting task changed. Refresh your inbox.")
    validate_wait(s, request.lease, request.requester, holder, row["member"])
