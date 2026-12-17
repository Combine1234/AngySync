"""A separately approved, rotating device grant. A job alone cannot authorize one."""

import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, field_validator

from .coordination import Job, begin
from .pairing import SESSION_TTL
from .paths import key, portable
from .room import Body, Name
from .store import Auth, Session, digest, issue, new_id

router = APIRouter(prefix="/v1", tags=["Trusted projects"])
DEVICE_SECONDS = 30 * 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS trusted_devices(
 id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms ON DELETE CASCADE,
 member TEXT NOT NULL REFERENCES members ON DELETE CASCADE,
 job TEXT UNIQUE REFERENCES jobs ON DELETE SET NULL, name TEXT NOT NULL,
 agent TEXT NOT NULL, fingerprint TEXT NOT NULL, proof TEXT UNIQUE NOT NULL,
 folders TEXT NOT NULL, created REAL NOT NULL, approved REAL, expires REAL NOT NULL,
 UNIQUE(member, fingerprint, agent)
);
CREATE INDEX IF NOT EXISTS devices_by_member ON trusted_devices(member,expires);
-- Match Core's trash lifecycle without reviving credentials during recovery.
CREATE TRIGGER IF NOT EXISTS forget_trashed_devices AFTER INSERT ON workspace_trash
 BEGIN
 DELETE FROM agent_links WHERE member IN (SELECT id FROM members WHERE room=NEW.room);
 DELETE FROM agent_sessions WHERE job IN (SELECT id FROM jobs WHERE room=NEW.room);
 DELETE FROM trusted_devices WHERE room=NEW.room;
 UPDATE jobs SET ended=NEW.deleted WHERE room=NEW.room AND ended IS NULL;
 DELETE FROM leases WHERE room=NEW.room;
 END;
CREATE TRIGGER IF NOT EXISTS forget_removed_device AFTER UPDATE OF revoked,digest ON members
 WHEN NEW.revoked IS NOT NULL OR OLD.digest<>NEW.digest
 BEGIN
 DELETE FROM agent_sessions WHERE job IN (SELECT job FROM trusted_devices WHERE member=NEW.id);
 DELETE FROM trusted_devices WHERE member=NEW.id;
 END;
"""
Hash = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Id = Annotated[str, Field(pattern="^[0-9a-f]{24}$")]


class Registration(Body):
    name: Name
    room: Id
    fingerprint: Hash
    proof: Hash
    folders: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("name")
    @classmethod
    def nickname(cls, v):
        if any(c in v for c in "/\\:@"):
            raise ValueError("Choose a public device nickname")
        return v

    @field_validator("folders")
    @classmethod
    def safe_dirs(cls, folders):
        return normalize_folders(folders)


def normalize_folders(folders):
    result = []
    for folder in folders:
        p = portable(folder)
        if len(p) > 200 or any(
            part.startswith(".")
            or part.casefold()
            in {
                "node_modules",
                "venv",
                "dist",
                "build",
                "private-data",
                "__pycache__",
                "credentials",
                "secrets",
                "target",
                "vendor",
                "angysync-data",
            }
            for part in p.split("/")
        ):
            raise ValueError("Choose a project source directory")
        if key(p) not in {key(f) for f in result}:
            result.append(p)
    return result


class Renewal(Body):
    device: Id
    secret: str = Field(pattern=r"^device_[a-zA-Z0-9_-]{43}$")
    room: Id
    fingerprint: Hash
    proof: Hash


def list_devices(s):
    if s.role == "agent":
        return []
    return [
        {**dict(row), "folders": json.loads(row["folders"])}
        for row in s.db.execute(
            """SELECT id,job,name,agent,folders,created,approved,expires FROM trusted_devices
           WHERE member=? AND room=? AND expires>? ORDER BY created DESC""",
            (s.member, s.room, s.now),
        )
    ]


def approved(s, job):
    row = s.db.execute(
        """SELECT * FROM trusted_devices WHERE job=? AND room=? AND member=?
           AND approved IS NOT NULL AND expires>?""",
        (job, s.room, s.member, s.now),
    ).fetchone()
    if not row:
        raise HTTPException(403, "Approve this device and its folders first")
    return row


@router.post("/jobs/{job_id}/devices", status_code=201)
def register(job_id: Id, body: Registration, access: Auth):
    with access.session(write=True) as s:
        job = s.job(job_id)
        if s.role != "agent" or s.room != body.room:
            raise HTTPException(403, "Pair this project in the correct workspace first")
        s.db.execute("DELETE FROM trusted_devices WHERE member=? AND expires<=?", (s.member, s.now))
        if s.db.execute(
            """SELECT 1 FROM trusted_devices WHERE member=?
            AND (job=? OR (fingerprint=? AND agent=?) OR proof=?)""",
            (s.member, job_id, body.fingerprint, job["agent"], body.proof),
        ).fetchone():
            raise HTTPException(409, "Forget the existing registration before replacing it")
        if (
            s.db.execute(
                "SELECT count(*) FROM trusted_devices WHERE member=?", (s.member,)
            ).fetchone()[0]
            >= 12
        ):
            raise HTTPException(409, "Forget an unused device before registering another")
        uid = new_id()
        s.db.execute(
            """INSERT INTO trusted_devices
            (id,room,member,job,name,agent,fingerprint,proof,folders,created,expires)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                uid,
                s.room,
                s.member,
                job_id,
                body.name,
                job["agent"],
                body.fingerprint,
                body.proof,
                json.dumps(body.folders),
                s.now,
                s.now + 600,
            ),
        )
        return {"id": uid, "room": s.room, "folders": body.folders, "expires": s.now + 600}


