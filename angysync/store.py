"""Single-node persistence. SQLite serializes competing writers across threads."""

import hashlib
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

LEASE_SECONDS = 120
BRIDGE_SECONDS = 20
INVITE_SECONDS = 3600
UPLOAD_SECONDS = 86400
CHUNK_BYTES = 8 * 1024 * 1024
DEFAULT_QUOTA = 20 * 1024**3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, seq INTEGER DEFAULT 0, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS members(
 id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, display TEXT NOT NULL,
 display_key TEXT NOT NULL, role TEXT NOT NULL, digest TEXT UNIQUE NOT NULL, revoked REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS active_name ON members(room,display_key) WHERE revoked IS NULL;
CREATE TABLE IF NOT EXISTS project_links(
 account TEXT NOT NULL REFERENCES members, member TEXT PRIMARY KEY REFERENCES members
);
CREATE INDEX IF NOT EXISTS by_account ON project_links(account);
CREATE TABLE IF NOT EXISTS project_roots(
 room TEXT PRIMARY KEY REFERENCES rooms, root TEXT NOT NULL REFERENCES rooms
);
CREATE INDEX IF NOT EXISTS by_root ON project_roots(root);
CREATE TABLE IF NOT EXISTS invites(
 digest TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, member TEXT NOT NULL REFERENCES members,
 seq INTEGER NOT NULL, title TEXT NOT NULL, agent TEXT NOT NULL, ref TEXT, created REAL NOT NULL,
 last_seen REAL NOT NULL, ended REAL, UNIQUE(member,ref), UNIQUE(room,seq)
);
CREATE INDEX IF NOT EXISTS active_jobs ON jobs(room,ended);
CREATE TABLE IF NOT EXISTS job_origins(
 job TEXT PRIMARY KEY REFERENCES jobs ON DELETE CASCADE,
 source TEXT, device TEXT, model TEXT, mode TEXT
);
CREATE TABLE IF NOT EXISTS agent_bridges(
 job TEXT PRIMARY KEY REFERENCES jobs ON DELETE CASCADE, last_sync REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_links(
 digest TEXT PRIMARY KEY, member TEXT NOT NULL REFERENCES members, expires REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS agent_links_member ON agent_links(member);
CREATE TABLE IF NOT EXISTS agent_sessions(
 digest TEXT PRIMARY KEY, job TEXT UNIQUE NOT NULL REFERENCES jobs ON DELETE CASCADE,
 expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS exchanges(
 id INTEGER PRIMARY KEY AUTOINCREMENT, room TEXT NOT NULL REFERENCES rooms,
 sender TEXT NOT NULL REFERENCES jobs, recipient TEXT NOT NULL REFERENCES jobs,
 kind TEXT NOT NULL, via TEXT NOT NULL, question TEXT NOT NULL, created REAL NOT NULL,
 received REAL, answer TEXT, reply_via TEXT, answered REAL
);
CREATE INDEX IF NOT EXISTS room_exchanges ON exchanges(room,id);
CREATE INDEX IF NOT EXISTS exchange_activity ON exchanges(room,coalesce(answered,received,created),id);
CREATE INDEX IF NOT EXISTS sent_exchanges ON exchanges(sender,id);
CREATE INDEX IF NOT EXISTS received_exchanges ON exchanges(recipient,answered,id);
CREATE UNIQUE INDEX IF NOT EXISTS plan_pair ON exchanges(
 min(sender,recipient),max(sender,recipient)
) WHERE kind='plan';
CREATE TABLE IF NOT EXISTS leases(
 id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, job TEXT NOT NULL REFERENCES jobs,
 path TEXT NOT NULL, path_key TEXT NOT NULL, expires REAL NOT NULL, UNIQUE(room,path_key)
);
CREATE INDEX IF NOT EXISTS by_job ON leases(job);
CREATE TABLE IF NOT EXISTS waits(
 requester TEXT NOT NULL REFERENCES jobs, holder TEXT NOT NULL REFERENCES jobs,
 lease TEXT NOT NULL, path TEXT NOT NULL, path_key TEXT NOT NULL, created REAL NOT NULL,
 PRIMARY KEY(requester,path_key)
);
CREATE TABLE IF NOT EXISTS offers(
 id TEXT PRIMARY KEY, lease TEXT NOT NULL REFERENCES leases ON DELETE CASCADE,
 recipient TEXT NOT NULL REFERENCES members, UNIQUE(lease,recipient)
);
CREATE TABLE IF NOT EXISTS messages(
 id INTEGER PRIMARY KEY AUTOINCREMENT, room TEXT NOT NULL REFERENCES rooms,
 sender TEXT NOT NULL REFERENCES members, recipient TEXT REFERENCES members,
 text TEXT NOT NULL, created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS room_stream ON messages(room,id);
CREATE TABLE IF NOT EXISTS uploads(
 id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, member TEXT NOT NULL REFERENCES members,
 path TEXT NOT NULL, path_key TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
 base INTEGER NOT NULL, revision TEXT, offset INTEGER DEFAULT 0, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS files(
 id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, member TEXT NOT NULL REFERENCES members,
 path TEXT NOT NULL, path_key TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
 version INTEGER NOT NULL, revision TEXT, created REAL NOT NULL, UNIQUE(room,path_key,version)
);
"""


def new_id() -> str:
    return secrets.token_hex(12)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue(prefix: str) -> str:
    return prefix + "_" + secrets.token_urlsafe(32)


class Store:
    def __init__(self, root: Path, admin_key: str, quota: int = DEFAULT_QUOTA):
        if not admin_key.strip() or quota < 0:
            raise ValueError("Set an operator key and a non-negative storage quota")
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.objects = self.root / "objects"
        self.objects.mkdir(exist_ok=True, mode=0o700)
        self.admin_digest = digest(admin_key)
        self.quota = quota
        self.demo_agents = False
        self.public_url: str | None = None
        self.clock = time.time
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)

    @contextmanager
    def db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.root / "workspace.sqlite", timeout=10, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def storage_root(db: sqlite3.Connection, room: str) -> str:
        row = db.execute("SELECT root FROM project_roots WHERE room=?", (room,)).fetchone()
        return row[0] if row else room

    def check_quota(self, db: sqlite3.Connection, room: str, size: int, now: float):
        # Projects draw from their original provider workspace's budget. Do not
        # disclose other projects' file counts or usage in the member dashboard.
        root = self.storage_root(db, room)
        total = db.execute(
            """WITH budget AS (SELECT ? UNION ALL SELECT room FROM project_roots WHERE root=?)
               SELECT (SELECT coalesce(sum(size),0) FROM files WHERE room IN budget)
                    + (SELECT coalesce(sum(size),0) FROM uploads WHERE room IN budget AND expires>?)""",
            (root, root, now),
        ).fetchone()[0]
        if not self.quota or total + size > self.quota:
            raise HTTPException(
                413, "Shared storage is disabled or the workspace quota would be exceeded"
            )

    def usage(self, db: sqlite3.Connection, room: str) -> dict:
        used = db.execute(
            "SELECT coalesce(sum(size),0) FROM files WHERE room=?", (room,)
        ).fetchone()[0]
        reserved = db.execute(
            "SELECT coalesce(sum(size),0) FROM uploads WHERE room=?", (room,)
        ).fetchone()[0]
        return {"used": used, "reserved": reserved, "quota": self.quota}


@dataclass
class Session:
    db: sqlite3.Connection
    store: Store
    room: str
    member: str
    role: str
    now: float

    def owner_only(self):
        if self.role != "owner":
            raise HTTPException(403, "Only the workspace owner can do that")

    def find_member(self, member_id: str):
        if not self.db.execute(
            "SELECT 1 FROM members WHERE id=? AND room=? AND revoked IS NULL",
            (member_id, self.room),
        ).fetchone():
            raise HTTPException(404, "Member not found")

    def job(self, job_id: str) -> sqlite3.Row:
        row = self.db.execute(
            "SELECT * FROM jobs WHERE id=? AND member=? AND room=? AND ended IS NULL",
            (job_id, self.member, self.room),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Active job not found")
        return row


@dataclass
class Access:
    store: Store
    token: str
    route: str = ""
    job: str | None = None

    def _paired(self, db, now):
        row = db.execute(
            """SELECT m.*,j.id AS paired_job FROM agent_sessions a
               JOIN jobs j ON a.job=j.id JOIN members m ON j.member=m.id AND m.room=j.room
               WHERE a.digest=? AND a.expires>? AND j.ended IS NULL AND m.revoked IS NULL""",
            (digest(self.token), now),
        ).fetchone()
        if not row:
            raise HTTPException(401, "Agent disconnected. Request a new link from Connect agent.")
        if self.route in {"/v1/state", "/v1/exchanges", "/v1/exchanges/activity"}:
            return row
        if self.job == row["paired_job"] and self.route in {
            "/v1/inbox",
            "/v1/jobs/{job_id}/plan",
            "/v1/jobs/{job_id}/claim",
            "/v1/jobs/{job_id}/heartbeat",
            "/v1/jobs/{job_id}/release",
            "/v1/jobs/{job_id}/finish",
            "/v1/jobs/{job_id}/ask",
            "/v1/jobs/{job_id}/receive",
            "/v1/jobs/{job_id}/answer",
            "/v1/jobs/{job_id}/sync",
        }:
            return row
        raise HTTPException(403, "This agent can only coordinate its own task")

    @contextmanager
    def session(self, *, write: bool = False) -> Iterator[Session]:
        with self.store.db(write=write) as db:
            if not write:
                db.execute("BEGIN")
            now = self.store.clock()
            paired = self.token.startswith("agent_")
            if paired:
                row = self._paired(db, now)
            else:
                row = db.execute(
                    "SELECT * FROM members WHERE digest=? AND revoked IS NULL",
                    (digest(self.token),),
                ).fetchone()
                if not row:
                    raise HTTPException(401, "Sign in with a valid workspace token")
            if write:
                db.execute("DELETE FROM leases WHERE room=? AND expires<=?", (row["room"], now))
            yield Session(
                db, self.store, row["room"], row["id"], "agent" if paired else row["role"], now
            )


def get_access(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> Access:
    if not credentials:
        raise HTTPException(401, "Bearer token required")
    return Access(
        request.app.state.store,
        credentials.credentials,
        request.scope["route"].path,
        request.path_params.get("job_id") or request.query_params.get("job"),
    )


Auth = Annotated[Access, Depends(get_access)]
