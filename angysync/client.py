"""Folder bindings and the common HTTP client used by the CLI, hooks and MCP."""

import contextlib
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from .checkout import repository
from .credentials import protect, unlock
from .paths import clean_text

DEFAULT_URL = "http://127.0.0.1:8844"


class Problem(Exception):
    """A user-facing error safe to display in a terminal."""


class PrivateProject(Problem):
    """A locally remembered choice to work without sharing this project."""


def safe_id(value: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{24}", value):
        raise Problem("Expected a full AngySync ID")
    return value


def home() -> Path:
    return Path(os.getenv("ANGYSYNC_HOME") or Path.home() / ".angysync").expanduser().resolve()


def job_origin(
    source: str, *, device: str | None = None, model: str | None = None, mode: str | None = None
) -> dict[str, str]:
    """Only send explicitly shared labels. Never infer them from the machine or prompt."""
    labels = {"device": device, "model": model, "mode": mode}
    origin = {"source": source}
    for key, value in labels.items():
        if value is None:
            value = os.getenv("ANGYSYNC_" + key.upper())
        if value and value.strip():
            origin[key] = value.strip()
    return origin


def server_url(value: str) -> str:
    try:
        parts = urlsplit(clean_text(value))
        host = parts.hostname
        if (
            not host
            or parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
            or parts.path not in ("", "/")
            or "\\" in value
            or parts.port == 0
        ):
            raise ValueError
    except (ValueError, UnicodeError) as exc:
        raise Problem("Use a server origin, such as https://workspace.example.org") from exc
    if parts.scheme != "https" and not (
        parts.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}
    ):
        raise Problem("Use HTTPS for remote providers. Plain HTTP is allowed only on loopback.")
    return value.strip().rstrip("/")


