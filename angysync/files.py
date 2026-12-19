"""Explicit versioned artifacts. No user path is ever joined to the storage root."""

import hashlib
import os
from pathlib import Path
from sqlite3 import Row

from fastapi import APIRouter, Body, Header, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import Field

from .coordination import Relative, overlapping
from .paths import key, portable
from .room import Body as Model
from .store import CHUNK_BYTES, UPLOAD_SECONDS, Auth, Session, new_id

router = APIRouter(prefix="/v1", tags=["Shared files"])
_COLUMNS = """f.id,f.path,f.version,f.size,f.sha256,f.created,f.revision,
              f.member,m.display AS author"""


class Upload(Model):
    path: Relative
    size: int = Field(ge=0, le=2**53 - 1)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    base: int = Field(default=0, ge=0, le=2**31 - 1)
    revision: str | None = Field(None, pattern="^[a-fA-F0-9]{7,64}$")


def owned(s: Session, uid: str) -> Row:
    row = s.db.execute(
        "SELECT * FROM uploads WHERE id=? AND member=? AND room=? AND expires>?",
        (uid, s.member, s.room, s.now),
    ).fetchone()
    if not row:
        raise HTTPException(404, "No live upload for this member")
    return row


def check_base(s: Session, path_key: str, base: int):
    latest = s.db.execute(
        "SELECT coalesce(max(version),0) FROM active_files WHERE room=? AND path_key=?",
        (s.room, path_key),
    ).fetchone()[0]
    if latest != base:
        raise HTTPException(409, f"Shared version is now {latest}. Review it before retrying.")
    if any(lease["member"] != s.member for lease in overlapping(s, path_key)):
        raise HTTPException(409, "Another member has reserved this file")


def summary(row: Row) -> dict:
    return {k: row[k] for k in ("id", "path", "base", "size", "offset", "expires")} | {
        "chunk_bytes": CHUNK_BYTES
    }


def discard(s: Session, uid: str):
    # Only IDs read back from the database are used as object names.
    try:
        (s.store.objects / uid).unlink(missing_ok=True)
    except PermissionError as exc:
        raise HTTPException(409, "File is being verified. Try again later.") from exc
    s.db.execute("DELETE FROM uploads WHERE id=?", (uid,))


