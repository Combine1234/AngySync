"""Draft metadata and permissions. Hold a single write transaction for every state change."""

import json

from fastapi import HTTPException

from . import devices
from .coordination import overlapping, reserve
from .draft_rules import in_scope
from .paths import key

SCHEMA = """
CREATE TABLE IF NOT EXISTS workspace_drafts(
 id TEXT PRIMARY KEY,room TEXT NOT NULL REFERENCES rooms ON DELETE CASCADE,
 holder TEXT NOT NULL REFERENCES jobs ON DELETE CASCADE,
 title TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,
 goal INTEGER NOT NULL,state TEXT NOT NULL,paths TEXT NOT NULL,
 batch TEXT,files TEXT,git TEXT,pending_id TEXT,pending_files TEXT,pending_git TEXT,
 note TEXT NOT NULL DEFAULT '',outcome TEXT NOT NULL DEFAULT 'unknown',
 assignment TEXT,assignment_revision INTEGER,
 updated REAL NOT NULL,warning TEXT,saved REAL,
 reported_by TEXT,test_batch TEXT,reported_at REAL
);
CREATE INDEX IF NOT EXISTS draft_by_room ON workspace_drafts(room,state,updated);
-- An existing reservation may be used by a draft without becoming its property.
-- Expiration, release or job cleanup removes the exact association automatically.
CREATE TABLE IF NOT EXISTS draft_leases(
 draft TEXT NOT NULL REFERENCES workspace_drafts ON DELETE CASCADE,
 lease TEXT NOT NULL UNIQUE REFERENCES leases ON DELETE CASCADE,
 PRIMARY KEY(draft, lease)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS draft_refs(
 draft TEXT NOT NULL REFERENCES workspace_drafts ON DELETE CASCADE,
 room TEXT NOT NULL,sha TEXT NOT NULL,PRIMARY KEY(draft,sha),
 FOREIGN KEY(room,sha) REFERENCES draft_blobs(room,sha) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS draft_refs_by_hash ON draft_refs(room,sha);
CREATE TRIGGER IF NOT EXISTS draft_release_content AFTER DELETE ON draft_refs
 WHEN NOT EXISTS(SELECT 1 FROM draft_refs WHERE room=OLD.room AND sha=OLD.sha)
 BEGIN
 DELETE FROM draft_blobs WHERE room=OLD.room AND sha=OLD.sha;
 END;
CREATE TABLE IF NOT EXISTS draft_attempts(
 draft TEXT NOT NULL REFERENCES workspace_drafts ON DELETE CASCADE,
 revision INTEGER NOT NULL,job TEXT NOT NULL REFERENCES jobs ON DELETE CASCADE,
 device TEXT REFERENCES trusted_devices ON DELETE SET NULL,batch TEXT,created REAL NOT NULL,
 PRIMARY KEY(draft,revision)
);
CREATE TRIGGER IF NOT EXISTS draft_first_attempt AFTER INSERT ON workspace_drafts
 BEGIN
 INSERT INTO draft_attempts SELECT NEW.id,NEW.revision,NEW.holder,id,NEW.batch,NEW.updated
 FROM trusted_devices WHERE room=NEW.room AND job=NEW.holder;
 END;
CREATE TRIGGER IF NOT EXISTS draft_next_attempt AFTER UPDATE OF holder,state ON workspace_drafts
 WHEN NEW.state='editing' AND (NEW.holder<>OLD.holder OR OLD.state<>'editing')
 BEGIN
 INSERT INTO draft_attempts SELECT NEW.id,NEW.revision,NEW.holder,id,NEW.batch,NEW.updated
 FROM trusted_devices WHERE room=NEW.room AND job=NEW.holder;
 END;
CREATE UNIQUE INDEX IF NOT EXISTS draft_writer ON workspace_drafts(holder)
 WHERE state='editing';
CREATE UNIQUE INDEX IF NOT EXISTS draft_assignment ON workspace_drafts(room,assignment)
 WHERE state IN ('editing','paused') AND assignment IS NOT NULL;
CREATE TABLE IF NOT EXISTS draft_takes(
 job TEXT PRIMARY KEY REFERENCES jobs ON DELETE CASCADE,
 draft TEXT NOT NULL REFERENCES workspace_drafts ON DELETE CASCADE,
 revision INTEGER NOT NULL,expires REAL NOT NULL,warning TEXT
);
CREATE TRIGGER IF NOT EXISTS draft_on_job_finish AFTER UPDATE OF ended ON jobs
 WHEN NEW.ended IS NOT NULL AND OLD.ended IS NULL BEGIN
 DELETE FROM draft_takes WHERE job=NEW.id;
 UPDATE workspace_drafts SET state='paused',revision=revision+1,updated=NEW.ended
 WHERE holder=NEW.id AND state='editing';
 END;
CREATE TRIGGER IF NOT EXISTS draft_stop_event AFTER UPDATE OF pending_id,state ON workspace_drafts
 WHEN OLD.pending_id IS NOT NULL AND (NEW.pending_id IS NOT OLD.pending_id OR NEW.state<>'editing')
 BEGIN
 UPDATE flow_events SET status='failed',label='Draft upload superseded'
 WHERE room=OLD.room AND job=OLD.holder AND ref='draft-'||OLD.pending_id
 AND status='running' AND NEW.batch IS NOT OLD.pending_id;
 END;
"""


