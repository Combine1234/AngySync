"""An ordered workspace activity stream. Never read the chat stream or local transcripts."""

from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query
from pydantic import Field, field_validator

from . import presence
from .flow_text import WITHHELD, prompt_text, shared_text
from .room import Body
from .store import Auth, Session

router = APIRouter(prefix="/v1", tags=["Flow"])

_SCHEMA = """
CREATE TABLE flow_events(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 room TEXT NOT NULL REFERENCES rooms, member TEXT NOT NULL REFERENCES members,
 job TEXT REFERENCES jobs, kind TEXT NOT NULL, status TEXT NOT NULL, label TEXT NOT NULL,
 detail TEXT, progress INTEGER, file_id TEXT REFERENCES files ON DELETE SET NULL, created REAL NOT NULL,
 ref TEXT, origin TEXT NOT NULL DEFAULT 'workspace'
);
CREATE INDEX flow_by_room ON flow_events(room,id);
CREATE INDEX flow_by_task ON flow_events(room,job,id);
CREATE INDEX flow_by_type ON flow_events(room,kind,id);
CREATE INDEX flow_by_author ON flow_events(room,member,id);
CREATE INDEX flow_by_file ON flow_events(file_id);
CREATE UNIQUE INDEX flow_once ON flow_events(job,ref) WHERE ref IS NOT NULL;

-- Reuse published history exactly once. Never synthesize prompts for earlier jobs.
INSERT INTO flow_events(room,member,job,kind,status,label,detail,file_id,created)
SELECT * FROM (
 SELECT u.room,j.member,u.job,'task',u.kind,u.title,NULL,NULL,u.created AS ts
 FROM job_updates u JOIN jobs j ON j.id=u.job
 UNION ALL SELECT room,member,NULL,'file','done','Published file',NULL,id,created FROM files
 UNION ALL SELECT e.room,j.member,j.id,'exchange','asked','Question for task #'||p.seq,e.question,NULL,e.created
 FROM exchanges e JOIN jobs j ON j.id=e.sender JOIN jobs p ON p.id=e.recipient WHERE e.kind='question'
 UNION ALL SELECT e.room,j.member,j.id,'exchange','answered','Reply to task #'||p.seq,e.answer,NULL,e.answered
 FROM exchanges e JOIN jobs j ON j.id=e.recipient JOIN jobs p ON p.id=e.sender WHERE e.kind='question' AND e.answer IS NOT NULL
) ORDER BY ts;

CREATE TRIGGER flow_progress AFTER INSERT ON job_updates BEGIN
 INSERT INTO flow_events(room,member,job,kind,status,label,created)
 SELECT NEW.room,member,NEW.job,'task',NEW.kind,NEW.title,NEW.created FROM jobs WHERE id=NEW.job;
END;
CREATE TRIGGER flow_published AFTER INSERT ON files BEGIN
 INSERT INTO flow_events(room,member,kind,status,label,file_id,created)
 VALUES(NEW.room,NEW.member,'file','done','Published file',NEW.id,NEW.created);
END;
CREATE TRIGGER flow_exchange AFTER INSERT ON exchanges BEGIN
 INSERT INTO flow_events(room,member,job,kind,status,label,detail,created)
 SELECT NEW.room,j.member,NEW.sender,'exchange',
        CASE NEW.kind WHEN 'question' THEN 'asked' ELSE 'sent' END,
        CASE NEW.kind WHEN 'question' THEN 'Question for task #' ELSE 'Plan sent to task #' END||p.seq,
        NEW.question,NEW.created FROM jobs j JOIN jobs p ON p.id=NEW.recipient WHERE j.id=NEW.sender;
END;
CREATE TRIGGER flow_answer AFTER UPDATE OF answered ON exchanges
 WHEN NEW.answered IS NOT NULL AND OLD.answered IS NULL BEGIN
 INSERT INTO flow_events(room,member,job,kind,status,label,detail,created)
 SELECT NEW.room,j.member,NEW.recipient,'exchange','answered','Reply to task #'||p.seq,
        NEW.answer,NEW.answered FROM jobs j JOIN jobs p ON p.id=NEW.sender WHERE j.id=NEW.recipient;
END;
"""


