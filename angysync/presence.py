"""Keep pairing, each transport and explicit tool activity independent."""

from .store import Session

SCHEMA = """
CREATE TABLE IF NOT EXISTS job_signals(
 job TEXT PRIMARY KEY REFERENCES jobs ON DELETE CASCADE,
 pair_ref TEXT, mcp REAL, watch REAL, work_at REAL, work TEXT
);
CREATE TABLE IF NOT EXISTS agent_questions(
 exchange INTEGER PRIMARY KEY REFERENCES exchanges ON DELETE CASCADE,
 agent_reply INTEGER NOT NULL DEFAULT 0
);
"""


def connection_state(now, checked):
    """Display presence independently from the short window used for plan exchange."""
    if checked is None:
        return "unknown"
    elapsed = now - checked
    return "online" if elapsed < 45 else "late" if elapsed < 90 else "offline"


def signal(s: Session, job: str, channel: str):
    if channel not in ("mcp", "watch"):
        raise ValueError("Unknown transport")
    s.db.execute(
        f"""INSERT INTO job_signals(job,{channel}) VALUES(?,?)
            ON CONFLICT(job) DO UPDATE SET {channel}=excluded.{channel}""",
        (job, s.now),
    )


def activity(s: Session, job: str, kind: str, via: str | None = None) -> bool:
    """A scoped tool call or a live standalone MCP client. Never infer from a task label."""
    if via is not None and via not in ("cli", "mcp"):
        return False
    if s.role != "agent" and (
        via == "cli"
        or not s.db.execute(
            """SELECT 1 FROM job_signals g JOIN job_origins o ON g.job=o.job
           LEFT JOIN agent_sessions p ON p.job=g.job
           WHERE g.job=? AND g.mcp>? AND p.job IS NULL AND o.source='mcp'""",
            (job, s.now - 45),
        ).fetchone()
    ):
        return False
    s.db.execute(
        """INSERT INTO job_signals(job,work_at,work) VALUES(?,?,?)
           ON CONFLICT(job) DO UPDATE SET work_at=excluded.work_at,work=excluded.work""",
        (job, s.now, kind),
    )
    return True


def decorate(s: Session, tasks: list[dict]):
    """Read signals in batches for both the map and the workspace brief."""
    by_id = {j["id"]: j for j in tasks}
    ids = list(by_id)
    for offset in range(0, len(ids), 400):
        batch = ids[offset : offset + 400]
        placeholders = ",".join("?" for _ in batch)
        for row in s.db.execute(
            f"""SELECT j.id,g.*,p.expires FROM jobs j
                LEFT JOIN job_signals g ON g.job=j.id LEFT JOIN agent_sessions p ON p.job=j.id
                WHERE j.room=? AND j.id IN ({placeholders})""",
            (s.room, *batch),
        ):
            task = by_id[row["id"]]
            if row["pair_ref"] and s.member == task["member"] and s.role != "agent":
                task["pair_ref"] = row["pair_ref"]
            task["paired_until"] = row["expires"]
            expired = row["expires"] is not None and row["expires"] <= s.now
            last = task["last_sync"]
            task["connection"] = connection_state(s.now, last)
            legacy = (
                last if row["mcp"] is None or (last is not None and last > row["mcp"]) else None
            )

            def state(when, expired=expired):
                return "offline" if expired and when is not None else connection_state(s.now, when)

            working = not expired and row["work_at"] is not None and s.now - row["work_at"] < 90
            task["signal"] = dict(
                mcp=state(row["mcp"]),
                mcp_at=row["mcp"],
                watch=state(row["watch"]),
                watch_at=row["watch"],
                legacy=state(legacy),
                legacy_at=legacy,
                work_at=row["work_at"],
                work=row["work"],
                working=working,
                ready=not expired and (state(row["mcp"]) == "online" or working),
            )