def task(s, uid):
    row = s.db.execute(
        "SELECT * FROM workspace_drafts WHERE id=? AND room=?", (uid, s.room)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Draft not found")
    return row


def check_revision(row, revision):
    if row["revision"] != revision or row["state"] not in ("editing", "paused"):
        raise HTTPException(409, "Draft changed. Review the latest checkpoint first.")


def verify_paths(s, job, paths):
    s.job(job)
    device = devices.approved(s, job)
    folders = json.loads(device["folders"])
    if not paths or not all(in_scope(name, folders) for name in paths):
        raise HTTPException(403, "Approve the required source folders on this device first")


def _legacy_assignments(s):
    # Some providers already store string IDs in their optional assignment table.
    fields = {r[1] for r in s.db.execute("PRAGMA table_info(assignments)")}
    return {"id", "room", "sender", "recipient", "ref", "task", "status", "revision"} <= fields


def assignment_matches(s, uid, revision, recipient=None):
    if not uid:
        return True
    # Only the canonical decimal spelling can identify a native assignment.
    # SQLite would otherwise also match e.g. "01" and "1e0" and defeat draft uniqueness.
    rows = s.db.execute(
        """SELECT recipient,revision,status FROM job_assignments
           WHERE room=? AND id=? AND CAST(id AS TEXT)=?""",
        (s.room, uid, uid),
    ).fetchall()
    if _legacy_assignments(s):
        rows.extend(
            s.db.execute(
                """SELECT recipient,revision,status FROM assignments
               WHERE room=? AND id=? AND CAST(id AS TEXT)=? LIMIT 2""",
                (s.room, uid, uid),
            )
        )
    # A collision between services needs review, never an implicit reassignment.
    return (
        len(rows) == 1
        and rows[0]["revision"] == revision
        and (recipient is None or rows[0]["recipient"] == recipient)
        and rows[0]["status"] in ("running", "blocked")
    )


def check_assignment(s, row):
    if not assignment_matches(s, row["assignment"], row["assignment_revision"]):
        raise HTTPException(409, "The assignment changed. Review it before continuing.")


def locks(s):
    return {
        r["path_key"]: r
        for r in s.db.execute("SELECT * FROM leases WHERE room=? AND expires>?", (s.room, s.now))
    }


def held_elsewhere(s, job, paths):
    return any(lease["job"] != job for name in paths for lease in overlapping(s, key(name)))


def acquire(s, uid, job, paths):
    if held_elsewhere(s, job, paths):
        raise HTTPException(409, "A teammate still holds a reservation")
    held = locks(s)
    for name in paths:
        lease = held.get(key(name))
        result = reserve(s, job, name, lease["id"] if lease else None)
        if lease is None:
            s.db.execute("INSERT INTO draft_leases VALUES(?,?)", (uid, result["id"]))


def release(s, row):
    """Never infer ownership from paths, including for drafts from older databases."""
    if row["state"] == "editing":
        s.db.execute(
            """DELETE FROM leases WHERE room=? AND job=?
               AND id IN (SELECT lease FROM draft_leases WHERE draft=?)""",
            (s.room, row["holder"], row["id"]),
        )


def require_locks(s, row):
    held = locks(s)
    if any(
        key(p) not in held or held[key(p)]["job"] != row["holder"] for p in json.loads(row["paths"])
    ):
        raise HTTPException(409, "Draft reservations expired. Review the draft and resume first.")


def writer(s, uid, job, revision):
    row = task(s, uid)
    check_revision(row, revision)
    if row["holder"] != job or row["state"] != "editing":
        raise HTTPException(403, "This connection no longer holds the draft")
    check_assignment(s, row)
    verify_paths(s, job, json.loads(row["paths"]))
    require_locks(s, row)
    return row


def prune(s, uid, entries):
    keep = {item["sha256"] for item in entries}
    for obj in s.db.execute(
        "SELECT sha FROM draft_refs WHERE draft=? AND room=?", (uid, s.room)
    ).fetchall():
        if obj["sha"] not in keep:
            s.db.execute(
                "DELETE FROM draft_refs WHERE room=? AND draft=? AND sha=?",
                (s.room, uid, obj["sha"]),
            )


def previous_editor(s, row):
    return bool(
        s.db.execute(
            """SELECT 1 FROM draft_attempts a JOIN jobs j ON j.id=a.job
            WHERE a.draft=? AND j.room=? AND j.member=? AND a.job<>?""",
            (row["id"], s.room, s.member, row["holder"]),
        ).fetchone()
    )


def describe(s, row, held=None):
    held = locks(s) if held is None else held
    item = dict(row)
    item["paths"] = json.loads(item["paths"])
    item["files"] = json.loads(item["files"] or "[]")
    item["assignment_changed"] = not assignment_matches(
        s, item["assignment"], item["assignment_revision"]
    )
    pending = json.loads(item.pop("pending_files") or "[]")
    item.pop("pending_git")
    item["transferring"] = bool(item.pop("pending_id"))
    missing = {
        r[0]
        for r in s.db.execute(
            """SELECT sha FROM draft_refs JOIN draft_blobs USING(room,sha)
              WHERE draft=? AND data IS NULL""",
            (row["id"],),
        )
    }
    item["pending"] = sum(f["sha256"] in missing for f in pending)
    item["changing"] = [f["path"] for f in pending if f not in item["files"]]
    item["reserved"] = sum(
        key(p) in held and held[key(p)]["job"] == item["holder"] for p in item["paths"]
    )
    item["blocked"] = held_elsewhere(s, item["holder"], item["paths"])
    request = s.db.execute(
        """SELECT t.job,t.expires,t.warning FROM draft_takes t JOIN jobs j ON j.id=t.job
        WHERE t.draft=? AND t.revision=? AND t.expires>? AND j.member=? AND j.ended IS NULL""",
        (row["id"], row["revision"], s.now, s.member),
    ).fetchone()
    item["take"] = dict(request) if request else None
    item["previous"] = previous_editor(s, row)
    item.update(
        dict(
            s.db.execute(
                """SELECT m.display,m.id AS member,j.agent,j.seq FROM jobs j
           JOIN members m ON j.member=m.id WHERE j.id=?""",
                (row["holder"],),
            ).fetchone()
        )
    )
    return item


def summaries(s):
    held = locks(s)
    return [
        describe(s, r, held)
        for r in s.db.execute(
            """SELECT * FROM workspace_drafts WHERE room=? AND state IN ('editing','paused')
           ORDER BY updated DESC LIMIT 50""",
            (s.room,),
        )
    ]


def assignments(s):
    rows = list(
        s.db.execute(
            """SELECT id,room,sender,recipient,ref,task,status,revision FROM job_assignments
           WHERE room=? AND status IN ('pending','running','blocked')
           ORDER BY updated DESC,id DESC LIMIT 100""",
            (s.room,),
        )
    )
    if len(rows) < 100 and _legacy_assignments(s):
        rows.extend(
            s.db.execute(
                """SELECT id,room,sender,recipient,ref,task,status,revision FROM assignments
               WHERE room=? AND status IN ('pending','running','blocked')
               ORDER BY revision DESC,id LIMIT ?""",
                (s.room, 100 - len(rows)),
            )
        )
    return list(map(dict, rows))


def published(s):
    """Keep the handoff note and evidence, without retaining a second copy of the payload."""
    return [
        dict(r, previous=previous_editor(s, r))
        for r in s.db.execute(
            """SELECT d.id,d.holder,d.title,d.goal,d.batch,d.updated,d.outcome,d.note,
                  d.test_batch,d.reported_at,d.reported_by,m.display,j.seq
           FROM workspace_drafts d JOIN jobs j ON d.holder=j.id JOIN members m ON m.id=j.member
           WHERE d.room=? AND d.state='published' ORDER BY d.updated DESC LIMIT 5""",
            (s.room,),
        )
    ]


def offered(s, job):
    return s.db.execute(
        """SELECT d.* FROM draft_takes t JOIN workspace_drafts d ON d.id=t.draft
           WHERE t.job=? AND t.expires>? AND d.room=? AND d.revision=t.revision
           AND d.state IN ('editing','paused')""",
        (job, s.now, s.room),
    ).fetchone()
