"""A bounded draft upload is invisible until its complete manifest is verified."""

import json

from fastapi import APIRouter, Body, HTTPException, Request, Response

from . import draft_store as ds
from .devices import Hash, Id, approved
from .draft_rules import Checkpoint, Issue, Report, StartBatch, as_source, checksum
from .flow import record
from .store import Auth, new_id

router = APIRouter(prefix="/v1/jobs/{job_id}/drafts", tags=["Draft transfer"])


def payload(s, uid, sha):
    data = s.db.execute(
        """SELECT data FROM draft_refs JOIN draft_blobs USING(room,sha)
        WHERE room=? AND draft=? AND sha=?""",
        (s.room, uid, sha),
    ).fetchone()
    if not data or data[0] is None or checksum(data[0]) != sha:
        raise HTTPException(409, "Draft has not finished syncing or failed verification")
    return data[0]


@router.get("")
def state(job_id: Id, access: Auth, compare: Id | None = None):
    with access.session() as s:
        s.job(job_id)
        device = approved(s, job_id)
        if compare is not None:
            earlier = ds.task(s, compare)
            if (
                not earlier["batch"]
                or earlier["state"] == "discarded"
                or not ds.previous_editor(s, earlier)
            ):
                raise HTTPException(403, "Choose an earlier verified draft from this workspace")
            paths = json.loads(earlier["paths"])
            ds.verify_paths(s, job_id, paths)
            # Keep the exact digest list available to the previous writer after
            # submission. This does not grant a new lease or return file contents.
            return {
                "room": s.room,
                "device": device["id"],
                "folders": json.loads(device["folders"]),
                "comparison": {
                    "id": earlier["id"],
                    "batch": earlier["batch"],
                    "git": earlier["git"],
                    "paths": list(paths),
                    "files": json.loads(earlier["files"]),
                },
            }
        row = s.db.execute(
            "SELECT * FROM workspace_drafts WHERE room=? AND holder=? AND state='editing'",
            (s.room, job_id),
        ).fetchone()
        offer = ds.offered(s, job_id)
        return {
            "room": s.room,
            "device": device["id"],
            "folders": json.loads(device["folders"]),
            "current": ds.describe(s, row) if row else None,
            "leases": [
                v["id"]
                for v in ds.locks(s).values()
                if row and v["job"] == job_id and v["path"] in json.loads(row["paths"])
            ],
            "offer": ds.describe(s, offer) if offer else None,
        }


@router.post("/{uid}/batch")
def start(job_id: Id, uid: Id, body: StartBatch, access: Auth):
    with access.session(write=True) as s:
        row = ds.writer(s, uid, job_id, body.revision)
        entries = sorted([f.model_dump() for f in body.files], key=lambda f: f["path"])
        if [f["path"] for f in entries] != sorted(json.loads(row["paths"])):
            raise HTTPException(403, "Send exactly the selected file set")
        if row["batch"] and row["git"] != body.git:
            raise HTTPException(409, "Git base changed. Review your work before syncing again.")
        manifest = json.dumps(entries)
        if row["files"] == manifest and not row["pending_id"]:
            return {"batch": row["batch"], "missing": [], "complete": True}
        if row["pending_files"] == manifest and row["pending_git"] == body.git:
            batch = row["pending_id"]
        else:
            batch = new_id()
            ds.prune(s, uid, json.loads(row["files"] or "[]") + entries)
            for entry in entries:
                size = entry["size"]
                existing = s.db.execute(
                    "SELECT size FROM draft_blobs WHERE room=? AND sha=?", (s.room, entry["sha256"])
                ).fetchone()
                if existing:
                    if existing[0] != size:
                        raise HTTPException(409, "Draft size mismatch")
                else:
                    s.store.check_quota(s.db, s.room, size, s.now)
                    s.db.execute(
                        "INSERT INTO draft_blobs(room,sha,size) VALUES(?,?,?)",
                        (s.room, entry["sha256"], size),
                    )
                s.db.execute(
                    "INSERT OR IGNORE INTO draft_refs(room,draft,sha) VALUES(?,?,?)",
                    (s.room, uid, entry["sha256"]),
                )
            s.db.execute(
                """UPDATE workspace_drafts SET pending_id=?,pending_files=?,pending_git=?,
                            updated=?,warning=NULL WHERE id=?""",
                (batch, manifest, body.git, s.now, uid),
            )
            previous = json.loads(row["files"] or "[]")
            changed = [item["path"] for item in entries if item not in previous]
            record(
                s,
                "file",
                "Syncing draft",
                job=job_id,
                status="running",
                detail="\n".join(changed)[:4000],
                ref="draft-" + batch,
            )
        missing = [
            v[0]
            for v in s.db.execute(
                """SELECT sha FROM draft_refs JOIN draft_blobs USING(room,sha)
                WHERE draft=? AND data IS NULL""",
                (uid,),
            )
        ]
        return {"batch": batch, "missing": missing, "complete": False}


