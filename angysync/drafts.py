"""Member-reviewed handoff and atomic publication to Studio."""

import difflib
import json
import os
from contextlib import ExitStack, contextmanager, suppress
from typing import Literal

from fastapi import APIRouter, HTTPException

from . import draft_store as ds
from . import file_requests, goals
from .devices import Id
from .draft_batch import payload
from .draft_rules import MAX_BYTES, Action, Checkpoint, DraftStart
from .files import check_base
from .flow import record
from .store import Auth, new_id
from .versions import current, read_version

router = APIRouter(prefix="/v1", tags=["Workspace drafts"])


def free_job(s, job, uid=""):
    if s.db.execute(
        "SELECT 1 FROM workspace_drafts WHERE holder=? AND state='editing' AND id<>?", (job, uid)
    ).fetchone():
        raise HTTPException(409, "Pause or publish the current draft before choosing another")


def verify_assignment(s, body):
    if not body.assignment:
        return
    if not ds.assignment_matches(s, body.assignment, body.assignment_revision, body.job):
        raise HTTPException(409, "Review the current assignment before linking it")
    if s.db.execute(
        "SELECT 1 FROM workspace_drafts WHERE room=? AND assignment=? AND state IN ('editing','paused')",
        (s.room, body.assignment),
    ).fetchone():
        raise HTTPException(409, "An active draft already exists for this assignment")


@router.post("/drafts", status_code=201)
def create(body: DraftStart, access: Auth):
    with access.session(write=True) as s:
        ds.verify_paths(s, body.job, body.paths)
        free_job(s, body.job)
        verify_assignment(s, body)
        file_requests.check_draft(s, body.file_request, body.job, body.paths)
        bases = {}
        for path in body.paths:
            base = current(s, path)
            if base and base["size"] > MAX_BYTES:
                raise HTTPException(422, "Use Shared files for large assets")
            bases[path] = (
                {"version": base["version"], "sha256": base["sha256"], "id": base["id"]}
                if base
                else {"version": 0, "sha256": None, "id": None}
            )
        uid = new_id()
        s.db.execute(
            """INSERT INTO workspace_drafts
          (id,room,holder,title,goal,state,paths,assignment,assignment_revision,updated)
          VALUES(?,?,?,?,?,'editing',?,?,?,?)""",
            (
                uid,
                s.room,
                body.job,
                body.title,
                goals.version(s),
                json.dumps(bases),
                body.assignment,
                body.assignment_revision,
                s.now,
            ),
        )
        ds.acquire(s, uid, body.job, body.paths)
        record(s, "file", "Draft selected", detail="\n".join(body.paths)[:4000], job=body.job)
        return ds.describe(s, ds.task(s, uid))


def check_bases(s, paths):
    """Verify both version and object identity inside the handoff or publish transaction."""
    for name, base in paths.items():
        check_base(s, ds.key(name), base["version"])
        head = current(s, name)
        if (head and head["id"] != base["id"]) or (
            not head
            and (
                base["id"]
                or s.db.execute(
                    "SELECT 1 FROM files WHERE room=? AND path_key=?", (s.room, ds.key(name))
                ).fetchone()
            )
        ):
            raise HTTPException(409, "The base file changed or is in Trash. Review both versions.")


def check_take(s, row, job):
    ds.check_assignment(s, row)
    if not row["batch"]:
        raise HTTPException(409, "No complete checkpoint yet")
    free_job(s, job, row["id"])
    paths = json.loads(row["paths"])
    ds.verify_paths(s, job, paths)
    check_bases(s, paths)
    if ds.held_elsewhere(s, job, paths):
        raise HTTPException(409, "Ask the current worker to pause or wait until the lease expires")
    if row["state"] == "editing" and job == row["holder"]:
        raise HTTPException(409, "Use resume to reclaim your current reservations")


@router.post("/drafts/{uid}/take")
def take(uid: Id, body: Action, access: Auth):
    """Only a person can authorize a particular receiving device and checkpoint."""
    with access.session(write=True) as s:
        row = ds.task(s, uid)
        ds.check_revision(row, body.revision)
        check_take(s, row, body.job)
        s.db.execute(
            """INSERT INTO draft_takes(job,draft,revision,expires) VALUES(?,?,?,?) ON CONFLICT(job)
               DO UPDATE SET draft=excluded.draft,revision=excluded.revision,expires=excluded.expires,warning=NULL""",
            (body.job, uid, body.revision, s.now + 600),
        )
        return {"status": "awaiting_device", "batch": row["batch"], "expires": s.now + 600}