@router.post("/devices/{uid}/approve")
def approve(uid: Id, access: Auth):
    with access.session(write=True) as s:
        cur = s.db.execute(
            """UPDATE trusted_devices SET approved=?,expires=?
               WHERE id=? AND member=? AND room=? AND approved IS NULL AND expires>?
               AND job IN (SELECT id FROM jobs WHERE ended IS NULL)""",
            (s.now, s.now + DEVICE_SECONDS, uid, s.member, s.room, s.now),
        )
        if not cur.rowcount:
            raise HTTPException(404, "This request has expired or was already reviewed")
        return {"approved": uid}


def revoke_device(s, uid):
    row = s.db.execute(
        "DELETE FROM trusted_devices WHERE id=? AND member=? AND room=? RETURNING job",
        (uid, s.member, s.room),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Device not found")
    s.db.execute("DELETE FROM agent_sessions WHERE job=?", (row["job"],))
    s.db.execute("UPDATE jobs SET ended=? WHERE id=? AND ended IS NULL", (s.now, row["job"]))
    s.db.execute("DELETE FROM leases WHERE job=?", (row["job"],))
    s.db.execute("DELETE FROM waits WHERE requester=?", (row["job"],))
    return {"forgotten": uid}


@router.delete("/devices/{uid}")
def forget(uid: Id, access: Auth):
    with access.session(write=True) as s:
        return revoke_device(s, uid)


@router.post("/jobs/{job_id}/disconnect")
def disconnect(job_id: Id, access: Auth):
    """Explicit member disconnect also retires the device, unlike finishing one task."""
    with access.session(write=True) as s:
        row = s.db.execute(
            "SELECT id FROM trusted_devices WHERE job=? AND member=? AND room=?",
            (job_id, s.member, s.room),
        ).fetchone()
        if row:
            return revoke_device(s, row["id"])
        s.job(job_id)
        if not s.db.execute("DELETE FROM agent_sessions WHERE job=?", (job_id,)).rowcount:
            raise HTTPException(404, "Connected agent not found")
        s.db.execute("UPDATE jobs SET ended=? WHERE id=?", (s.now, job_id))
        s.db.execute("DELETE FROM leases WHERE job=?", (job_id,))
        s.db.execute("DELETE FROM waits WHERE requester=?", (job_id,))
        return {"disconnected": job_id}


@router.get("/jobs/{job_id}/device")
def lookup(job_id: Id, access: Auth):
    with access.session() as s:
        s.job(job_id)
        row = approved(s, job_id)
        return {
            "id": row["id"],
            "room": s.room,
            "folders": json.loads(row["folders"]),
            "expires": row["expires"],
        }


@router.post("/devices/resume")
def resume(body: Renewal, request: Request):
    store = request.app.state.store
    with store.db(write=True) as db:
        now = store.clock()
        row = db.execute(
            """SELECT d.* FROM trusted_devices d JOIN active_memberships m ON m.id=d.member AND m.room=d.room
               WHERE d.id=? AND d.room=? AND d.fingerprint=? AND d.proof=? AND d.expires>?
               AND d.approved IS NOT NULL AND m.revoked IS NULL""",
            (body.device, body.room, body.fingerprint, digest(body.secret), now),
        ).fetchone()
        if not row or body.proof == row["proof"]:
            raise HTTPException(401, "Device approval is invalid or expired. Check the workspace.")
        if db.execute("SELECT 1 FROM trusted_devices WHERE proof=?", (body.proof,)).fetchone():
            raise HTTPException(409, "Use a fresh device key")
        s = Session(db, store, row["room"], row["member"], "agent", now)
        # An expired attempt can leave a recoverable draft, never a writable stale task.
        old = row["job"]
        db.execute("DELETE FROM agent_sessions WHERE job=?", (old,))
        db.execute("UPDATE jobs SET ended=? WHERE id=? AND ended IS NULL", (now, old))
        db.execute("DELETE FROM leases WHERE job=?", (old,))
        db.execute("DELETE FROM waits WHERE requester=?", (old,))
        job = begin(
            s,
            Job(title="Ready to choose work", agent=row["agent"], device=row["name"], source="cli"),
        )
        token = issue("agent")
        db.execute(
            "INSERT INTO agent_sessions VALUES(?,?,?)",
            (digest(token), job["id"], now + SESSION_TTL),
        )
        db.execute(
            "UPDATE trusted_devices SET job=?,proof=?,expires=? WHERE id=?",
            (job["id"], body.proof, now + DEVICE_SECONDS, body.device),
        )
        return {
            **job,
            "token": token,
            "room": s.room,
            "expires": now + SESSION_TTL,
            "folders": json.loads(row["folders"]),
        }
