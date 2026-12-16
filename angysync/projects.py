"""A member's private list of projects. Each project uses ordinary room authorization."""

import base64
import hmac
import unicodedata

from fastapi import APIRouter, HTTPException
from pydantic import Field

from .room import Body, Join, Name, add_member, end_membership, redeem
from .store import HOSTED_WORKSPACES, Auth, Session, digest, new_id
from .workspace_trash import deleted_workspaces, detach_guest, move_to_trash

router = APIRouter(prefix="/v1/projects", tags=["Projects"])


class Project(Body):
    name: Name


class Rename(Project):
    previous: Name | None = None


class ConfirmDeletion(Body):
    name: str = Field(min_length=1, max_length=64)


class Restore(Body):
    name: Name | None = None


def check_name(entries, name: str, *, exclude: str | None = None):
    key = unicodedata.normalize("NFKC", name).casefold()
    if any(
        p["room"] != exclude and unicodedata.normalize("NFKC", p["name"]).casefold() == key
        for p in entries
    ):
        raise HTTPException(409, "You already have a project with this name.")


def directory(s: Session):
    return s.db.execute(
        """SELECT m.id,m.room,m.display,m.role,r.name,
                  (SELECT count(*) FROM members WHERE room=m.room AND revoked IS NULL) AS members
           FROM active_memberships m JOIN rooms r ON r.id=m.room
           WHERE (m.id=? OR m.id IN
             (SELECT member FROM project_links WHERE account=?))
           ORDER BY m.id<>?,m.joined""",
        (s.member, s.member, s.member),
    ).fetchall()


def used_slots(s: Session, member: str):
    # Follow existing links both ways, including legacy nested project credentials.
    # Do not disclose sibling project identities to holders of a child token.
    return s.db.execute(
        """WITH RECURSIVE family(id) AS (
              SELECT ?
              UNION SELECT p.member FROM project_links p JOIN family f ON p.account=f.id
              UNION SELECT p.account FROM project_links p JOIN family f ON p.member=f.id
           ) SELECT count(*) FROM family f JOIN active_memberships m ON m.id=f.id""",
        (member,),
    ).fetchone()[0]


def slots(s: Session):
    if not s.store.hosted:
        return None
    used = used_slots(s, s.member)
    is_root = not s.db.execute("SELECT 1 FROM project_links WHERE member=?", (s.member,)).fetchone()
    return {"used": used, "max": HOSTED_WORKSPACES, "bytes": s.store.quota, "primary": is_root}


def require_slot(s: Session):
    limit = slots(s)
    if not limit:
        return
    if not limit["primary"]:
        raise HTTPException(403, "Use your primary account to create or join a workspace.")
    if limit["used"] >= limit["max"]:
        raise HTTPException(
            409,
            "Workspace limit reached. Each account can have up to 3 workspaces, including joined projects.",
        )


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
        return {
            "projects": list(map(dict, directory(s))),
            "slots": slots(s),
            "deleted": list(map(dict, deleted_workspaces(s))),
            "account": {"id": s.member, "display": account_display(s)},
        }


def account_display(s: Session):
    return s.db.execute("SELECT display FROM members WHERE id=?", (s.member,)).fetchone()[0]


@router.post("", status_code=201)
def create_project(body: Project, access: Auth):
    with access.session(write=True) as s:
        require_slot(s)
        entries = directory(s)
        check_name(entries, body.name)
        room = new_id()
        s.db.execute("INSERT INTO rooms(id,name,created) VALUES(?,?,?)", (room, body.name, s.now))
        if not s.store.hosted:
            s.db.execute(
                "INSERT INTO project_roots(room,root) VALUES(?,?)",
                (room, s.store.storage_root(s.db, s.room)),
            )
        return link(s, None if access.browser else access.token, room, account_display(s), "owner")


@router.post("/join", status_code=201)
def join_project(body: Join, access: Auth):
    with access.session(write=True) as s:
        require_slot(s)
        room = redeem(s.db, body.invite, s.now)
        if any(p["room"] == room for p in directory(s)):
            raise HTTPException(409, "You already belong to this project.")
        return link(s, None if access.browser else access.token, room, body.display, "member")


@router.post("/{room}/rename")
def rename_project(room: str, body: Rename, access: Auth):
    """Change only the shared label, keeping the workspace ID and all links intact."""
    with access.session(write=True) as s:
        entries = directory(s)
        entry = next((p for p in entries if p["room"] == room), None)
        if not entry:
            raise HTTPException(404, "Project not found")
        if entry["role"] != "owner":
            raise HTTPException(403, "Only the workspace owner can do that")
        if entry["name"] != body.name:
            if body.previous is not None and body.previous != entry["name"]:
                raise HTTPException(409, "The workspace name changed. Reopen the rename dialog.")
            check_name(entries, body.name, exclude=room)
            s.db.execute("UPDATE rooms SET name=? WHERE id=?", (body.name, room))
        return {"room": room, "name": body.name}


@router.post("/{room}/delete")
def delete_project(room: str, body: ConfirmDeletion, access: Auth):
    """Move a workspace to the owner's trash after explicit name confirmation."""
    with access.session(write=True) as s:
        entry = next((p for p in directory(s) if p["room"] == room), None)
        if not entry:
            raise HTTPException(404, "Project not found")
        if entry["role"] != "owner":
            raise HTTPException(403, "Only the workspace owner can do that")
        if entry["name"] != body.name:
            raise HTTPException(409, "Workspace name does not match. Reopen the delete dialog.")
        return move_to_trash(s, entry)


@router.post("/{room}/restore")
def restore_project(room: str, access: Auth, body: Restore | None = None):
    """Restore only within the retention window, accounting for new memberships."""
    with access.session(write=True) as s:
        entry = next((p for p in deleted_workspaces(s) if p["room"] == room), None)
        if not entry:
            raise HTTPException(404, "Workspace not found or recovery period expired.")
        if s.store.hosted and used_slots(s, entry["id"]) >= HOSTED_WORKSPACES:
            raise HTTPException(409, "Free a workspace slot before restoring.")
        name = body.name if body and body.name else entry["name"]
        check_name(directory(s), name)
        skipped = []
        if s.store.hosted:
            guests = s.db.execute(
                """SELECT id,display FROM members WHERE room=? AND role='member'
                   AND revoked IS NULL ORDER BY rowid""",
                (room,),
            ).fetchall()
            for guest in guests:
                if used_slots(s, guest["id"]) >= HOSTED_WORKSPACES:
                    detach_guest(s, guest["id"])
                    skipped.append(guest["display"])
        s.db.execute("UPDATE rooms SET name=? WHERE id=?", (name, room))
        s.db.execute("DELETE FROM workspace_trash WHERE room=?", (room,))
        return {"room": room, "name": name, "reinvite": skipped}


@router.post("/{room}/leave")
def leave_project(room: str, access: Auth):
    """Only a linked guest membership can be dropped. Preserve shared work."""
    with access.session(write=True) as s:
        entry = next((p for p in directory(s) if p["room"] == room), None)
        if not entry or entry["id"] == s.member or entry["role"] != "member":
            raise HTTPException(
                409, "You can only leave a joined project from your original account."
            )
        if s.db.execute("SELECT 1 FROM project_links WHERE account=?", (entry["id"],)).fetchone():
            raise HTTPException(409, "This membership holds other projects.")
        end_membership(s, entry["id"])
        return {"left": room}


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
