"""Read-only GitHub sources. Fetch regular blobs by a verified commit, never run Git hooks."""

import hashlib
import json
import re
import time
from urllib.parse import quote

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Query
from pydantic import Field, field_validator

from .coordination import Relative
from .flow import record
from .paths import key, portable, public_text
from .room import Body
from .store import CHUNK_BYTES, Auth, Session
from .versions import BASE, ID, computing, new_version

router = APIRouter(prefix="/v1/repository", tags=["GitHub source"])
MAX_TREE = 5000
MAX_RESPONSE = 8 * 1024**2
_SHA = r"^[a-f0-9]{40}$"
_REPO = re.compile(
    r"(?:https://github\.com/)?([a-zA-Z0-9][\w-]{0,38})/([\w.-]{1,100})/?", re.ASCII | re.I
)
_BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,159}")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
 room TEXT PRIMARY KEY REFERENCES rooms, repo TEXT NOT NULL, branch TEXT NOT NULL,
 head TEXT NOT NULL, checked REAL NOT NULL, member TEXT NOT NULL REFERENCES members
);
CREATE TABLE IF NOT EXISTS source_tree(
 room TEXT NOT NULL REFERENCES sources(room) ON DELETE CASCADE, path TEXT NOT NULL,
 path_key TEXT NOT NULL, sha TEXT NOT NULL,size INTEGER NOT NULL,
 PRIMARY KEY(room,path_key)
);
CREATE TABLE IF NOT EXISTS file_sources(
 file_id TEXT PRIMARY KEY REFERENCES files ON DELETE CASCADE, repo TEXT NOT NULL, head TEXT NOT NULL
);
"""


class Link(Body):
    repo: str = Field(max_length=170)
    branch: str = Field(default="", max_length=160)
    previous: str | None = Field(None, pattern=_SHA)

    @field_validator("repo")
    @classmethod
    def validate_repo(cls, value):
        match = _REPO.fullmatch(value.strip())
        if match:
            owner, project = match.groups()
            project = project.removesuffix(".git")
            if project.strip(".") and not owner.endswith("-"):
                return owner + "/" + project
        raise ValueError("Use a public GitHub repository URL or owner/repository.")

    @field_validator("branch")
    @classmethod
    def validate_branch(cls, value):
        if not value.strip():
            return ""
        if not valid_branch(value.strip()):
            raise ValueError("Use a branch name such as main or feature/preview.")
        return value.strip()


class ImportFile(Body):
    head: str = Field(pattern=_SHA)
    path: Relative
    base: BASE = 0
    job: ID | None = None


def valid_branch(name: str):
    return (
        _BRANCH.fullmatch(name)
        and ".." not in name
        and not name.endswith(("/", "."))
        and not any(
            not part or part.startswith(".") or part.lower().endswith(".lock")
            for part in name.split("/")
        )
    )


def install(app: FastAPI):
    with app.state.store.db() as db:
        db.executescript(_SCHEMA)
    app.include_router(router)


def _read(url: str, limit: int, *, raw=False):
    # Only fixed service hosts, no redirects, local proxy variables or user credentials.
    headers = {
        "Accept": "application/octet-stream" if raw else "application/vnd.github+json",
        "Accept-Encoding": "identity",
        "User-Agent": "AngySync-Workspace",
    }
    start = time.monotonic()
    try:
        with httpx.stream(
            "GET",
            url,
            headers=headers,
            timeout=httpx.Timeout(15, connect=8),
            trust_env=False,
            follow_redirects=False,
        ) as r:
            if r.status_code in (403, 429):
                raise HTTPException(
                    429, "GitHub rate limit or access restriction. Try again later."
                )
            if r.status_code != 200:
                raise HTTPException(
                    422, "Could not read this public GitHub repository, branch or file."
                )
            data = bytearray()
            for chunk in r.iter_bytes(65536):
                if len(data) + len(chunk) > limit:
                    raise HTTPException(
                        413, "GitHub response is too large. Choose a smaller repository or file."
                    )
                if time.monotonic() - start > 35:
                    raise HTTPException(504, "Timed out reading from GitHub.")
                data.extend(chunk)
            return bytes(data)
    except httpx.HTTPError as exc:
        raise HTTPException(
            502, "Could not reach GitHub. Check the host connection and retry."
        ) from exc


def snapshot(repo: str, branch: str):
    url = f"https://api.github.com/repos/{repo}"
    try:
        if not branch:
            branch = json.loads(_read(url, 1_000_000))["default_branch"]
        if not isinstance(branch, str) or not valid_branch(branch):
            raise ValueError
        commit = json.loads(
            _read(url + "/commits?per_page=1&sha=" + quote(branch, safe=""), 1_000_000)
        )[0]
        head = commit["sha"]
        tree_sha = commit["commit"]["tree"]["sha"]
        if not re.fullmatch(_SHA, head) or not re.fullmatch(_SHA, tree_sha):
            raise ValueError
        response = json.loads(_read(url + "/git/trees/" + tree_sha + "?recursive=1", MAX_RESPONSE))
        if response.get("truncated") or len(response["tree"]) > MAX_TREE:
            raise HTTPException(413, "Choose a repository with up to 5,000 tree entries.")
        files = {}
        for entry in response["tree"]:
            if entry["type"] != "blob" or entry["mode"] not in ("100644", "100755"):
                continue
            path = entry["path"]
            try:
                if portable(path) != path:
                    continue
            except ValueError:
                continue
            sha, size = entry["sha"], entry["size"]
            if not re.fullmatch(_SHA, sha) or type(size) is not int or size < 0:
                raise ValueError
            path_key = key(path)
            if path_key in files:
                raise HTTPException(
                    409, "The repository contains paths that differ only by case or normalization."
                )
            files[path_key] = (path, sha, size)
        if not files:
            raise HTTPException(422, "No portable regular files were found on that branch.")
        return public_text(branch), head, files
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, RecursionError) as exc:
        raise HTTPException(502, "Could not verify the GitHub snapshot.") from exc


def source(s: Session):
    row = s.db.execute(
        """SELECT repo,branch,head,checked,member,
              (SELECT count(*) FROM source_tree WHERE room=?) AS files
              FROM sources WHERE room=?""",
        (s.room, s.room),
    ).fetchone()
    return dict(row) if row else None


@router.get("")
def details(access: Auth):
    with access.session() as s:
        return {"repository": source(s), "max_bytes": CHUNK_BYTES}


@router.post("")
def connect(body: Link, access: Auth):
    with access.session() as s:
        s.owner_only()
        old = source(s)
        if (old["head"] if old else None) != body.previous:
            raise HTTPException(409, "The repository changed. Refresh before linking again.")
    with computing(access, "git", "Read GitHub snapshot", owner_only=True):
        branch, head, files = snapshot(body.repo, body.branch)
        with access.session(write=True) as s:
            s.owner_only()
            if source(s) != old:
                raise HTTPException(409, "Another owner updated the repository. Refresh and retry.")
            s.db.execute("DELETE FROM sources WHERE room=?", (s.room,))
            s.db.execute(
                "INSERT INTO sources(room,repo,branch,head,checked,member) VALUES(?,?,?,?,?,?)",
                (s.room, body.repo, branch, head, s.now, s.member),
            )
            s.db.executemany(
                "INSERT INTO source_tree(room,path_key,path,sha,size) VALUES(?,?,?,?,?)",
                [(s.room, k, *v) for k, v in files.items()],
            )
            record(
                s, "git", "Linked " + body.repo, detail=f"{branch} · {head} · {len(files)} files"
            )
            return {"repository": source(s)}


@router.delete("")
def disconnect(access: Auth, head: str = Query(pattern=_SHA)):
    with access.session(write=True) as s:
        s.owner_only()
        if not s.db.execute("DELETE FROM sources WHERE room=? AND head=?", (s.room, head)).rowcount:
            raise HTTPException(409, "No matching repository. Refresh and retry.")
        record(
            s, "git", "Disconnected GitHub source", detail="The workspace keeps its saved versions."
        )
        return {"disconnected": True}


@router.get("/tree")
def tree(access: Auth, q: str = Query("", max_length=180), skip: int = Query(0, ge=0)):
    with access.session() as s:
        linked = source(s)
        if not linked:
            raise HTTPException(404, "No repository linked")
        rows = s.db.execute(
            """SELECT t.path,t.size,coalesce(f.version,0) AS base,f.id AS file_id,
                      coalesce(p.head=r.head AND p.repo=r.repo,0) AS imported
               FROM source_tree t JOIN sources r ON r.room=t.room
               LEFT JOIN active_files f ON f.id=(SELECT id FROM active_files WHERE room=t.room AND path_key=t.path_key
                                         ORDER BY version DESC LIMIT 1)
               LEFT JOIN file_sources p ON p.file_id=f.id
               WHERE t.room=? AND instr(t.path_key,?) ORDER BY t.path_key LIMIT 101 OFFSET ?""",
            (s.room, q.strip().casefold(), skip),
        ).fetchall()
        return {"repository": linked, "files": list(map(dict, rows[:100])), "more": len(rows) > 100}


@router.post("/import", status_code=201)
def import_file(body: ImportFile, access: Auth):
    with access.session() as s:
        if body.job:
            s.job(body.job)
        linked = source(s)
        if not linked or linked["head"] != body.head:
            raise HTTPException(
                409, "Refresh the repository and check the commit before importing."
            )
        item = s.db.execute(
            "SELECT * FROM source_tree WHERE room=? AND path_key=?", (s.room, key(body.path))
        ).fetchone()
        if not item or item["path"] != body.path:
            raise HTTPException(404, "This file isn't part of the linked commit.")
        if item["size"] > CHUNK_BYTES:
            raise HTTPException(413, "For files over 8 MiB, use Shared files to upload directly.")
        s.store.check_quota(s.db, s.room, item["size"], s.now)
    with computing(access, "git", "Import " + body.path, job=body.job):
        url = f"https://raw.githubusercontent.com/{linked['repo']}/{body.head}/" + quote(
            body.path, safe="/"
        )
        blob = _read(url, item["size"], raw=True)
        actual = hashlib.sha1(
            b"blob " + str(len(blob)).encode() + b"\0" + blob, usedforsecurity=False
        ).hexdigest()
        if actual != item["sha"] or len(blob) != item["size"]:
            raise HTTPException(
                502, "Contents did not match the pinned Git blob. No version saved."
            )
        if blob.startswith(b"version https://git-lfs.github.com/spec/"):
            raise HTTPException(
                422,
                "Upload the actual large file through Shared files instead of its Git LFS pointer.",
            )
        with new_version(
            access,
            body.path,
            body.base,
            blob,
            revision=body.head,
            job=body.job,
            kind="git",
            label="Imported from " + linked["repo"],
        ) as (s, version):
            if source(s) != linked:
                raise HTTPException(409, "Repository changed while importing. No version saved.")
            s.db.execute(
                "INSERT INTO file_sources(file_id,repo,head) VALUES(?,?,?)",
                (version["id"], linked["repo"], body.head),
            )
            return version
