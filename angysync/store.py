"""Single-node persistence. SQLite serializes competing writers across threads."""

import asyncio
import hashlib
import secrets
import shutil
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

LEASE_SECONDS = 120
BRIDGE_SECONDS = 20
INVITE_SECONDS = 3600
UPLOAD_SECONDS = 86400
CHUNK_BYTES = 8 * 1024 * 1024
DEFAULT_QUOTA = 20 * 1024**3
HOSTED_BYTES = 2_000_000_000
HOSTED_WORKSPACES = 3

_SESSION_TABLE = """CREATE TABLE IF NOT EXISTS browser_sessions(
 digest TEXT PRIMARY KEY, member TEXT NOT NULL REFERENCES members(id) ON DELETE CASCADE,
 member_digest TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL
)"""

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
CREATE TABLE IF NOT EXISTS workspace_trash(
 room TEXT PRIMARY KEY REFERENCES rooms, deleted_by TEXT NOT NULL REFERENCES members,
 deleted REAL NOT NULL, expires REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS workspace_expiry ON workspace_trash(expires);
CREATE TABLE IF NOT EXISTS account_spaces(
 room TEXT PRIMARY KEY REFERENCES rooms
);
CREATE VIEW IF NOT EXISTS active_memberships AS
 SELECT rowid AS joined,* FROM members WHERE revoked IS NULL
 AND room NOT IN (SELECT room FROM workspace_trash)
 AND room NOT IN (SELECT room FROM account_spaces);
CREATE TABLE IF NOT EXISTS discarded_objects(id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS prompt_settings(
 member TEXT PRIMARY KEY REFERENCES members, enabled INTEGER NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS project_roots(
 room TEXT PRIMARY KEY REFERENCES rooms, root TEXT NOT NULL REFERENCES rooms
);
CREATE INDEX IF NOT EXISTS by_root ON project_roots(root);
CREATE TABLE IF NOT EXISTS accounts(
 member TEXT PRIMARY KEY REFERENCES members ON DELETE CASCADE, username TEXT NOT NULL,
 username_key TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, changed REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS google_identities(
 member TEXT PRIMARY KEY REFERENCES members ON DELETE CASCADE, subject TEXT NOT NULL UNIQUE,
 email_hint TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS google_challenges(
 digest TEXT PRIMARY KEY, expires REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS google_expiry ON google_challenges(expires);
CREATE TABLE IF NOT EXISTS login_limits(
 bucket TEXT PRIMARY KEY, attempts INTEGER NOT NULL, expires REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS limits_expiry ON login_limits(expires);
CREATE TABLE IF NOT EXISTS invites(
 digest TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, member TEXT NOT NULL REFERENCES members,
 seq INTEGER NOT NULL, title TEXT NOT NULL, agent TEXT NOT NULL, ref TEXT, created REAL NOT NULL,
 last_seen REAL NOT NULL, ended REAL, UNIQUE(member,ref), UNIQUE(room,seq)
);
CREATE INDEX IF NOT EXISTS active_jobs ON jobs(room,ended);
CREATE TABLE IF NOT EXISTS job_assignments(
 id INTEGER PRIMARY KEY AUTOINCREMENT, room TEXT NOT NULL REFERENCES rooms ON DELETE CASCADE,
 sender TEXT NOT NULL REFERENCES jobs ON DELETE CASCADE,
 recipient TEXT NOT NULL REFERENCES jobs ON DELETE CASCADE,
 ref TEXT NOT NULL, task TEXT NOT NULL, status TEXT NOT NULL, note TEXT,
 created REAL NOT NULL, updated REAL NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
 UNIQUE(sender,ref), CHECK(sender<>recipient)
);
CREATE INDEX IF NOT EXISTS incoming_work ON job_assignments(recipient,status,id);
CREATE INDEX IF NOT EXISTS room_work ON job_assignments(room,id);
-- A bounded change marker also sees updates to older work, even in the same clock tick.
CREATE TABLE IF NOT EXISTS assignment_revisions(
 room TEXT PRIMARY KEY REFERENCES rooms ON DELETE CASCADE, revision INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS assignment_added AFTER INSERT ON job_assignments BEGIN
 INSERT INTO assignment_revisions VALUES(NEW.room,1)
 ON CONFLICT(room) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER IF NOT EXISTS assignment_changed AFTER UPDATE OF revision ON job_assignments BEGIN
 INSERT INTO assignment_revisions VALUES(NEW.room,1)
 ON CONFLICT(room) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER IF NOT EXISTS close_assignments AFTER UPDATE OF ended ON jobs
 WHEN OLD.ended IS NULL AND NEW.ended IS NOT NULL
 BEGIN
   UPDATE job_assignments SET status='stopped',updated=NEW.ended,revision=revision+1
    WHERE recipient=NEW.id AND status IN ('pending','running','blocked');
   UPDATE job_assignments SET status='cancelled',updated=NEW.ended,revision=revision+1
    WHERE sender=NEW.id AND status='pending';
 END;
CREATE TABLE IF NOT EXISTS job_subagents(
 job TEXT NOT NULL REFERENCES jobs ON DELETE CASCADE, ref TEXT NOT NULL,
 agent TEXT NOT NULL, task TEXT, status TEXT NOT NULL, progress TEXT,
 created REAL NOT NULL, updated REAL NOT NULL, PRIMARY KEY(job,ref)
);
CREATE TRIGGER IF NOT EXISTS stop_subagents AFTER UPDATE OF ended ON jobs
 WHEN OLD.ended IS NULL AND NEW.ended IS NOT NULL
 BEGIN
   UPDATE job_subagents SET status='stopped',updated=NEW.ended
    WHERE job=NEW.id AND status IN ('running','waiting','blocked');
 END;
CREATE TABLE IF NOT EXISTS job_origins(
 job TEXT PRIMARY KEY REFERENCES jobs ON DELETE CASCADE,
 source TEXT, device TEXT, model TEXT, mode TEXT
);
CREATE TABLE IF NOT EXISTS job_updates(
 id INTEGER PRIMARY KEY AUTOINCREMENT, room TEXT NOT NULL REFERENCES rooms,
 job TEXT NOT NULL REFERENCES jobs ON DELETE CASCADE, kind TEXT NOT NULL,
 title TEXT NOT NULL, source TEXT, device TEXT, model TEXT, mode TEXT, created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS room_updates ON job_updates(room,id);
CREATE INDEX IF NOT EXISTS task_updates ON job_updates(job,id);
-- Older databases have only the last title. Never reconstruct intermediate states.
INSERT INTO job_updates(room,job,kind,title,source,device,model,mode,created)
 SELECT j.room,j.id,'snapshot',j.title,o.source,o.device,o.model,o.mode,coalesce(j.ended,j.last_seen)
 FROM jobs j LEFT JOIN job_origins o ON o.job=j.id
 WHERE NOT EXISTS (SELECT 1 FROM job_updates u WHERE u.job=j.id)
 ORDER BY coalesce(j.ended,j.last_seen),j.seq;
CREATE TRIGGER IF NOT EXISTS record_ended_job AFTER UPDATE OF ended ON jobs
 WHEN OLD.ended IS NULL AND NEW.ended IS NOT NULL
 BEGIN
   INSERT INTO job_updates(room,job,kind,title,source,device,model,mode,created)
    SELECT NEW.room,NEW.id,'finished',NEW.title,o.source,o.device,o.model,o.mode,NEW.ended
    FROM jobs j LEFT JOIN job_origins o ON o.job=j.id WHERE j.id=NEW.id;
 END;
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
CREATE TABLE IF NOT EXISTS exchange_followups(
 previous INTEGER PRIMARY KEY REFERENCES exchanges ON DELETE CASCADE,
 next INTEGER UNIQUE NOT NULL REFERENCES exchanges ON DELETE CASCADE,
 actor TEXT NOT NULL REFERENCES jobs
);
CREATE UNIQUE INDEX IF NOT EXISTS plan_pair ON exchanges(
 min(sender,recipient),max(sender,recipient)
) WHERE kind='plan';
CREATE TABLE IF NOT EXISTS leases(
 id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms, job TEXT NOT NULL REFERENCES jobs,
 path TEXT NOT NULL, path_key TEXT NOT NULL, expires REAL NOT NULL, UNIQUE(room,path_key)
);
CREATE INDEX IF NOT EXISTS by_job ON leases(job);
CREATE INDEX IF NOT EXISTS by_room_expiry ON leases(room,expires);
-- Lease IDs and paths are immutable. The latest insertion plus the live count
-- catches replacements, releases and time-based expiry without hashing every path.
CREATE TABLE IF NOT EXISTS lease_revisions(
 room TEXT PRIMARY KEY REFERENCES rooms ON DELETE CASCADE, latest TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS lease_revision AFTER INSERT ON leases BEGIN
 INSERT INTO lease_revisions(room,latest) VALUES(NEW.room,NEW.id)
 ON CONFLICT(room) DO UPDATE SET latest=excluded.latest;
END;
CREATE TABLE IF NOT EXISTS waits(
 requester TEXT NOT NULL REFERENCES jobs, holder TEXT NOT NULL REFERENCES jobs,
 lease TEXT NOT NULL, path TEXT NOT NULL, path_key TEXT NOT NULL, created REAL NOT NULL,
 PRIMARY KEY(requester,path_key)
);
-- The first blocking lease stays in waits so existing rows remain valid.
CREATE TABLE IF NOT EXISTS wait_blockers(
 requester TEXT NOT NULL, path_key TEXT NOT NULL,
 lease TEXT NOT NULL REFERENCES leases ON DELETE CASCADE,
 PRIMARY KEY(requester,path_key,lease),
 FOREIGN KEY(requester,path_key) REFERENCES waits(requester,path_key) ON DELETE CASCADE
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_blocking_lease ON wait_blockers(lease);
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
CREATE TABLE IF NOT EXISTS draft_blobs(
 room TEXT NOT NULL REFERENCES rooms ON DELETE CASCADE,
 sha TEXT NOT NULL, size INTEGER NOT NULL, data BLOB, PRIMARY KEY(room,sha)
);
CREATE INDEX IF NOT EXISTS draft_usage ON draft_blobs(room,size);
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
CREATE INDEX IF NOT EXISTS by_file_room ON files(room,created);
CREATE INDEX IF NOT EXISTS by_upload_room ON uploads(room,expires);
CREATE TABLE IF NOT EXISTS trashed_files(
 file_id TEXT PRIMARY KEY REFERENCES files ON DELETE CASCADE,
 room TEXT NOT NULL REFERENCES rooms, path_key TEXT NOT NULL,
 trash TEXT NOT NULL, deleted_by TEXT NOT NULL REFERENCES members, deleted REAL NOT NULL,
 purging INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS trash_batches ON trashed_files(room,trash);
CREATE VIEW IF NOT EXISTS active_files AS SELECT f.* FROM files f
 WHERE NOT EXISTS (SELECT 1 FROM trashed_files t WHERE t.file_id=f.id);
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
        # The operator enables the hosted policy in the private data directory.
        # A frontend flag, project switch or a CLI restart cannot raise these caps.
        self.hosted = (self.root / "hosted.enabled").is_file()
        self.quota = min(HOSTED_BYTES, quota) if self.hosted else quota
        self.demo_agents = False
        self.public_url: str | None = None
        self.clock = time.time
        self._wait_lock = threading.Lock()
        self._waiters = {}
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)
        # Older installations required a password row for every signed-in device.
        # Rebuild only that foreign key, retaining live sessions and their expiry.
        with self.db(write=True) as db:
            legacy = any(
                r["table"] == "accounts"
                for r in db.execute("PRAGMA foreign_key_list(browser_sessions)")
            )
            if legacy:
                db.execute("ALTER TABLE browser_sessions RENAME TO password_sessions")
            db.execute(_SESSION_TABLE)
            if legacy:
                db.execute("""INSERT INTO browser_sessions(digest,member,member_digest,created,expires)
                           SELECT digest,member,member_digest,created,expires FROM password_sessions
                           ORDER BY rowid""")
                db.execute("DROP TABLE password_sessions")
            db.execute(
                "CREATE INDEX IF NOT EXISTS sessions_by_member ON browser_sessions(member,created)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS sessions_expiry ON browser_sessions(expires)")

    @contextmanager
    def listen_questions(self, job: str):
        """Register before reading to close the gap between checking and waiting."""
        event = asyncio.Event()
        listener = (asyncio.get_running_loop(), event)
        with self._wait_lock:
            self._waiters.setdefault(job, set()).add(listener)
        try:
            yield event
        finally:
            with self._wait_lock:
                self._waiters[job].discard(listener)
                if not self._waiters[job]:
                    del self._waiters[job]

    def notify_questions(self, job: str):
        with self._wait_lock:
            for loop, event in self._waiters.get(job, ()):
                # A listener can shut down after the transaction has committed.
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(event.set)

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
        if self.hosted:
            usage = self.usage(db, room)
            if not self.quota or size + usage["used"] + usage["reserved"] > self.quota:
                raise HTTPException(
                    413,
                    "This workspace has insufficient storage. All versions and pending uploads count.",
                )
            # Reserve the outstanding bytes across this disk, even for parallel uploads.
            pending = db.execute(
                """SELECT (SELECT coalesce(sum(size-offset),0) FROM uploads WHERE expires>?)
                       + (SELECT coalesce(sum(size),0) FROM draft_blobs WHERE data IS NULL)""",
                (now,),
            ).fetchone()[0]
            if shutil.disk_usage(self.objects).free < pending + size + 512 * 1024**2:
                raise HTTPException(
                    507, "This host has insufficient free space. Contact the operator."
                )
            return
        # Projects draw from their original provider workspace's budget. Do not
        # disclose other projects' file counts or usage in the member dashboard.
        root = self.storage_root(db, room)
        total = db.execute(
            """WITH budget AS (SELECT ? UNION ALL SELECT room FROM project_roots WHERE root=?)
               SELECT (SELECT coalesce(sum(size),0) FROM files WHERE room IN budget)
                    + (SELECT coalesce(sum(size),0) FROM draft_blobs WHERE room IN budget)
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
            "SELECT coalesce(sum(size),0) FROM uploads WHERE room=? AND expires>?",
            (room, self.clock()),
        ).fetchone()[0]
        for present, size in db.execute(
            "SELECT data IS NOT NULL,sum(size) FROM draft_blobs WHERE room=? GROUP BY data IS NOT NULL",
            (room,),
        ):
            if present:
                used += size
            else:
                reserved += size
        return {"used": used, "reserved": reserved, "quota": self.quota}


@dataclass
class Session:
    db: sqlite3.Connection
    store: Store
    room: str
    member: str
    role: str
    now: float

    def shares_prompts(self):
        return bool(
            self.db.execute(
                "SELECT 1 FROM prompt_settings WHERE member=? AND enabled=1", (self.member,)
            ).fetchone()
        )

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
    browser: bool = False
    expected_member: str | None = None
    project_member: str | None = None

    def _paired(self, db, now):
        row = db.execute(
            """SELECT m.*,j.id AS paired_job FROM agent_sessions a
               JOIN jobs j ON a.job=j.id JOIN members m ON j.member=m.id AND m.room=j.room
               WHERE a.digest=? AND a.expires>? AND j.ended IS NULL AND m.revoked IS NULL""",
            (digest(self.token), now),
        ).fetchone()
        if not row:
            raise HTTPException(401, "Agent disconnected. Request a new link from Connect agent.")
        if self.route in {
            "/v1/state",
            "/v1/exchanges",
            "/v1/exchanges/activity",
            "/v1/activity",
            "/v1/brief",
            "/v1/overview",
            "/v1/goals",
            "/v1/assignments",
        }:
            return row
        if self.job == row["paired_job"] and self.route in {
            "/v1/inbox",
            "/v1/jobs/{job_id}/plan",
            "/v1/jobs/{job_id}/prompt",
            "/v1/jobs/{job_id}/events",
            "/v1/jobs/{job_id}/devices",
            "/v1/jobs/{job_id}/device",
            "/v1/jobs/{job_id}/drafts",
            "/v1/jobs/{job_id}/drafts/{uid}/batch",
            "/v1/jobs/{job_id}/drafts/{uid}/batch/{batch}/{sha}",
            "/v1/jobs/{job_id}/drafts/{uid}/complete",
            "/v1/jobs/{job_id}/drafts/{uid}/blob/{batch}/{sha}",
            "/v1/jobs/{job_id}/drafts/{uid}/accept",
            "/v1/jobs/{job_id}/drafts/{uid}/warning",
            "/v1/jobs/{job_id}/drafts/{uid}/note",
            "/v1/jobs/{job_id}/outputs",
            "/v1/jobs/{job_id}/subagents",
            "/v1/jobs/{job_id}/assignments",
            "/v1/jobs/{job_id}/assignments/{assignment_id}",
            "/v1/jobs/{job_id}/claim",
            "/v1/jobs/{job_id}/heartbeat",
            "/v1/jobs/{job_id}/release",
            "/v1/jobs/{job_id}/finish",
            "/v1/jobs/{job_id}/ask",
            "/v1/jobs/{job_id}/receive",
            "/v1/jobs/{job_id}/questions",
            "/v1/jobs/{job_id}/updates",
            "/v1/jobs/{job_id}/continue",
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
            paired = not self.browser and self.token.startswith("agent_")
            if self.browser:
                row = db.execute(
                    """SELECT m.* FROM browser_sessions b JOIN members m ON m.id=b.member
                       WHERE b.digest=? AND b.expires>? AND m.revoked IS NULL
                         AND m.digest=b.member_digest""",
                    (digest(self.token), now),
                ).fetchone()
                if not row or (self.expected_member and row["id"] != self.expected_member):
                    raise HTTPException(401, "Sign in to this workspace again")
                # Scope each browser request independently. Two tabs may be working in
                # different projects, with the same session and different roles.
                if self.project_member:
                    row = db.execute(
                        """SELECT m.* FROM project_links p JOIN members m ON m.id=p.member
                           WHERE p.account=? AND p.member=? AND m.revoked IS NULL""",
                        (row["id"], self.project_member),
                    ).fetchone()
                    if not row:
                        raise HTTPException(
                            403,
                            "This project is no longer available.",
                            headers={"X-AngySync-Project-Ended": "1"},
                        )
            elif paired:
                row = self._paired(db, now)
            else:
                row = db.execute(
                    "SELECT * FROM members WHERE digest=? AND revoked IS NULL",
                    (digest(self.token),),
                ).fetchone()
                if not row:
                    raise HTTPException(401, "Sign in with a valid workspace token")
            # Login and the project picker belong to the account. A removed home
            # workspace must not lock its owner out of recovery or other rooms.
            if (
                not self.route.startswith(
                    ("/v1/projects", "/v1/auth/", "/v1/contact/inbox", "/v1/community/results")
                )
                and not db.execute(
                    "SELECT 1 FROM active_memberships WHERE id=?", (row["id"],)
                ).fetchone()
            ):
                raise HTTPException(
                    410,
                    "This workspace is no longer available.",
                    headers={"X-AngySync-Workspace-Removed": "1"},
                )
            if not paired and self.route.startswith("/v1/jobs/{job_id}/drafts"):
                raise HTTPException(403, "Use the selected device's task grant for draft transfer")
            if write:
                db.execute("DELETE FROM leases WHERE room=? AND expires<=?", (row["room"], now))
            yield Session(
                db, self.store, row["room"], row["id"], "agent" if paired else row["role"], now
            )


def session_cookie(request: Request) -> str:
    if request.url.hostname in ("127.0.0.1", "localhost", "::1") and request.url.scheme == "http":
        return "angysync_local_" + str(request.url.port or 80)
    return "__Host-angysync"


def check_browser(request: Request):
    """No form submits, cross-origin embeds or ambient cookie-only requests."""
    if request.headers.get("x-angysync-client") != "web" or request.headers.get(
        "sec-fetch-site", "same-origin"
    ) not in ("same-origin", "none"):
        raise HTTPException(403, "Use this workspace's sign-in page")
    if origin := request.headers.get("origin"):
        try:
            parsed = urlsplit(origin)
            scheme = "https" if session_cookie(request).startswith("__Host-") else "http"
            if parsed.scheme == scheme and parsed.netloc.lower() == request.headers["host"].lower():
                return
        except (KeyError, ValueError):
            pass
        raise HTTPException(403, "The sign-in origin does not match this workspace")


def get_access(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> Access:
    if credentials:
        token = credentials.credentials
    else:
        token = request.cookies.get(session_cookie(request))
        if not token or "authorization" in request.headers:
            raise HTTPException(401, "Sign in or provide a workspace token")
        check_browser(request)
    project = request.headers.get("x-angysync-project")
    route = request.scope["route"].path
    if project and (credentials or route.startswith(("/v1/auth/", "/v1/projects"))):
        raise HTTPException(400, "Use the original account for this request")
    return Access(
        request.app.state.store,
        token,
        route,
        request.path_params.get("job_id") or request.query_params.get("job"),
        browser=credentials is None,
        expected_member=request.headers.get("x-angysync-member"),
        project_member=project,
    )


Auth = Annotated[Access, Depends(get_access)]