@router.post("/drafts/{uid}/cancel")
def cancel(uid: Id, body: Action, access: Auth):
    with access.session(write=True) as s:
        s.job(body.job)
        row = ds.task(s, uid)
        ds.check_revision(row, body.revision)
        s.db.execute(
            "DELETE FROM draft_takes WHERE job=? AND draft=? AND revision=?",
            (body.job, uid, body.revision),
        )
        return {"ok": True}


@router.post("/jobs/{job_id}/drafts/{uid}/accept")
def accept(job_id: Id, uid: Id, body: Checkpoint, access: Auth):
    with access.session(write=True) as s:
        s.job(job_id)
        row = ds.task(s, uid)
        ds.check_revision(row, body.revision)
        offer = ds.offered(s, job_id)
        if not offer or offer["id"] != uid or row["batch"] != body.batch:
            raise HTTPException(403, "Ask a member to select this handoff")
        check_take(s, row, job_id)
        ds.acquire(s, uid, job_id, json.loads(row["paths"]))
        ds.prune(s, uid, json.loads(row["files"]))
        s.db.execute(
            """UPDATE workspace_drafts SET state='editing',holder=?,revision=revision+1,
                   pending_id=NULL,pending_files=NULL,pending_git=NULL,
                   warning='installing',updated=? WHERE id=?""",
            (job_id, s.now, uid),
        )
        s.db.execute("DELETE FROM draft_takes WHERE draft=?", (uid,))
        record(s, "file", "Draft reserved for installation", detail=row["title"], job=job_id)
        return ds.describe(s, ds.task(s, uid))


def check_ready(row):
    if not row["batch"] or row["pending_id"] or row["warning"]:
        raise HTTPException(409, "Wait until all draft files are verified")


@contextmanager
def publication(access):
    """Roll back every new object, including a failed SQLite commit."""

    def remove(path):
        with suppress(OSError):
            path.unlink()

    with ExitStack() as rollback:
        with access.session(write=True) as s:

            def store_file(data):
                uid = new_id()
                target = s.store.objects / uid
                try:
                    with target.open("xb") as out:
                        rollback.callback(remove, target)
                        out.write(data)
                        out.flush()
                        os.fsync(out.fileno())
                except OSError as exc:
                    raise HTTPException(507, "Host could not save this draft.") from exc
                return uid

            yield s, store_file
        rollback.pop_all()