@router.post("/uploads")
def initialize(body: Upload, access: Auth):
    """Start or resume a private upload. Set base to the version you reviewed (0 for new)."""
    path_key = key(body.path)
    with access.session(write=True) as s:
        root = s.store.storage_root(s.db, s.room)
        expired = s.db.execute(
            """SELECT id FROM uploads WHERE expires<=?
               AND (room=? OR room IN (SELECT room FROM project_roots WHERE root=?))""",
            (s.now, root, root),
        ).fetchall()
        for row in expired:
            discard(s, row["id"])
        check_base(s, path_key, body.base)
        row = s.db.execute(
            """SELECT * FROM uploads WHERE member=? AND path_key=? AND sha256=?
               AND size=? AND base=? AND revision IS ?""",
            (s.member, path_key, body.sha256, body.size, body.base, body.revision),
        ).fetchone()
        if row:
            return summary(row)
        s.store.check_quota(s.db, s.room, body.size, s.now)
        uid = new_id()
        s.db.execute(
            """INSERT INTO uploads(id,room,member,path,path_key,size,sha256,base,revision,expires)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                uid,
                s.room,
                s.member,
                body.path,
                path_key,
                body.size,
                body.sha256,
                body.base,
                body.revision,
                s.now + UPLOAD_SECONDS,
            ),
        )
        (s.store.objects / uid).touch(mode=0o600, exist_ok=False)
        return summary(owned(s, uid))


@router.get("/uploads")
def pending(access: Auth):
    """List the caller's unfinished uploads, including IDs needed to cancel them."""
    with access.session() as s:
        rows = s.db.execute(
            "SELECT * FROM uploads WHERE member=? AND expires>? ORDER BY expires DESC",
            (s.member, s.now),
        )
        return {"uploads": [summary(row) for row in rows]}


@router.delete("/uploads/{uid}")
def cancel(uid: str, access: Auth):
    with access.session(write=True) as s:
        discard(s, owned(s, uid)["id"])
        return {"cancelled": uid}


@router.patch("/uploads/{uid}")
def append(
    uid: str,
    access: Auth,
    upload_offset: int = Header(ge=0),
    chunk: bytes = Body(media_type="application/octet-stream"),
):
    """Append one bounded chunk at exactly the acknowledged Upload-Offset."""
    with access.session(write=True) as s:
        row = owned(s, uid)
        if upload_offset != row["offset"]:
            raise HTTPException(409, f"Offset mismatch. Resume at {row['offset']}.")
        offset = upload_offset + len(chunk)
        if len(chunk) > CHUNK_BYTES or offset > row["size"]:
            raise HTTPException(413, "Chunk exceeds declared size or chunk limit")
        try:
            with (s.store.objects / row["id"]).open("r+b") as target:
                target.seek(upload_offset)
                target.write(chunk)
                target.truncate()
                target.flush()
                os.fsync(target.fileno())
        except OSError as exc:
            raise HTTPException(507, "Provider could not persist this chunk") from exc
        s.db.execute(
            "UPDATE uploads SET offset=?,expires=? WHERE id=?",
            (offset, s.now + UPLOAD_SECONDS, uid),
        )
        return {"id": uid, "offset": offset}


def published(s: Session, uid: str) -> Row | None:
    return s.db.execute(
        f"""SELECT {_COLUMNS} FROM active_files f JOIN members m ON f.member=m.id
            WHERE f.id=? AND f.room=?""",
        (uid, s.room),
    ).fetchone()


@router.post("/uploads/{uid}/complete")
def complete(uid: str, access: Auth):
    """Verify the whole file outside the write lock, then publish with a base check."""
    with access.session() as s:
        existing = published(s, uid)
        if existing and existing["member"] == s.member:
            return dict(existing)
        row = owned(s, uid)
        if row["offset"] != row["size"]:
            raise HTTPException(409, "Upload still incomplete")
        obj = s.store.objects / row["id"]
    try:
        with obj.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
    except FileNotFoundError as exc:
        raise HTTPException(404, "Missing upload") from exc
    if sha != row["sha256"]:
        raise HTTPException(422, "SHA-256 mismatch. Cancel this upload and start again.")
    with access.session(write=True) as s:
        existing = published(s, uid)
        if existing and existing["member"] == s.member:
            return dict(existing)
        row = owned(s, uid)
        check_base(s, row["path_key"], row["base"])
        if s.store.hosted:
            # Recheck reservations made before an operator lowered the limit.
            s.store.check_quota(s.db, s.room, 0, s.now)
        s.db.execute(
            """INSERT INTO files(id,room,member,path,path_key,size,sha256,version,revision,created)
               SELECT id,room,member,path,path_key,size,sha256,base+1,revision,? FROM uploads WHERE id=?""",
            (s.now, uid),
        )
        s.db.execute("DELETE FROM uploads WHERE id=?", (uid,))
        return dict(published(s, uid))


@router.get("/files")
def listing(
    access: Auth,
    path: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    skip: int = Query(0, ge=0, le=2**63 - 1),
):
    """Latest versions, or the immutable version history for a relative path."""
    with access.session() as s:
        if path is None:
            rows = s.db.execute(
                f"""SELECT {_COLUMNS},(? OR NOT EXISTS (
                       SELECT 1 FROM files other WHERE other.room=f.room
                       AND other.path_key=f.path_key AND other.member<>?)) AS can_manage
                    FROM active_files f JOIN members m ON m.id=f.member
                    WHERE f.room=? AND NOT EXISTS (
                      SELECT 1 FROM files newer WHERE newer.room=f.room
                      AND newer.path_key=f.path_key AND newer.version>f.version)
                    ORDER BY f.created DESC,f.id LIMIT ? OFFSET ?""",
                (s.role == "owner", s.member, s.room, limit + 1, skip),
            )
        else:
            try:
                path_key = key(portable(path))
            except ValueError as exc:
                raise HTTPException(422, "Invalid workspace path") from exc
            rows = s.db.execute(
                f"""SELECT {_COLUMNS} FROM active_files f JOIN members m ON m.id=f.member
                    WHERE f.room=? AND f.path_key=? ORDER BY f.version DESC LIMIT ? OFFSET ?""",
                (s.room, path_key, limit + 1, skip),
            )
        page = rows.fetchall()
        result = {
            "files": list(map(dict, page[:limit])),
            "next_skip": skip + limit if len(page) > limit else None,
            "storage": s.store.usage(s.db, s.room),
        }
        if path is None:
            result["trash_count"] = s.db.execute(
                "SELECT count(DISTINCT trash) FROM trashed_files WHERE room=?", (s.room,)
            ).fetchone()[0]
        return result


@router.get("/files/{file_id}", response_class=FileResponse)
def download(file_id: str, access: Auth):
    """Download an exact immutable version. Supports standard HTTP Range requests."""
    with access.session() as s:
        row = published(s, file_id)
        if not row:
            raise HTTPException(404, "File not found")
        obj = s.store.objects / row["id"]
        if not obj.is_file():
            raise HTTPException(503, "Object unavailable. Contact the workspace operator.")
        return FileResponse(
            obj,
            media_type="application/octet-stream",
            filename=Path(row["path"]).name,
            headers={"X-SHA256": row["sha256"], "ETag": '"' + row["sha256"] + '"'},
        )