_DELEGATIONS = """
CREATE TRIGGER IF NOT EXISTS flow_delegated AFTER INSERT ON job_subagents BEGIN
 INSERT INTO flow_events(room,member,job,kind,status,label,detail,origin,created)
 SELECT room,member,id,'subagent',NEW.status,NEW.agent,
        coalesce(NEW.task,'')||CASE WHEN NEW.progress IS NULL THEN '' ELSE char(10)||NEW.progress END,
        'reported',NEW.updated FROM jobs WHERE id=NEW.job;
END;
CREATE TRIGGER IF NOT EXISTS flow_delegation_update AFTER UPDATE ON job_subagents
 WHEN OLD.status IS NOT NEW.status OR OLD.progress IS NOT NEW.progress
 OR OLD.agent IS NOT NEW.agent OR OLD.task IS NOT NEW.task BEGIN
 INSERT INTO flow_events(room,member,job,kind,status,label,detail,origin,created)
 SELECT room,member,id,'subagent',NEW.status,NEW.agent,
        coalesce(NEW.progress,NEW.task),'reported',NEW.updated FROM jobs WHERE id=NEW.job;
END;
"""


def install(app: FastAPI):
    with app.state.store.db() as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='flow_events'"
        ).fetchone():
            db.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA + "\nCOMMIT;")
        db.executescript(_DELEGATIONS)
    app.include_router(router)


class Preference(Body):
    enabled: bool


class Prompt(Body):
    text: str = Field(min_length=1, max_length=6000)
    ref: str | None = Field(None, pattern=r"^[a-zA-Z0-9._-]{1,96}$")

    @field_validator("text")
    @classmethod
    def safe_text(cls, value):
        return prompt_text(value)


class Action(Body):
    kind: Literal["process", "test", "image", "file", "git", "review"]
    status: Literal["running", "done", "failed", "waiting"] = "running"
    label: str = Field(min_length=1, max_length=240)
    progress: int | None = Field(None, ge=0, le=100)
    detail: str | None = Field(None, min_length=1, max_length=2000)
    file_id: str | None = Field(None, pattern=r"^[a-f0-9]{24}$")

    @field_validator("label", "detail")
    @classmethod
    def safe_label(cls, value):
        return shared_text(value) if value is not None else None


