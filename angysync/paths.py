"""One portable namespace for Git checkouts and ordinary folders."""

import re
import unicodedata
from pathlib import Path

_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)", re.I)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
_CREDENTIAL = re.compile(r"(?:angy|agent|join|pair|internal|session)_[A-Za-z0-9_-]{43}")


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


def local_path(root: Path, name: str, cwd: Path | None = None) -> str:
    """Map a local write to a workspace path, including not-yet-created files."""
    from .client import project_folders

    if not name:
        raise ValueError("Missing file name")
    base = root.resolve(strict=True)
    target = ((cwd or base) / name).resolve(strict=False)
    if not target.is_relative_to(base):
        raise ValueError("Path leaves the bound workspace")
    if base not in project_folders(target.parent):
        raise ValueError("Path belongs to a separate project")
    return portable(target.relative_to(base).as_posix())