def private_write(path: Path, data: str, *, newline: str | None = None, replace: bool = True):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
            f.write(data)
        if replace:
            os.replace(name, path)
        elif os.name == "nt":
            os.rename(name, path)  # Windows rename fails when the destination already exists.
        else:
            os.link(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


@dataclass(frozen=True)
class Binding:
    root: Path
    server: str
    token: str
    room: str | None = None


def config_path(root: Path) -> Path:
    fingerprint = hashlib.sha256(os.path.normcase(str(root.resolve())).encode()).hexdigest()
    return home() / "bindings" / (fingerprint + ".json")


def save_config(root: Path, data: dict):
    path = config_path(root)
    if home().is_relative_to(root.resolve()) or root.resolve().is_relative_to(home()):
        raise Problem("Choose a project folder outside the directory that holds your credentials")
    # Concurrent agent sessions must never overwrite another session's privacy decision.
    try:
        private_write(path, json.dumps(protect(data)), replace=False)
    except FileExistsError as exc:
        raise Problem(
            "This folder is already configured. Use 'angysync leave' to forget it first."
        ) from exc


def save_binding(binding: Binding, *, room: str | None = None, name: str | None = None):
    repo, _ = repository(binding.root)
    if binding.room and room and binding.room != room:
        raise Problem("Workspace mismatch. No login saved.")
    info = {"server": server_url(binding.server), "token": binding.token, "repo": repo}
    if room or binding.room:
        info.update(room=safe_id(room or binding.room), name=name)
    save_config(binding.root, info)


def project_folders(start: Path, *, stop_at_login=True):
    """An independent checkout never inherits a parent repo's credentials."""
    root = start.resolve()
    for folder in (root, *root.parents):
        yield folder
        if (folder / ".git").exists() or (stop_at_login and config_path(folder).is_file()):
            break


def config_data(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise Problem("Invalid AngySync folder configuration.")
    return data


def binding_from(folder: Path, data: dict) -> Binding:
    if data.get("private"):
        raise PrivateProject("This project is private. Use 'angysync leave' to forget that choice.")
    data = unlock(data)
    if not data.get("server") or not data.get("token"):
        raise Problem("Invalid AngySync folder configuration.")
    room = safe_id(data["room"]) if data.get("room") else None
    return Binding(folder, server_url(data["server"]), data["token"], room)


def check_repository(data: dict, repo: str | None):
    saved = data.get("repo")
    if saved and not saved.startswith("local:") and saved != repo:
        raise Problem("The repository changed. Run 'angysync leave' here before reconnecting.")


def read_binding(start: Path | None = None) -> Binding:
    for folder in project_folders(start or Path.cwd()):
        path = config_path(folder)
        if path.is_file():
            data = config_data(path)
            binding = binding_from(folder, data)
            if data.get("repo"):
                check_repository(data, repository(folder)[0])
            return binding
    raise Problem("No workspace for this folder. Run 'angysync init', 'join' or 'connect' here.")


def decode(response):
    if not response.is_success:
        with contextlib.suppress(Exception):
            response.read()
        try:
            detail = str(response.json()["detail"])
        except (KeyError, ValueError, TypeError):
            detail = "The server could not complete this request"
        try:
            detail = clean_text(detail)[:400]
        except ValueError:
            detail = "Check the server response"
        raise Problem(f"HTTP {response.status_code}: {detail}")
    return response.json()


class Client:
    def __init__(self, binding: Binding, http=None):
        self.binding = binding
        self.verify_binding = None
        self._verified = False
        self._own = http is None
        self.http = (
            http
            if http is not None
            else httpx.Client(
                base_url=server_url(binding.server),
                trust_env=False,
                timeout=httpx.Timeout(30, connect=5),
            )
        )
        self.headers = {"Authorization": "Bearer " + binding.token} if binding.token else {}

    def close(self):
        if self._own:
            self.http.close()

    def request(self, method: str, path: str, **kwargs):
        if self.verify_binding is not None:
            self.verify_binding()
        check_state = method == "GET" and path in {"/state", "/overview", "/brief"}
        check_directory = method == "GET" and path == "/projects"
        if self.binding.room and not self._verified and not (check_state or check_directory):
            # A trashed primary workspace has no state. Its owner can still list and
            # restore it. Verify the same account through the directory in that case.
            self.get("/projects" if path.startswith("/projects/") else "/state")
        headers = {**self.headers, **kwargs.pop("headers", {})}
        if not self._own:
            kwargs.pop("timeout", None)
        try:
            data = decode(self.http.request(method, "/v1" + path, headers=headers, **kwargs))
            if self.binding.room and (check_state or check_directory):
                if check_directory:
                    active = data.get("projects", [])
                    account = data.get("account") or (active[0] if active else {})
                    self._verified = any(
                        row.get("id") == account.get("id") and row.get("room") == self.binding.room
                        for row in [*active, *data.get("deleted", [])]
                    )
                else:
                    self._verified = data.get("room", {}).get("id") == self.binding.room
                if not self._verified:
                    raise Problem(
                        "Workspace mismatch. Reconnect the intended project before sharing work."
                    )
            return data
        except httpx.HTTPError as exc:
            raise Problem(
                f"Could not reach {self.binding.server}. Check the server and connection."
            ) from exc

    def get(self, endpoint, **params):
        return self.request(
            "GET", endpoint, params={k: v for k, v in params.items() if v is not None}
        )

    def post(self, endpoint, **body):
        return self.request("POST", endpoint, json=body)


def lease_batches(ids: list[str]) -> Iterator[tuple[int, list[str]]]:
    from .coordination import MAX_LEASES_PER_REQUEST

    # An empty heartbeat keeps a job present. An empty release still checks ownership.
    for offset in range(0, max(1, len(ids)), MAX_LEASES_PER_REQUEST):
        yield offset, ids[offset : offset + MAX_LEASES_PER_REQUEST]


def release_leases(
    client: Client, job: str, leases: list[str], *, confirmed=None
) -> dict[str, Any]:
    """Report confirmed counts and return every ID needing review after an interrupted batch."""
    job = safe_id(job)
    ids = list(dict.fromkeys(leases))
    summary: dict[str, Any] = {"released": 0}
    for offset, chunk in lease_batches(ids):
        try:
            result = client.post(f"/jobs/{job}/release", leases=chunk)
            count = result.get("released") if isinstance(result, dict) else None
            if type(count) is not int or not 0 <= count <= len(chunk):
                raise Problem("Invalid release count from server")
        except (Problem, ValueError, OSError) as exc:
            # A lost reply can mean the server already committed this batch.
            summary.update(error=str(exc), unconfirmed=ids[offset:])
            break
        summary["released"] += count
        if confirmed is not None:
            confirmed(job, chunk)
    return summary
