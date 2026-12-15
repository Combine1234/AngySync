"""A member's private list of projects. Each project uses ordinary room authorization."""

import base64
import hmac
import unicodedata

from fastapi import APIRouter, HTTPException

from .room import Body, Join, Name, add_member, redeem
from .store import Auth, Session, digest, new_id

router = APIRouter(prefix="/v1/projects", tags=["Projects"])


class Project(Body):
    name: Name


def directory(s: Session):
    return s.db.execute(
        """SELECT m.id,m.room,m.display,m.role,r.name,
                  (SELECT count(*) FROM members WHERE room=m.room AND revoked IS NULL) AS members
           FROM members m JOIN rooms r ON r.id=m.room
           WHERE m.revoked IS NULL AND (m.id=? OR m.id IN
             (SELECT member FROM project_links WHERE account=?))
           ORDER BY m.id<>?,m.rowid""",
        (s.member, s.member, s.member),
    ).fetchall()


def project_token(account_token: str, member: str) -> str:
    # Derive a distinct credential for every membership, including re-joins.
    # The database holds only its digest. A project credential cannot open its parent.
    raw = hmac.digest(account_token.encode(), f"angysync/project/{member}".encode(), "sha256")
    return "angy_" + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def link(s: Session, token: str | None, room: str, display: str, role: str):
    # A password session never mints reusable project credentials. The first
    # open with the account's permanent key can still derive one for CLI use.
    factory = (lambda mid: project_token(token, mid)) if token else None
    result = add_member(s.db, room, display, role, token_factory=factory)
    if token is None:
        del result["token"]
    s.db.execute("INSERT INTO project_links(account,member) VALUES(?,?)", (s.member, result["id"]))
    return result


@router.get("")
def list_projects(access: Auth):
    with access.session() as s:
        return {"projects": list(map(dict, directory(s)))}


@router.post("", status_code=201)
def create_project(body: Project, access: Auth):
    with access.session(write=True) as s:
        entries = directory(s)
        name = unicodedata.normalize("NFKC", body.name).casefold()
        if any(unicodedata.normalize("NFKC", p["name"]).casefold() == name for p in entries):
            raise HTTPException(409, "You already have a project with this name.")
        room = new_id()
        s.db.execute("INSERT INTO rooms(id,name,created) VALUES(?,?,?)", (room, body.name, s.now))
        s.db.execute(
            "INSERT INTO project_roots(room,root) VALUES(?,?)",
            (room, s.store.storage_root(s.db, s.room)),
        )
        return link(
            s, None if access.browser else access.token, room, entries[0]["display"], "owner"
        )


@router.post("/join", status_code=201)
def join_project(body: Join, access: Auth):
    with access.session(write=True) as s:
        room = redeem(s.db, body.invite, s.now)
        if any(p["room"] == room for p in directory(s)):
            raise HTTPException(409, "You already belong to this project.")
        return link(s, None if access.browser else access.token, room, body.display, "member")


@router.post("/{room}/open")
def open_project(room: str, access: Auth):
    with access.session(write=True) as s:
        entry = next((p for p in directory(s) if p["room"] == room), None)
        if not entry:
            raise HTTPException(404, "Project not found")
        if access.browser:
            return dict(entry)
        token = access.token
        if entry["id"] != s.member:
            token = project_token(token, entry["id"])
            # A rotated parent key also replaces the derived project key on next open.
            s.db.execute(
                "UPDATE members SET digest=? WHERE id=? AND digest<>?",
                (digest(token), entry["id"], digest(token)),
            )
        return {**entry, "token": token}