@router.patch("/{uid}/batch/{batch}/{sha}")
def upload(
    job_id: Id,
    uid: Id,
    batch: Id,
    sha: Hash,
    request: Request,
    access: Auth,
    data: bytes = Body(default=b"", media_type="application/octet-stream"),
):
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Send bytes only")
    if checksum(data) != sha:
        raise HTTPException(422, "Checksum mismatch")
    try:
        as_source(data)
    except ValueError as e:
        raise HTTPException(422, "File is not permitted in an automatic draft") from e
    with access.session(write=True) as s:
        row = ds.task(s, uid)
        ds.writer(s, uid, job_id, row["revision"])
        if row["pending_id"] != batch:
            raise HTTPException(409, "Draft upload was superseded")
        cur = s.db.execute(
            """UPDATE draft_blobs SET data=? WHERE room=? AND sha=? AND size=? AND
            EXISTS(SELECT 1 FROM draft_refs r WHERE r.room=draft_blobs.room AND
                   r.sha=draft_blobs.sha AND r.draft=?)""",
            (data, s.room, sha, len(data), uid),
        )
        if not cur.rowcount:
            raise HTTPException(422, "File does not match the approved batch")
        return {"stored": len(data)}


@router.post("/{uid}/complete")
def complete(job_id: Id, uid: Id, body: Checkpoint, access: Auth):
    with access.session(write=True) as s:
        row = ds.task(s, uid)
        if row["holder"] == job_id and row["batch"] == body.batch:
            s.job(job_id)
            return ds.describe(s, row)
        row = ds.writer(s, uid, job_id, body.revision)
        if row["pending_id"] != body.batch:
            raise HTTPException(409, "Draft upload was superseded")
        entries = json.loads(row["pending_files"])
        for item in entries:
            payload(s, uid, item["sha256"])
        ds.prune(s, uid, entries)
        s.db.execute(
            """UPDATE workspace_drafts SET batch=pending_id,files=pending_files,
           git=pending_git,pending_id=NULL,pending_files=NULL,pending_git=NULL,
           warning=NULL,updated=?,saved=?,revision=revision+1,outcome='unknown',note='',
           test_batch=NULL,reported_by=NULL,reported_at=NULL WHERE id=?""",
            (s.now, s.now, uid),
        )
        s.db.execute(
            """UPDATE flow_events SET status='done',progress=100,label='Draft saved'
            WHERE job=? AND ref=?""",
            (job_id, "draft-" + body.batch),
        )
        return ds.describe(s, ds.task(s, uid))


@router.get("/{uid}/blob/{batch}/{sha}")
def download(job_id: Id, uid: Id, batch: Id, sha: Hash, access: Auth):
    with access.session() as s:
        s.job(job_id)
        row = ds.offered(s, job_id)
        if not row or row["id"] != uid or row["batch"] != batch:
            raise HTTPException(403, "Select the draft in the workspace first")
        ds.check_assignment(s, row)
        ds.verify_paths(s, job_id, json.loads(row["paths"]))
        if sha not in {v["sha256"] for v in json.loads(row["files"])}:
            raise HTTPException(404, "This file is not in the reviewed draft")
        return Response(payload(s, uid, sha), media_type="application/octet-stream")


@router.post("/{uid}/warning")
def warning(job_id: Id, uid: Id, body: Issue, access: Auth):
    with access.session(write=True) as s:
        s.job(job_id)
        row = ds.task(s, uid)
        ds.check_revision(row, body.revision)
        offer = ds.offered(s, job_id)
        if row["holder"] != job_id and not (offer and offer["id"] == uid):
            raise HTTPException(403, "Select this draft first")
        value = body.code if body.code != "ready" else None
        if offer and offer["id"] == uid:
            # The receiving device's local conflict cannot block a different editor.
            s.db.execute(
                "UPDATE draft_takes SET warning=? WHERE job=? AND draft=?", (value, job_id, uid)
            )
            return {"warning": value}
        if row["warning"] != value:
            s.db.execute("UPDATE workspace_drafts SET warning=? WHERE id=?", (value, uid))
            record(
                s,
                "file",
                "Draft sync " + body.code,
                job=job_id,
                status="waiting" if value else "done",
            )
        return {"warning": value}


@router.post("/{uid}/note")
def note(job_id: Id, uid: Id, body: Report, access: Auth):
    with access.session(write=True) as s:
        row = ds.writer(s, uid, job_id, body.revision)
        if row["batch"] != body.batch or row["pending_id"]:
            raise HTTPException(409, "Review the latest checkpoint")
        s.db.execute(
            """UPDATE workspace_drafts SET note=?,outcome=?,updated=?,test_batch=batch,
               reported_by=?,reported_at=? WHERE id=?""",
            (
                body.note,
                body.outcome,
                s.now,
                "agent" if s.role == "agent" else "member",
                s.now,
                uid,
            ),
        )
        record(
            s,
            "test",
            "Draft check · " + body.outcome,
            job=job_id,
            detail=body.note,
            origin="reported",
        )
        return {"batch": body.batch, "outcome": body.outcome}
