"""Server-produced artifacts use the same versions, locks and quota as an upload."""

import hashlib
import os
from contextlib import contextmanager, suppress
from threading import BoundedSemaphore
from typing import Annotated

from fastapi import HTTPException
from pydantic import Field

from .files import check_base, published
from .flow import record
from .paths import key, portable
from .store import Auth, Session, new_id

ID = Annotated[str, Field(pattern=r"^[0-9a-f]{24}$")]
BASE = Annotated[int, Field(ge=0, le=2**31 - 1)]
_WORKERS = BoundedSemaphore(2)


@contextmanager
def worker():
    if not _WORKERS.acquire(blocking=False):
        raise HTTPException(429, "The host is busy. Try again in a moment.")
    try:
        yield
    finally:
        _WORKERS.release()


@contextmanager
def computing(
    access: Auth,
    kind: str,
    label: str,
    *,
    job: str | None = None,
    file_id: str | None = None,
    owner_only=False,
):
    """Show real work, including failures, without holding SQLite open during computation."""
    with worker():
        with access.session(write=True) as s:
            if owner_only:
                s.owner_only()
            if job:
                s.job(job)
            if file_id and not published(s, file_id):
                raise HTTPException(404, "Shared version not found")
            event = record(
                s, kind, label, status="running", job=job, file_id=file_id, origin="compute"
            )
        success = False
        try:
            yield event
            success = True
        finally:
            with access.store.db(write=True) as db:
                db.execute(
                    "UPDATE flow_events SET status=?,progress=? WHERE id=? AND origin='compute'",
                    ("done" if success else "failed", 100 if success else None, event),
                )


def current(s: Session, name: str):
    return s.db.execute(
        """SELECT id,path,sha256,size,version,revision FROM active_files WHERE room=? AND path_key=?
        ORDER BY version DESC LIMIT 1""",
        (s.room, key(name)),
    ).fetchone()


def read_version(s: Session, file_id: str, limit: int):
    row = published(s, file_id)
    if not row:
        raise HTTPException(404, "Shared version not found")
    if row["size"] > limit:
        raise HTTPException(413, "This version is too large for this operation.")
    try:
        with (s.store.objects / row["id"]).open("rb") as stream:
            data = stream.read(limit + 1)
    except OSError as exc:
        raise HTTPException(503, "Version is not available on disk.") from exc
    if len(data) != row["size"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise HTTPException(503, "The stored version failed its integrity check.")
    return row, data


@contextmanager
def new_version(
    access: Auth,
    name: str,
    base: int,
    data: bytes,
    *,
    job: str | None = None,
    revision: str | None = None,
    kind="file",
    label="Saved on host",
):
    """Yield within one transaction so callers can verify a pinned source or attach provenance.

    Only a new opaque object can be removed on rollback. User paths are database keys.
    """
    name = portable(name)
    path_key = key(name)
    object_path = None
    try:
        with access.session(write=True) as s:
            if job:
                s.job(job)
            check_base(s, path_key, base)
            s.store.check_quota(s.db, s.room, len(data), s.now)
            version = new_id()
            obj = s.store.objects / version
            try:
                with obj.open("xb") as stream:
                    object_path = obj
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError as exc:
                raise HTTPException(507, "Host could not save this version.") from exc
            s.db.execute(
                """INSERT INTO files(id,room,member,path,path_key,size,sha256,version,revision,created)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    version,
                    s.room,
                    s.member,
                    name,
                    path_key,
                    len(data),
                    hashlib.sha256(data).hexdigest(),
                    base + 1,
                    revision,
                    s.now,
                ),
            )
            s.db.execute(
                """UPDATE flow_events SET job=?,kind=?,label=?,origin='host' WHERE file_id=? AND room=?""",
                (job, kind, label, version, s.room),
            )
            yield s, dict(published(s, version))
        object_path = None
    finally:
        if object_path is not None:
            with suppress(OSError):
                object_path.unlink()
