"""Route a member to a project. All checkout identification happens on this machine."""

import unicodedata
from contextlib import closing
from pathlib import Path

from .checkout import repository
from .client import (
    Binding,
    Client,
    Problem,
    binding_from,
    check_repository,
    config_data,
    config_path,
    home,
    project_folders,
    read_binding,
    safe_id,
    save_config,
)
from .credentials import unlock
from .paths import public_text


def _key(text: str):
    return unicodedata.normalize("NFKC", text).strip().casefold()


def project_root(start: Path) -> Path:
    """Prefer an explicit decision or the nearest checkout, then a package or the cwd."""
    from .paired import _file

    start = start.resolve(strict=True)
    if not start.is_dir():
        raise Problem("Choose a project directory.")
    package = None
    for folder in project_folders(start):
        if config_path(folder).is_file() or _file(folder).is_file() or (folder / ".git").exists():
            return folder
        if package is None and any(
            (folder / f).is_file()
            for f in (
                "pyproject.toml",
                "package.json",
                "Cargo.toml",
                "go.mod",
                "pom.xml",
                "default.project.json",
            )
        ):
            package = folder
    return package or start


def account_for(root: Path, account: Path | None, records: dict) -> tuple[Binding, str, str | None]:
    """Use an explicitly selected member or the single independent member binding."""
    if account is not None:
        source = read_binding(account.resolve(strict=True))
        path = config_path(source.root)
        return source, path.stem, repository(source.root)[0]
    found = []
    for path, data in records.items():
        if not data.get("private") and not data.get("via"):
            found.append((binding_from(root, data), path.stem, data.get("repo")))
    if len(found) != 1:
        raise Problem(
            "Use --account PATH to select a connected folder, or run 'angysync connect' first."
        )
    return found[0]


