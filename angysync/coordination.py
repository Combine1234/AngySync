"""Sequence prompts independently from first-writer-wins reservations."""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import AfterValidator, Field, field_validator

from . import file_requests, presence
from .flow import record
from .paths import key, portable, public_text
from .room import Body, Name, attach_subagents
from .store import LEASE_SECONDS, Auth, Session, new_id

router = APIRouter(prefix="/v1", tags=["Coordination"])
Title = Annotated[str, Field(min_length=1, max_length=240), AfterValidator(public_text)]
Relative = Annotated[str, AfterValidator(portable)]
MAX_LEASES_PER_REQUEST = 128


class Job(Body):
    title: Title
    agent: Name = "human"
    ref: str | None = Field(None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    source: Literal["web", "cli", "mcp", "codex-hook", "api"] | None = None
    device: Name | None = None
    model: Name | None = None
    mode: Name | None = None

    @field_validator("device")
    @classmethod
    def device_alias(cls, value: str | None) -> str | None:
        if value and (
            re.search(r"[/\\:@]", value) or re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}", value)
        ):
            raise ValueError("Use a public device nickname without a path or network address")
        return value


class Plan(Body):
    title: Title
    role: Name
    mode: Name | None = None
    model: Name | None = None


SubagentStatus = Literal["running", "waiting", "blocked", "completed", "failed", "stopped"]


class Subagent(Body):
    ref: Annotated[Name, Field(pattern=r"^[A-Za-z0-9._:-]+$")]
    agent: Name | None = None
    task: Title | None = None
    status: SubagentStatus = "running"
    progress: Title | None = None


class Claim(Body):
    paths: list[Relative] = Field(min_length=1, max_length=128)
    atomic: bool = True


class Leases(Body):
    leases: list[str] = Field(max_length=MAX_LEASES_PER_REQUEST)


class Offer(Body):
    to: str
    lease: str
    waiting_job: str | None = Field(None, min_length=1, max_length=64)


class Accept(Body):
    checked: Literal[True]


def _record_update(s: Session, job: str, kind: str):
    """Keep a snapshot of public labels alongside each distinct published plan."""
    s.db.execute(
        """INSERT INTO job_updates(room,job,kind,title,source,device,model,mode,created)
           SELECT j.room,j.id,?,j.title,o.source,o.device,o.model,o.mode,?
           FROM jobs j LEFT JOIN job_origins o ON o.job=j.id
           LEFT JOIN job_updates u ON u.id=(
               SELECT max(id) FROM job_updates WHERE job=j.id
           )
           WHERE j.room=? AND j.id=? AND (
               u.id IS NULL OR u.title IS NOT j.title OR u.source IS NOT o.source
               OR u.model IS NOT o.model OR u.mode IS NOT o.mode OR u.device IS NOT o.device
           )""",
        (kind, s.now, s.room, job),
    )