def record(
    s: Session,
    kind: str,
    label: str,
    *,
    job=None,
    detail=None,
    status="done",
    file_id=None,
    progress=None,
    ref=None,
    origin="host",
):
    cursor = s.db.execute(
        """INSERT INTO flow_events(room,member,job,kind,status,label,detail,progress,file_id,created,ref,origin)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (s.room, s.member, job, kind, status, label, detail, progress, file_id, s.now, ref, origin),
    )
    return cursor.lastrowid


@router.post("/flow/preferences")
def sharing(body: Preference, access: Auth):
    """Change the caller's permission for this membership only. Paired agents cannot opt in."""
    with access.session(write=True) as s:
        s.db.execute(
            """INSERT INTO prompt_settings(member,enabled,updated) VALUES(?,?,?)
               ON CONFLICT(member) DO UPDATE SET enabled=excluded.enabled,updated=excluded.updated""",
            (s.member, body.enabled, s.now),
        )
        return {"enabled": s.shares_prompts()}


@router.post("/jobs/{job_id}/prompt")
def prompt(job_id: str, body: Prompt, access: Auth):
    with access.session(write=True) as s:
        s.job(job_id)
        if not s.shares_prompts():
            return {"shared": False, "reason": "off"}
        if body.text == WITHHELD:
            return {"shared": False, "reason": "sensitive"}
        if body.ref:
            existing = s.db.execute(
                "SELECT id FROM flow_events WHERE job=? AND ref=?", (job_id, body.ref)
            ).fetchone()
            if existing:
                return {"shared": True, "id": existing["id"]}
        event = record(
            s, "prompt", "User prompt", job=job_id, detail=body.text, ref=body.ref, origin="member"
        )
        return {"shared": True, "id": event}


@router.delete("/flow/prompts/{uid}")
def withdraw(uid: int, access: Auth):
    """Remove an individual prompt from this member's shared history."""
    with access.session(write=True) as s:
        removed = s.db.execute(
            "DELETE FROM flow_events WHERE room=? AND member=? AND kind='prompt' AND id=?",
            (s.room, s.member, uid),
        )
        if not removed.rowcount:
            raise HTTPException(404, "Your shared prompt was not found")
        return {"removed": True}


@router.post("/jobs/{job_id}/events", status_code=201)
def action(job_id: str, body: Action, access: Auth):
    with access.session(write=True) as s:
        s.job(job_id)
        if (
            body.file_id
            and not s.db.execute(
                "SELECT 1 FROM active_files WHERE id=? AND room=?", (body.file_id, s.room)
            ).fetchone()
        ):
            raise HTTPException(404, "Shared file not found")
        s.db.execute("UPDATE jobs SET last_seen=? WHERE id=?", (s.now, job_id))
        uid = record(s, job=job_id, origin="reported", **body.model_dump())
        if not access.browser:
            presence.activity(s, job_id, "reported")
        return {"id": uid}


@router.get("/flow")
def events(
    access: Auth,
    job: str | None = None,
    member: str | None = None,
    kind: Literal[
        "task",
        "prompt",
        "process",
        "image",
        "file",
        "git",
        "test",
        "review",
        "exchange",
        "subagent",
        "storage",
    ]
    | None = None,
    before: int | None = Query(None, ge=1),
    limit: int = Query(60, ge=1, le=100),
):
    with access.session() as s:
        conditions = ["e.room=?"]
        params = [s.room]
        for clause, value in [("e.job=?", job), ("e.member=?", member), ("e.id<?", before)]:
            if value is not None:
                conditions.append(clause)
                params.append(value)
        if kind in ("image", "file"):
            extra = (
                " AND (lower(f.path) GLOB '*.png' OR lower(f.path) GLOB '*.webp' OR lower(f.path) GLOB '*.jpg' OR lower(f.path) GLOB '*.jpeg' OR lower(f.path) GLOB '*.gif')"
                if kind == "image"
                else ""
            )
            conditions.append(f"(e.kind=? OR (e.kind<>'storage' AND f.id IS NOT NULL{extra}))")
            params.append(kind)
        elif kind:
            conditions.append("e.kind=?")
            params.append(kind)
        rows = s.db.execute(
            f"""SELECT e.id,e.job,e.member,e.kind,e.status,e.label,e.detail,e.progress,e.origin,e.created,
                  m.display,j.seq,j.agent,o.model,o.mode,o.device,o.source,
                  f.id AS file_id,f.path,f.version,f.size,f.revision
                FROM flow_events e JOIN members m ON m.id=e.member AND m.room=e.room
                LEFT JOIN jobs j ON j.id=e.job AND j.room=e.room
                LEFT JOIN job_origins o ON o.job=j.id
                LEFT JOIN active_files f ON f.id=e.file_id AND f.room=e.room
                WHERE {" AND ".join(conditions)}
                ORDER BY e.id DESC LIMIT ?""",
            (*params, limit + 1),
        ).fetchall()
        tasks = s.db.execute(
            """SELECT j.id,j.seq,j.title,j.agent,j.ended,j.member,m.display FROM jobs j
               JOIN members m ON m.id=j.member WHERE j.room=? ORDER BY j.seq DESC LIMIT 100""",
            (s.room,),
        )
        return {
            "events": list(map(dict, rows[:limit])),
            "tasks": list(map(dict, tasks)),
            "before": rows[limit - 1]["id"] if len(rows) > limit else None,
            "share_prompts": s.shares_prompts(),
        }