class Project:
    """One checkout, one decision. No remote writes on a first encounter with an unknown project."""

    def __init__(self, start: Path, account: Path | None = None):
        self.root = project_root(start)
        self.account = account
        self.path = config_path(self.root)
        self.repo, name = repository(self.root)
        self.name = public_text(name)
        self.binding: Binding | None = None
        self.source = None
        self.pending = None

    def _local(self):
        if self.path.is_file():
            data = config_data(self.path)
            self.pending = None
            if data.get("private"):
                self.binding = None
                return {"connection": "private", "share_prompts": False}
            check_repository(data, self.repo)
            self.binding = binding_from(self.root, data)
            return {"connection": "connected"}
        if self.root.is_relative_to(home()) or home().is_relative_to(self.root):
            raise Problem("Choose a project directory outside AngySync settings.")
        return None

    def _save(self, result):
        binding, via, _ = self.source
        room = safe_id(result["room"])
        if not result.get("token"):
            raise Problem("The provider did not return a project credential.")
        data = {
            "server": binding.server,
            "token": result["token"],
            "via": via,
            "room": room,
            "repo": self.repo,
        }
        try:
            save_config(self.root, data)
        except Problem:
            if not self.path.is_file() or unlock(config_data(self.path)) != data:
                raise
        self.binding = binding_from(self.root, data)
        self.pending = None
        return {"connection": "connected", "project": result["name"]}

    def _open(self, client, room):
        return self._save(client.post(f"/projects/{safe_id(room)}/open"))

    def _match(self, directory, known, *, trusted_only=False):
        _, _, source_repo = self.source
        entries = directory["projects"]
        primary = directory.get("account") or (entries[0] if entries else {})
        main = next((p["room"] for p in entries if p["id"] == primary.get("id")), None)
        if source_repo and main:
            known.append({"room": main, "repo": source_repo})
        linked = {row["room"] for row in known if self.repo and row["repo"] == self.repo}
        if linked:
            if len(linked) == 1 and any(p["room"] in linked for p in entries):
                return next(iter(linked))
            raise Problem(
                "Saved project unavailable or ambiguous. Select an active project with 'angysync auto --room ID'."
            )
        if trusted_only:
            return None
        matches = [p["room"] for p in entries if _key(p["name"]) == _key(self.name)]
        if len(matches) == 1 and not any(
            row["room"] in matches and row.get("repo") for row in known
        ):
            return matches[0]
        if matches:
            raise Problem(
                "Project name is ambiguous or belongs to another repository. Use 'angysync auto --room ID' or 'angysync auto --private'."
            )
        return None

    def check_member_scope(self):
        from .paired import paired_root

        if self.path.is_file() and config_data(self.path).get("private"):
            return
        if paired_root(self.root):
            raise Problem(
                "This checkout has a task grant. Use 'angysync agent mcp' or finish it first."
            )

    def inspect(self, room: str | None = None, *, trusted_only=False, create=None):
        self.check_member_scope()
        if local := self._local():
            return local
        if self.pending:
            return self.pending
        records = {p: config_data(p) for p in (home() / "bindings").glob("*.json")}
        if (
            not room
            and self.repo
            and any(r.get("private") and r.get("repo") == self.repo for r in records.values())
        ):
            return {"connection": "private", "share_prompts": False}
        self.source = account_for(self.root, self.account, records)
        source, via, _ = self.source
        with closing(Client(source)) as client:
            directory = client.get("/projects")
            if room:
                if not any(p["room"] == safe_id(room) for p in directory["projects"]):
                    raise Problem("That project is not in this account. Join by invitation first.")
                return self._open(client, room)
            known = [
                r
                for r in records.values()
                if r.get("via") == via and r.get("server") == source.server
            ]
            if match := self._match(
                directory, known, trusted_only=trusted_only or create is not None
            ):
                if create is not None:
                    raise Problem("Repository already linked. Use auto --resume.")
                return self._open(client, match)
            if create is not None:
                if not create.strip() or public_text(create) != create:
                    raise Problem("Choose a nonempty public workspace name.")
                if any(_key(entry["name"]) == _key(create) for entry in directory["projects"]):
                    raise Problem("Workspace name already exists. Select it with auto --room ID.")
                self.name = create
        self.pending = {
            "connection": "needs_choice",
            "project": self.name,
            "share_prompts": False,
            "question": f"Add {self.name!r} to AngySync or keep it private on this device?",
            "choices": ["add", "private"],
        }
        return self.pending

    def decide(self, choice: str):
        self.check_member_scope()
        if local := self._local():
            if choice == "private" and local["connection"] != "private":
                raise Problem("Already connected. Run 'angysync leave' before making it private.")
            return local
        if choice == "private":
            save_config(self.root, {"private": True, "repo": self.repo})
            self.pending = None
            return {"connection": "private", "share_prompts": False}
        if choice != "add" or not self.pending:
            raise Problem("Ask the user to choose add or private first.")
        if project_root(self.root) != self.root or repository(self.root)[0] != self.repo:
            raise Problem("Project changed while waiting for approval. Reopen the project.")
        source, via, _ = self.source
        saved = config_data(home() / "bindings" / (via + ".json"))
        if binding_from(source.root, saved) != source:
            raise Problem("The selected account changed. Reopen the project before adding it.")
        with closing(Client(source)) as client:
            return self._save(client.post("/projects", name=self.name))


def auto_command(start, args):
    project = Project(start, args.account)
    if args.private:
        return project.decide("private")
    result = project.inspect(args.room, trusted_only=args.resume, create=args.create)
    if args.create is not None:
        if result["connection"] != "needs_choice":
            raise Problem("Cannot create in a connected or private project.")
        return project.decide("add")
    if args.resume and result["connection"] == "needs_choice":
        return {"connection": "unlinked", "share_prompts": False}
    if result["connection"] == "needs_choice":
        if args.add:
            return project.decide("add")
        print(result["question"])
        choice = input("[a] Add to AngySync / [p] Private / Enter to cancel: ").strip().lower()
        if choice in ("a", "add", "p", "private"):
            return project.decide("private" if choice.startswith("p") else "add")
        raise Problem("Cancelled. No project created or shared.")
    if result["connection"] == "connected" and "project" not in result:
        with closing(Client(project.binding)) as client:
            room = client.get("/state")["room"]
            if args.room and args.room != room["id"]:
                raise Problem(
                    "Already connected to a different project. Use 'angysync leave' first."
                )
            result["project"] = room["name"]
    return result