@router.get("/activity")
def activity(
    access: Auth,
    job: str | None = Query(None, min_length=1, max_length=64),
    view: Literal["updates", "finished", "mine"] = "updates",
    q: str = Query("", max_length=120),
    before: int | None = Query(None, gt=0, le=2**63 - 1),
    limit: int = Query(30, ge=1, le=100),
):
    """Published work history, including finished jobs. Accept a job ID or task number."""
    with access.session() as s:
        filters = ["u.room=?"]
        values = [s.room]
        if view != "updates":
            filters.append("u.id=(SELECT max(id) FROM job_updates WHERE job=j.id)")
        if view == "finished":
            filters.append("j.ended IS NOT NULL")
        if view == "mine":
            filters.append("j.member=?")
            values.append(s.member)
        if job:
            if job.isascii() and job.isdigit() and len(job) < 20:
                filters.append("j.seq=?")
            else:
                filters.append("u.job=?")
            values.append(job)
        if before is not None:
            filters.append("u.id<?")
            values.append(before)
        if re.fullmatch(r"#[0-9]{1,19}", q.strip()):
            filters.append("j.seq=?")
            values.append(q.strip()[1:])
        elif q.strip():
            filters.append(
                """instr(lower(u.title||' '||m.display||' '||j.agent||' '||coalesce(u.device,'')
                    ||' '||coalesce(u.model,'')||' '||coalesce(u.mode,'')), lower(?))>0"""
            )
            values.append(q.strip())
        rows = s.db.execute(
            """SELECT u.id,u.job,u.kind,u.created,u.title,u.source,u.device,u.model,u.mode,
                      j.seq,j.agent,j.member,j.ended,m.display
               FROM job_updates u JOIN jobs j ON j.id=u.job AND j.room=u.room
               JOIN members m ON m.id=j.member AND m.room=j.room WHERE """
            + " AND ".join(filters)
            + " ORDER BY u.id DESC LIMIT ?",
            (*values, limit + 1),
        ).fetchall()
        updates = [dict(row) for row in rows[:limit]]
        attach_subagents(s, {u["job"]: u for u in updates if u["kind"] == "finished"})
        return {
            "updates": updates,
            "before": rows[limit - 1]["id"] if len(rows) > limit else None,
        }


