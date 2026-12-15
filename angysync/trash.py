"""Recoverable shared histories. Only a trash batch ID can authorize a permanent purge."""

from fastapi import APIRouter, HTTPException, Query

from .files import check_base
from .flow import record
from .store import Auth, Session, new_id

router = APIRouter(prefix="/v1", tags=["Shared files"])


def check_path(s: Session, path_key: str, version: int):
    check_base(s, path_key, version)
    if s.db.execute(
        "SELECT 1 FROM uploads WHERE room=? AND path_key=? AND expires>?",
        (s.room, path_key, s.now),
    ).fetchone():
        raise HTTPException(409, "An upload is pending for this path. Finish or discard it first.")


def check_authors(s: Session, versions):
    if s.role != "owner" and any(v["member"] != s.member for v in versions):
        raise HTTPException(403, "Only the project owner or the author of all versions can do that")


@router.post("/files/{file_id}/trash")
def move_to_trash(file_id: str, access: Auth):
    """Move all versions together, provided the caller reviewed the current head."""
    with access.session(write=True) as s:
        head = s.db.execute(
            "SELECT path_key,version FROM active_files WHERE room=? AND id=?",
            (s.room, file_id),
        ).fetchone()
        if not head:
            raise HTTPException(404, "File not found")
        params = (s.room, head["path_key"])
        check_authors(
            s, s.db.execute("SELECT member FROM files WHERE room=? AND path_key=?", params)
        )
        check_path(s, head["path_key"], head["version"])
        # A fresh ID prevents stale delete dialogs from purging a later trip to the trash.
        batch = new_id()
        s.db.execute(
            """INSERT INTO trashed_files(file_id,room,path_key,trash,deleted_by,deleted)
               SELECT id,room,path_key,?,?,? FROM files WHERE room=? AND path_key=?""",
            (batch, s.member, s.now, *params),
        )
        # A colon is never legal in a portable path. Free the original name without
        # breaking event references, charging twice or republishing on restore.
        s.db.execute(
            "UPDATE files SET path_key=? WHERE room=? AND path_key=?", (":" + batch, *params)
        )
        record(s, "storage", "Moved to Trash", file_id=file_id)
        return {"id": batch, "versions": head["version"]}


@router.get("/trash")
def trash(access: Auth, limit: int = Query(100, ge=1, le=500), skip: int = Query(0, ge=0)):
    """One entry per deletion, even when another file has since used the same path."""
    with access.session() as s:
        rows = s.db.execute(
            """WITH batches AS (
                   SELECT t.trash, count(*) AS versions, max(f.version) AS latest, sum(f.size) AS size,
                          min(f.member=?) AS own FROM trashed_files t JOIN files f ON f.id=t.file_id
                   WHERE t.room=? GROUP BY t.trash
               )
               SELECT t.trash AS id,f.path,b.versions,b.size,t.deleted,m.display AS deleted_by,
                      t.purging,(? OR b.own) AS can_manage
               FROM batches b JOIN trashed_files t ON t.room=? AND t.trash=b.trash
               JOIN files f ON f.id=t.file_id AND f.version=b.latest
               JOIN members m ON m.id=t.deleted_by
               ORDER BY t.deleted DESC,t.trash LIMIT ? OFFSET ?""",
            (s.member, s.room, s.role == "owner", s.room, limit + 1, skip),
        ).fetchall()
        return {"files": list(map(dict, rows[:limit])), "more": len(rows) > limit}


def batch_versions(s: Session, batch: str):
    versions = s.db.execute(
        """SELECT f.id,f.member,f.version,t.path_key,t.purging FROM trashed_files t JOIN files f
           ON f.id=t.file_id AND f.room=t.room WHERE t.room=? AND t.trash=?""",
        (s.room, batch),
    ).fetchall()
    if not versions:
        raise HTTPException(404, "Trash item not found")
    check_authors(s, versions)
    return versions


@router.post("/trash/{batch}/restore")
def restore(batch: str, access: Auth):
    """Restore the original IDs, versions and authors without replacing another file."""
    with access.session(write=True) as s:
        versions = batch_versions(s, batch)
        first = max(versions, key=lambda entry: entry["version"])
        if first["purging"]:
            raise HTTPException(409, "Permanent deletion has already started")
        if s.db.execute(
            "SELECT 1 FROM files WHERE room=? AND path_key=?", (s.room, first["path_key"])
        ).fetchone():
            raise HTTPException(409, "A file already exists at this path. Move it to Trash first.")
        check_path(s, first["path_key"], 0)
        params = (s.room, batch)
        s.db.execute(
            """UPDATE files SET path_key=? WHERE id IN
               (SELECT file_id FROM trashed_files WHERE room=? AND trash=?)""",
            (first["path_key"], *params),
        )
        s.db.execute("DELETE FROM trashed_files WHERE room=? AND trash=?", params)
        record(s, "storage", "Restored versions", file_id=first["id"])
        return {"restored": batch}


@router.delete("/trash/{batch}")
def purge(batch: str, access: Auth):
    """Commit the irreversible transition before unlinking, so a partial purge is retryable."""
    with access.session(write=True) as s:
        versions = batch_versions(s, batch)
        params = (s.room, batch)
        s.db.execute("UPDATE trashed_files SET purging=1 WHERE room=? AND trash=?", params)
    try:
        for version in versions:
            (s.store.objects / version["id"]).unlink(missing_ok=True)
    except OSError as exc:
        raise HTTPException(
            409, "Permanent deletion is pending. Close open downloads and retry."
        ) from exc
    with s.store.db(write=True) as db:
        deleted = db.execute(
            """DELETE FROM files WHERE id IN (SELECT file_id FROM trashed_files
               WHERE room=? AND trash=? AND purging=1)""",
            params,
        )
        if deleted.rowcount:
            db.execute(
                """INSERT INTO flow_events(room,member,kind,status,label,detail,created)
                   VALUES(?,?,'storage','done','Permanently deleted versions',?,?)""",
                (s.room, s.member, str(deleted.rowcount), s.store.clock()),
            )
    return {"deleted": batch, "versions": len(versions)}
