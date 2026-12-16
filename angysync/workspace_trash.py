"""Recoverable workspace removal. Only the server clock controls expiry."""

import asyncio
import logging
import re
import sqlite3
from contextlib import asynccontextmanager

from .store import Session, Store, new_id

RETENTION = 7 * 24 * 60 * 60
SWEEP_SECONDS = 60
log = logging.getLogger(__name__)


def deleted_workspaces(s: Session):
    """Only the owner can see a deleted name or recover the workspace."""
    return s.db.execute(
        """SELECT t.room,t.deleted,t.expires,m.id,r.name FROM workspace_trash t
           JOIN members m ON m.id=t.deleted_by AND m.room=t.room
           JOIN rooms r ON r.id=t.room WHERE m.role='owner' AND m.revoked IS NULL
           AND t.expires>? AND (m.id=? OR m.id IN
             (SELECT member FROM project_links WHERE account=?))
           ORDER BY t.expires,t.room""",
        (s.now, s.member, s.member),
    ).fetchall()


def move_to_trash(s: Session, entry):
    room = entry["room"]
    expires = s.now + RETENTION
    s.db.execute(
        "INSERT INTO workspace_trash(room,deleted_by,deleted,expires) VALUES(?,?,?,?)",
        (room, entry["id"], s.now, expires),
    )
    # Revoke outstanding grants in the same transaction. Restoring the room
    # must not reconnect an old agent, revive an invitation or resume a write.
    s.db.execute("DELETE FROM invites WHERE room=?", (room,))
    s.db.execute(
        "DELETE FROM agent_links WHERE member IN (SELECT id FROM members WHERE room=?)", (room,)
    )
    s.db.execute("UPDATE jobs SET ended=? WHERE room=? AND ended IS NULL", (s.now, room))
    for table in ("agent_sessions", "agent_bridges"):
        s.db.execute(
            f"DELETE FROM {table} WHERE job IN (SELECT id FROM jobs WHERE room=?)", (room,)
        )
    s.db.execute("DELETE FROM leases WHERE room=?", (room,))
    s.db.execute(
        """WITH tasks AS (SELECT id FROM jobs WHERE room=?)
           DELETE FROM waits WHERE requester IN tasks OR holder IN tasks""",
        (room,),
    )
    s.db.execute("INSERT INTO discarded_objects SELECT id FROM uploads WHERE room=?", (room,))
    s.db.execute("DELETE FROM uploads WHERE room=?", (room,))
    return {"room": room, "deleted": s.now, "expires": expires}


def _account_space(db, now):
    # Member IDs anchor passwords, Google logins and other projects. Keep
    # their FK target separate from real workspaces, including the old ID.
    space = new_id()
    db.execute("INSERT INTO rooms(id,name,created) VALUES(?,'Account',?)", (space, now))
    db.execute("INSERT INTO account_spaces(room) VALUES(?)", (space,))
    return space


def detach_guest(s: Session, member: str):
    """Keep an author's history and login, without restoring their room access."""
    db = s.db
    db.execute("DELETE FROM prompt_settings WHERE member=?", (member,))
    if db.execute(
        """SELECT 1 FROM project_links WHERE member=?
           AND member NOT IN (SELECT account FROM project_links)
           AND member NOT IN (SELECT member FROM accounts)
           AND member NOT IN (SELECT member FROM google_identities)""",
        (member,),
    ).fetchone():
        db.execute("UPDATE members SET revoked=? WHERE id=?", (s.now, member))
    else:
        db.execute("UPDATE members SET room=? WHERE id=?", (_account_space(db, s.now), member))


def _purge(db, room, now):
    # Never unlink an object while its version can still be recovered. The
    # cleanup queue commits with the FK changes and survives process crashes.
    db.execute("INSERT INTO discarded_objects SELECT id FROM files WHERE room=?", (room,))
    for table in ("sources", "flow_events", "messages", "exchanges", "jobs", "files"):
        db.execute(f"DELETE FROM {table} WHERE room=?", (room,))
    db.execute("DELETE FROM workspace_trash WHERE room=?", (room,))
    db.execute(
        "DELETE FROM prompt_settings WHERE member IN (SELECT id FROM members WHERE room=?)",
        (room,),
    )
    db.execute("DELETE FROM project_roots WHERE room=?", (room,))
    # Remove derived memberships. A direct sign-in (including a self-host
    # owner key) or the parent of other projects must outlive this workspace.
    removed = db.execute(
        """DELETE FROM project_links WHERE member IN (
             SELECT id FROM members WHERE room=? AND id NOT IN (SELECT account FROM project_links)
             AND id NOT IN (SELECT member FROM accounts)
             AND id NOT IN (SELECT member FROM google_identities)
           ) RETURNING member""",
        (room,),
    ).fetchall()
    db.executemany("DELETE FROM members WHERE id=?", removed)
    # Remove only memberships without an account or projects of their own.
    db.execute(
        "DELETE FROM members WHERE room=? AND revoked IS NOT NULL AND id NOT IN "
        "(SELECT account FROM project_links) AND id NOT IN (SELECT member FROM project_links)",
        (room,),
    )
    if db.execute(
        "SELECT 1 FROM members WHERE room=? UNION ALL SELECT 1 FROM project_roots WHERE root=?",
        (room, room),
    ).fetchone():
        space = _account_space(db, now)
        db.execute("UPDATE members SET room=? WHERE room=?", (space, room))
        db.execute("UPDATE project_roots SET root=? WHERE root=?", (space, room))
    db.execute("DELETE FROM rooms WHERE id=?", (room,))


def sweep(store: Store):
    """Drop expired workspaces with independent transactions, then retry unlinks."""
    with store.db() as db:
        due = db.execute(
            "SELECT room FROM workspace_trash WHERE expires<=?", (store.clock(),)
        ).fetchall()
    for (room,) in due:
        try:
            with store.db(write=True) as db:
                now = store.clock()
                if db.execute(
                    "SELECT 1 FROM workspace_trash WHERE room=? AND expires<=?", (room, now)
                ).fetchone():
                    _purge(db, room, now)
        except sqlite3.Error:
            log.exception("Workspace cleanup failed. Will retry.")
    with store.db() as db:
        pending = db.execute("SELECT id FROM discarded_objects").fetchall()
    cleared = []
    for (uid,) in pending:
        if not re.fullmatch(r"[a-f0-9]{24}", uid):
            log.error("Rejected an invalid storage object ID")
            continue
        try:
            (store.objects / uid).unlink(missing_ok=True)
            cleared.append((uid,))
        except OSError:
            log.warning("Could not unlink a discarded object. Will retry.")
    if cleared:
        with store.db(write=True) as db:
            db.executemany("DELETE FROM discarded_objects WHERE id=?", cleared)


@asynccontextmanager
async def lifespan(app):
    stop = asyncio.Event()

    async def cleanup():
        try:
            await asyncio.to_thread(sweep, app.state.store)
        except (sqlite3.Error, OSError):
            log.exception("Workspace trash sweep failed. Will retry.")

    async def repeat():
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=SWEEP_SECONDS)
            except TimeoutError:
                await cleanup()

    await cleanup()
    task = asyncio.create_task(repeat())
    try:
        yield
    finally:
        stop.set()
        await task