def begin(s: Session, body: Job) -> dict:
    if body.ref:
        row = s.db.execute(
            "SELECT id,seq,ended,agent FROM jobs WHERE member=? AND ref=?",
            (s.member, body.ref),
        ).fetchone()
        if row:
            if row["ended"] is not None or row["agent"] != body.agent:
                raise HTTPException(409, "Reference belongs to a different or completed job")
            return {"id": row["id"], "seq": row["seq"]}
    job = new_id()
    seq = s.db.execute("UPDATE rooms SET seq=seq+1 WHERE id=? RETURNING seq", (s.room,)).fetchone()[
        0
    ]
    s.db.execute(
        """INSERT INTO jobs(id,room,member,seq,title,agent,ref,created,last_seen)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (job, s.room, s.member, seq, body.title, body.agent, body.ref, s.now, s.now),
    )
    if body.source or body.device or body.model or body.mode:
        s.db.execute(
            "INSERT INTO job_origins(job,source,device,model,mode) VALUES(?,?,?,?,?)",
            (job, body.source, body.device, body.model, body.mode),
        )
    _record_update(s, job, "started")
    return {"id": job, "seq": seq}


@router.post("/jobs", status_code=201)
def start(body: Job, access: Auth):
    """Register a short, shareable plan before deciding which files to edit."""
    with access.session(write=True) as s:
        return begin(s, body)


@router.post("/jobs/{job_id}/plan")
def plan(job_id: str, body: Plan, access: Auth):
    """Describe existing work without allocating a new prompt sequence."""
    with access.session(write=True) as s:
        job = s.job(job_id)
        title = f"{body.role} · {body.title}"
        if body.mode or body.model:
            s.db.execute(
                """INSERT INTO job_origins(job,mode,model) VALUES(?,?,?)
                   ON CONFLICT(job) DO UPDATE SET mode=coalesce(excluded.mode,mode),
                   model=coalesce(excluded.model,model)""",
                (job_id, body.mode, body.model),
            )
        s.db.execute("UPDATE jobs SET title=?,last_seen=? WHERE id=?", (title, s.now, job_id))
        _record_update(s, job_id, "progress")
        if not access.browser:
            presence.activity(s, job_id, "progress")
        return {"id": job_id, "seq": job["seq"], "title": title}


@router.post("/jobs/{job_id}/subagents")
def report_subagent(job_id: str, body: Subagent, access: Auth):
    """Publish a delegation under the caller's active job without creating a new identity."""
    with access.session(write=True) as s:
        s.job(job_id)
        prior = s.db.execute(
            "SELECT * FROM job_subagents WHERE job=? AND ref=?", (job_id, body.ref)
        ).fetchone()
        if not prior:
            if not body.agent:
                raise HTTPException(422, "Supply an agent name for a new subagent")
            if (
                s.db.execute(
                    "SELECT count(*) FROM job_subagents WHERE job=?", (job_id,)
                ).fetchone()[0]
                >= 128
            ):
                raise HTTPException(409, "This task already has 128 subagents")
        elif body.status == "stopped" and prior["status"] in ("completed", "failed"):
            # A generic stop hook must not erase a more specific outcome.
            return dict(prior)
        row = s.db.execute(
            """INSERT INTO job_subagents(job,ref,agent,task,status,progress,created,updated)
               VALUES(?,?,?,?,?,?,?,?)
               ON CONFLICT(job,ref) DO UPDATE SET
                   agent=excluded.agent, task=coalesce(excluded.task,task), status=excluded.status,
                   progress=coalesce(excluded.progress,progress), updated=excluded.updated
               RETURNING *""",
            (
                job_id,
                body.ref,
                body.agent or prior["agent"],
                body.task,
                body.status,
                body.progress,
                s.now,
                s.now,
            ),
        ).fetchone()
        s.db.execute("UPDATE jobs SET last_seen=? WHERE id=?", (s.now, job_id))
        return dict(row)


def overlapping(s: Session, path_key: str) -> list:
    """Live leases on this path, a folder above it, or anything below it."""
    parts = path_key.split("/")
    above = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    # Keep the small ancestor list outermost. With IN, SQLite can scan the entire
    # room via the expiry index for each requested path. CROSS JOIN keeps these
    # as exact (room, path_key) probes. The descendant range ends just after "/".
    parents = ",".join("(?)" for _ in above)
    return s.db.execute(
        f"""WITH parents(path) AS (VALUES {parents})
           SELECT l.*,j.member,j.title,j.seq,j.agent,m.display FROM (
               SELECT h.* FROM parents p CROSS JOIN leases h
                WHERE h.room=? AND h.path_key=p.path
               UNION ALL
               SELECT * FROM leases WHERE room=? AND path_key>? AND path_key<?
           ) l JOIN jobs j ON j.id=l.job JOIN members m ON m.id=j.member
           WHERE l.expires>? ORDER BY l.path_key""",
        (*above, s.room, s.room, path_key + "/", path_key + "0", s.now),
    ).fetchall()


def reserve(s: Session, job: str, path: str, lease_id: str | None = None) -> dict:
    expires = s.now + LEASE_SECONDS
    path_key = key(path)
    if lease_id is None:
        lease_id = new_id()
        s.db.execute(
            "INSERT INTO leases VALUES(?,?,?,?,?,?)",
            (lease_id, s.room, job, path, path_key, expires),
        )
    else:
        s.db.execute("UPDATE leases SET expires=? WHERE id=? AND job=?", (expires, lease_id, job))
    s.db.execute("DELETE FROM waits WHERE requester=? AND path_key=?", (job, path_key))
    return {"id": lease_id, "path": path, "expires": expires}


@router.post("/jobs/{job_id}/claim")
def claim(job_id: str, body: Claim, access: Auth):
    """Check and reserve as one transaction. A busy result is not permission to write."""
    with access.session(write=True) as s:
        job = s.job(job_id)
        s.db.execute("UPDATE jobs SET last_seen=? WHERE id=?", (s.now, job_id))
        if not access.browser:
            presence.activity(s, job_id, "claim")
        free, blocked, seen = {}, [], set()
        for path in body.paths:
            path_key = key(path)
            if path_key in seen:
                continue
            seen.add(path_key)
            live = overlapping(s, path_key)
            others = [lease for lease in live if lease["job"] != job_id]
            if not others:
                own = next((x["id"] for x in live if x["path_key"] == path_key), None)
                free[path_key] = (path, own)
                continue
            # Wait on the requested path. A folder may have several holders.
            current = others[0]
            wanted = current["path"] if current["path_key"] == path_key else path
            s.db.execute(
                """INSERT INTO waits VALUES(?,?,?,?,?,?)
                   ON CONFLICT(requester,path_key) DO UPDATE SET
                   holder=excluded.holder,lease=excluded.lease,path=excluded.path,
                   created=excluded.created WHERE waits.lease<>excluded.lease""",
                (job_id, current["job"], current["id"], wanted, path_key, s.now),
            )
            # Keep the exact blockers from this attempt. A new holder is not a
            # replacement for a released lease until the requester retries.
            s.db.execute(
                "DELETE FROM wait_blockers WHERE requester=? AND path_key=?", (job_id, path_key)
            )
            if len(others) > 1:
                s.db.executemany(
                    "INSERT INTO wait_blockers(requester,path_key,lease) VALUES(?,?,?)",
                    ((job_id, path_key, item["id"]) for item in others[1:]),
                )
            blocked.extend(
                {
                    "path": lease["path"],
                    "requested": path,
                    "holder": lease["display"],
                    "lease": lease["id"],
                    "seq": lease["seq"],
                    "agent": lease["agent"],
                    "member": lease["member"],
                    "title": lease["title"],
                    "job": lease["job"],
                    "notify_me": job["seq"] > lease["seq"],
                }
                for lease in others
            )
        acquired = []
        if not (body.atomic and blocked):
            acquired = [reserve(s, job_id, path, lease) for path, lease in free.values()]
            new = [path for path, lease in free.values() if not lease]
            if new:
                record(
                    s,
                    "file",
                    "Reserved " + str(len(new)) + (" file" if len(new) == 1 else " files"),
                    job=job_id,
                    detail="\n".join(new)[:6000],
                    origin="workspace",
                )
        if blocked:
            record(
                s,
                "file",
                "Waiting for a file reservation",
                job=job_id,
                status="waiting",
                detail="\n".join(item["path"] for item in blocked)[:6000],
                origin="workspace",
            )
        return {"acquired": acquired, "blocked": blocked, "ok": not blocked}


@router.post("/jobs/{job_id}/heartbeat")
def heartbeat(job_id: str, body: Leases, access: Auth):
    """Only extend exact, currently active lease IDs owned by this job."""
    with access.session(write=True) as s:
        s.job(job_id)
        s.db.execute("UPDATE jobs SET last_seen=? WHERE id=?", (s.now, job_id))
        renewed = []
        for lease in set(body.leases):
            if s.db.execute(
                "UPDATE leases SET expires=? WHERE id=? AND job=?",
                (s.now + LEASE_SECONDS, lease, job_id),
            ).rowcount:
                renewed.append(lease)
        return {"renewed": renewed, "expires": s.now + LEASE_SECONDS}


@router.post("/jobs/{job_id}/release")
def release(job_id: str, body: Leases, access: Auth):
    with access.session(write=True) as s:
        s.job(job_id)
        count = 0
        for lease in set(body.leases):
            count += s.db.execute(
                "DELETE FROM leases WHERE id=? AND job=?", (lease, job_id)
            ).rowcount
        return {"released": count}


@router.post("/jobs/{job_id}/finish")
def finish(job_id: str, access: Auth):
    with access.session(write=True) as s:
        if (
            s.role == "agent"
            and s.db.execute(
                "SELECT 1 FROM workspace_drafts WHERE holder=? AND state='editing'", (job_id,)
            ).fetchone()
        ):
            raise HTTPException(409, "Pause or submit the active draft before finishing this task")
        if not s.db.execute(
            "UPDATE jobs SET ended=coalesce(ended,?) WHERE id=? AND member=?",
            (s.now, job_id, s.member),
        ).rowcount:
            raise HTTPException(404, "Job not found")
        s.db.execute("DELETE FROM leases WHERE job=?", (job_id,))
        s.db.execute("DELETE FROM waits WHERE requester=?", (job_id,))
        return {"finished": job_id}


@router.get("/inbox")
def inbox(access: Auth, job: str | None = None):
    """Active decisions for the later prompt only, plus handoffs and released waits."""
    with access.session() as s:
        if job:
            s.job(job)
        return job_inbox(s, job)


def job_inbox(s: Session, job: str | None):
    rows = s.db.execute(
        """SELECT w.requester,w.path,w.holder AS original_holder,l.job AS holder,
                      a.seq AS rseq,b.seq AS hseq,a.member AS rmem,b.member AS hmem,
                      r.display AS rname,h.display AS hname,l.id AS live,l.path AS held_path,
                      a.agent AS requester_agent,b.agent AS holder_agent,
                      current.job AS current_job,e.id AS question,e.answered
               FROM waits w JOIN jobs a ON w.requester=a.id
               JOIN members r ON a.member=r.id
               LEFT JOIN leases current ON current.room=a.room AND current.path_key=w.path_key
                                        AND current.expires>?
               LEFT JOIN leases l ON l.id IN (
                   SELECT w.lease UNION ALL SELECT x.lease FROM wait_blockers x
                   WHERE x.requester=w.requester AND x.path_key=w.path_key
               ) AND l.expires>? AND l.room=a.room
               LEFT JOIN jobs b ON b.id=l.job AND b.room=a.room
               LEFT JOIN members h ON h.id=b.member
               LEFT JOIN exchanges e ON e.id=(
                  SELECT q.exchange FROM file_questions q JOIN exchanges x ON x.id=q.exchange
                  WHERE q.lease=l.id AND x.sender=a.id AND x.recipient=b.id
                  ORDER BY q.exchange DESC LIMIT 1)
               LEFT JOIN agent_sessions p ON p.job=a.id
               WHERE a.room=? AND (a.member=? OR b.member=?) AND a.ended IS NULL
               AND a.last_seen>? AND (p.job IS NULL OR p.expires>?)
               ORDER BY w.created,w.path_key,b.seq,l.path_key""",
        (s.now, s.now, s.room, s.member, s.member, s.now - 3600, s.now),
    )
    groups, available, requests = {}, [], []
    for row in rows:
        if row["live"] is None:
            if row["rmem"] == s.member and (not job or job == row["requester"]):
                available.append(
                    {
                        "job": row["requester"],
                        "holder": row["original_holder"],
                        "current_job": row["current_job"],
                        "path": row["path"],
                        "action": "Check your copy and claim again before writing",
                    }
                )
            continue
        if not job or job in (row["requester"], row["holder"]):
            requests.append(
                {
                    "lease": row["live"],
                    "path": row["held_path"],
                    "requested": row["path"],
                    "requester": row["requester"],
                    "holder": row["holder"],
                    "requester_member": row["rmem"],
                    "holder_member": row["hmem"],
                    "requester_name": row["rname"],
                    "holder_name": row["hname"],
                    "requester_seq": row["rseq"],
                    "holder_seq": row["hseq"],
                    "requester_agent": row["requester_agent"],
                    "holder_agent": row["holder_agent"],
                    "question": row["question"],
                    "answered": row["answered"] is not None,
                }
            )
        holding = row["hseq"] > row["rseq"]
        mine, other = (
            (row["holder"], row["requester"]) if holding else (row["requester"], row["holder"])
        )
        if row["hmem" if holding else "rmem"] != s.member or (job and job != mine):
            continue
        # The later job can be waiting on one path and holding another.
        event_id = f"{mine}.{other}.{'holding' if holding else 'waiting'}"
        event = groups.setdefault(
            event_id,
            {
                "id": event_id,
                "job": mine,
                "other_job": other,
                "holding": holding,
                "other": row["rname" if holding else "hname"],
                "paths": {},
            },
        )
        path = row["held_path"] if holding else row["path"]
        event["paths"][path] = None
    for event in groups.values():
        event["paths"] = list(event["paths"])
    return {
        # Show the paths this job needs first, regardless of who asked first.
        "conflicts": sorted(groups.values(), key=lambda event: event["holding"]),
        "file_requests": requests,
        "available": available,
        "offers": [] if job else list(map(dict, visible_offers(s))),
    }


def visible_offers(s: Session):
    return s.db.execute(
        """SELECT o.id,l.path,m.display AS sender,l.expires,t.job AS waiting_job,
                     l.job AS holder,l.id AS lease FROM offers o
               JOIN leases l ON o.lease=l.id JOIN jobs j ON j.id=l.job
               JOIN members m ON m.id=j.member LEFT JOIN offer_targets t ON t.offer=o.id
               LEFT JOIN jobs w ON w.id=t.job LEFT JOIN agent_sessions p ON p.job=t.job
               WHERE o.recipient=? AND l.expires>? AND l.room=? AND (t.job IS NULL OR
                 (w.ended IS NULL AND w.last_seen>? AND (p.job IS NULL OR p.expires>?)
                   AND (EXISTS(SELECT 1 FROM waits WHERE requester=t.job AND lease=l.id)
                       OR EXISTS(SELECT 1 FROM wait_blockers WHERE requester=t.job AND lease=l.id))))""",
        (s.member, s.now, s.room, s.now - 3600, s.now),
    )


@router.post("/handoffs", status_code=201)
def offer(body: Offer, access: Auth):
    """Offer a lease to another member. Sender keeps the lease until accepted."""
    with access.session(write=True) as s:
        s.find_member(body.to)
        if body.to == s.member:
            raise HTTPException(422, "Choose a different member")
        lease = s.db.execute(
            """SELECT l.* FROM leases l JOIN jobs j ON l.job=j.id
               WHERE l.id=? AND j.member=? AND l.room=? AND l.expires>?""",
            (body.lease, s.member, s.room, s.now),
        ).fetchone()
        if not lease:
            raise HTTPException(404, "Lease not found")
        return {"id": file_requests.make_offer(s, lease, body.to, body.waiting_job)}


@router.post("/handoffs/{offer_id}/accept")
def accept(offer_id: str, body: Accept, access: Auth):
    """A human confirms local file freshness before acquiring a new lease."""
    with access.session(write=True) as s:
        row = s.db.execute(
            """SELECT l.*,t.job AS waiting_job FROM offers o JOIN leases l ON o.lease=l.id
               LEFT JOIN offer_targets t ON t.offer=o.id
               WHERE o.id=? AND o.recipient=? AND l.room=? AND l.expires>?""",
            (offer_id, s.member, s.room, s.now),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Offer expired or not addressed to this member")
        target = row["waiting_job"]
        file_requests.check_offer(s, row, s.member, target)
        # A job may own both a folder and its contents. Transferring either
        # to a new job would split that reservation. Recheck inside this write.
        if any(item["id"] != row["id"] for item in overlapping(s, row["path_key"])):
            raise HTTPException(
                409,
                "Release overlapping parent or child reservations before accepting this handoff",
            )
        if not target:
            target = begin(s, Job(title="Handoff: " + row["path"][:220]))["id"]
        # An accepted file does not resolve a wait for its parent folder.
        s.db.execute(
            """DELETE FROM waits WHERE lease=? AND requester IN (SELECT id FROM jobs WHERE member=?)
               AND (path_key=? OR (path_key>? AND path_key<?))
               AND (? IS NULL OR requester=?)""",
            (
                row["id"],
                s.member,
                row["path_key"],
                row["path_key"] + "/",
                row["path_key"] + "0",
                row["waiting_job"],
                target,
            ),
        )
        s.db.execute("DELETE FROM leases WHERE id=?", (row["id"],))
        lease = reserve(s, target, row["path"])
        record(
            s, "file", "Reservation transferred", job=target, detail=row["path"], origin="workspace"
        )
        return {"job": target, "lease": lease}