def publish(s, row, body, stage):
    check_ready(row)
    ds.require_locks(s, row)
    goals.settle(s)
    if body.goal != goals.version(s) or (body.goal != row["goal"] and not body.reviewed):
        raise HTTPException(409, "Review the new Master Goal before submitting")
    if "failed" in (body.outcome, row["outcome"]) and not body.confirm_failed:
        raise HTTPException(409, "Acknowledge the failed test first")
    entries = json.loads(row["files"])
    bases = json.loads(row["paths"])
    check_bases(s, bases)
    staged = []
    for item in entries:
        name = item["path"]
        base = bases[name]
        if item["sha256"] == base["sha256"]:
            continue
        data = payload(s, row["id"], item["sha256"])
        uid = stage(data)
        staged.append(
            (
                uid,
                s.room,
                s.member,
                name,
                ds.key(name),
                len(data),
                item["sha256"],
                base["version"] + 1,
                row["git"],
                s.now,
            )
        )
    ds.prune(s, row["id"], [])
    if staged:
        s.store.check_quota(s.db, s.room, sum(v[5] for v in staged), s.now)
        s.db.executemany(
            """INSERT INTO files(id,room,member,path,path_key,size,sha256,version,revision,created)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            staged,
        )
        s.db.executemany(
            """UPDATE flow_events SET job=?,kind='file',label='Published reviewed draft',origin='host'
            WHERE file_id=? AND room=?""",
            [(row["holder"], v[0], s.room) for v in staged],
        )
    return [v[0] for v in staged]


@router.post("/drafts/{uid}/{action}")
def manage(
    uid: Id,
    action: Literal["pause", "resume", "publish", "discard", "unlink"],
    body: Action,
    access: Auth,
):
    with publication(access) as (s, stage):
        row = ds.task(s, uid)
        ds.check_revision(row, body.revision)
        if row["holder"] != body.job:
            raise HTTPException(403, "Only the current holder may update this draft")
        member = s.db.execute("SELECT member FROM jobs WHERE id=?", (body.job,)).fetchone()[0]
        if s.member != member and not (
            action in ("discard", "unlink") and s.role == "owner" and row["state"] == "paused"
        ):
            raise HTTPException(403, "Only the current holder may update this draft")
        paths = json.loads(row["paths"])
        if action == "unlink":
            if ds.assignment_matches(s, row["assignment"], row["assignment_revision"]):
                raise HTTPException(409, "This draft has no changed assignment.")
            s.db.execute(
                """UPDATE workspace_drafts SET assignment=NULL,assignment_revision=NULL,
                       revision=revision+1,updated=? WHERE id=?""",
                (s.now, uid),
            )
            s.db.execute("DELETE FROM draft_takes WHERE draft=?", (uid,))
            record(s, "review", "Changed assignment unlinked from draft", job=body.job)
            return ds.describe(s, ds.task(s, uid))
        if action in ("publish", "resume"):
            ds.check_assignment(s, row)
        published = []
        if action == "resume":
            ds.verify_paths(s, body.job, paths)
            check_bases(s, paths)
            free_job(s, body.job, uid)
            ds.acquire(s, uid, body.job, paths)
            state = "editing"
        else:
            if action == "discard":
                ds.prune(s, uid, [])
                state = "discarded"
            else:
                if row["state"] != "editing":
                    raise HTTPException(409, "Resume the draft before sending it")
                ds.verify_paths(s, body.job, paths)
                if action == "publish":
                    published = publish(s, row, body, stage)
                    state = "published"
                else:
                    check_ready(row)
                    if body.file_request:
                        file_requests.check_draft(s, body.file_request, body.job, paths)
                        ds.require_locks(s, row)
                        # This member explicitly reviewed the waiting job and this
                        # exact lease. Ordinary pauses keep all independent claims.
                        s.db.execute(
                            "DELETE FROM leases WHERE room=? AND job=? AND id=?",
                            (s.room, body.job, body.file_request.lease),
                        )
                    state = "paused"
            ds.release(s, row)
        s.db.execute(
            """UPDATE workspace_drafts SET state=?,revision=revision+1,updated=?,
              note=coalesce(?,note),outcome=coalesce(?,outcome),warning=? WHERE id=?""",
            (
                state,
                s.now,
                body.note,
                body.outcome,
                row["warning"] if action == "resume" else None,
                uid,
            ),
        )
        if body.outcome and action in ("pause", "publish"):
            s.db.execute(
                """UPDATE workspace_drafts SET reported_by='member',reported_at=?,
                test_batch=batch WHERE id=?""",
                (s.now, uid),
            )
        s.db.execute("DELETE FROM draft_takes WHERE draft=?", (uid,))
        record(
            s,
            "file",
            "Draft " + state,
            detail=body.note or row["note"] or row["title"],
            job=body.job,
        )
        if state == "published":
            s.db.execute("UPDATE jobs SET ended=? WHERE id=? AND ended IS NULL", (s.now, body.job))
            s.db.execute("DELETE FROM leases WHERE job=?", (body.job,))
            s.db.execute("DELETE FROM waits WHERE requester=?", (body.job,))
        return {**ds.describe(s, ds.task(s, uid)), "published": published}


@router.get("/drafts/{uid}/diff")
def diff(uid: Id, access: Auth):
    with access.session() as s:
        row = ds.task(s, uid)
        if not row["batch"] or row["state"] not in ("editing", "paused"):
            raise HTTPException(409, "No complete checkpoint to review")
        changes = []
        bases = json.loads(row["paths"])
        for item in json.loads(row["files"]):
            name = item["path"]
            base = bases[name]
            raw = payload(s, uid, item["sha256"])
            original = b""
            if base["id"]:
                _, original = read_version(s, base["id"], MAX_BYTES)
            limit = 24000
            before = original[:limit].decode("utf8", "replace").splitlines()
            after = raw[:limit].decode("utf8", "replace").splitlines()
            preview = "\n".join(difflib.unified_diff(before, after, name, name, lineterm=""))
            changes.append(
                {
                    "path": name,
                    "diff": preview[:limit],
                    "truncated": max(len(original), len(raw), len(preview)) > limit,
                }
            )
        return {"batch": row["batch"], "revision": row["revision"], "changes": changes}
