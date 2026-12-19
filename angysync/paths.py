"""One portable namespace for Git checkouts and ordinary folders."""

import re
import unicodedata
from pathlib import Path

_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)", re.I)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
_CREDENTIAL = re.compile(r"(?:angy|agent|join|pair|internal|session|device)_[A-Za-z0-9_-]{43}")


def clean_text(value: str) -> str:
    if _CONTROL.search(value) or not value.strip():
        raise ValueError("Use a non-empty single line without control characters")
    return value.strip()


def public_text(value: str) -> str:
    """Reject recognizable AngySync keys before a public label or message is persisted."""
    if _CREDENTIAL.search(value):
        raise ValueError("Keep AngySync tokens and private links out of shared text")
    return clean_text(value)


def portable(value: str) -> str:
    """Validate an API path independently of the server's operating system."""
    path = unicodedata.normalize("NFC", value.replace("\\", "/"))
    if _CREDENTIAL.search(path):
        raise ValueError("Keep private credentials out of shared paths")
    if len(path.encode()) > 1024 or _CONTROL.search(path) or any(c in path for c in ':*?"<>|'):
        raise ValueError("Invalid workspace path")
    for part in path.split("/"):
        if (
            not part
            or part.endswith((" ", "."))
            or part.casefold() == ".git"
            or _DEVICE.match(part)
            or len(part.encode()) > 255
        ):
            raise ValueError("Expected a portable path inside the workspace, outside .git")
    return path


def key(value: str) -> str:
    return unicodedata.normalize("NFC", portable(value).casefold())


def check_project_path(base: Path, directory: Path, *, paired: bool = False):
    """A verified task may span matching logins, never a separate checkout or task."""
    from .client import config_path, project_folders
    from .device_client import check_member_binding
    from .paired import _file

    for folder in project_folders(directory, stop_at_login=False):
        if folder == base:
            return
        if _file(folder).is_file():
            break
        if config_path(folder).is_file():
            if not paired or not _file(base).is_file():
                break
            check_member_binding(base, cwd=folder)
    raise ValueError("Path belongs to a separate project")


def local_path(root: Path, name: str, cwd: Path | None = None, *, paired: bool = False) -> str:
    """Map a local write to a workspace path, including not-yet-created files."""

    if not name:
        raise ValueError("Missing file name")
    base = root.resolve(strict=True)
    target = ((cwd or base) / name).resolve(strict=False)
    if not target.is_relative_to(base):
        raise ValueError("Path leaves the bound workspace")
    check_project_path(base, target if target.is_dir() else target.parent, paired=paired)
    return portable(target.relative_to(base).as_posix())
