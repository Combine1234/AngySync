"""The pilot syncs explicitly selected source text, never a whole checkout."""

import hashlib
import re
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, field_validator

from .devices import Hash, Id, normalize_folders
from .flow_text import WITHHELD, shared_text
from .goals import clean
from .paths import key, portable
from .room import Body

MAX_BYTES = 2 * 1024 * 1024
MAX_FILES = 100
EXTENSIONS = set(
    """
.txt .md .mdx .rst .py .pyi .js .mjs .jsx .cjs .ts .tsx .json .css .scss .sass .less
.html .htm .vue .svelte .java .kt .rs .go .c .cpp .h .hpp .cs .swift .dart .php .rb
.lua .luau .ino .yaml .yml .toml .xml .sql .graphql .gql .sh .ps1 .zig .ex .exs .r .scala
""".split()
)
PRIVATE = re.compile(
    r"(?:^|[._-])(?:env|credentials?|secrets?|keystore|authfile|"
    r"id_rsa|id_dsa|id_ed25519|private[-_]?key|service[-_]?account|kubeconfig)(?:$|[._-])",
    re.I,
)
# Design tokens and sign-in code are ordinary source. The same names on a data file are not.
PRIVATE_DATA = re.compile(r"(?:^|[._-])(?:tokens?|passwords?)(?:$|[._-])", re.I)
DATA = set(
    ".txt .md .mdx .rst .json .html .htm .yaml .yml .toml .xml .sql .graphql .gql .sh .ps1".split()
)
TYPE_DECLARATION = re.compile(r"(?:^|[._-])env(?=\.d\.ts$)", re.I)
KEY_MATERIAL = re.compile(
    r"(?:sk|rk|pk)_(?:live|test)_[a-z0-9]{8,}|AKIA[A-Z0-9]{16}|"
    r"(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://\S+:\S+@|"
    r"\b(?:api[_-]?key|password|secret|access[_-]?token)[\"']?\s*[:=]\s*[\"'][^\"'\r\n]{8,}",
    re.I,
)
Outcome = Literal["unknown", "passed", "failed"]
Revision = Annotated[int, Field(ge=1, le=2**31 - 1)]


def private_name(path: PurePosixPath) -> bool:
    parts = [*path.parts[:-1], TYPE_DECLARATION.sub("", path.name)]
    return any(
        PRIVATE.search(part) or (path.suffix.lower() in DATA and PRIVATE_DATA.search(part))
        for part in parts
    )


def allowed_path(name: str) -> str:
    name = portable(name)
    path = PurePosixPath(name)
    if (
        len(name.encode()) > 240
        or len(path.parts) < 2
        or path.name.startswith(".")
        or path.suffix.lower() not in EXTENSIONS
        or private_name(path)
    ):
        raise ValueError("Choose a source file under an approved folder")
    normalize_folders([str(path.parent)])
    return name


def in_scope(name, folders):
    return any(name.startswith(folder + "/") for folder in folders)


def as_source(data: bytes) -> str:
    if len(data) > MAX_BYTES or b"\0" in data:
        raise ValueError("Draft files must be UTF-8 text up to 2 MiB")
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise ValueError("Draft files must be UTF-8") from None
    if text.strip() and (
        KEY_MATERIAL.search(text) or shared_text(text, len(text) + 1, source=True) == WITHHELD
    ):
        raise ValueError("Sensitive file withheld")
    return text


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FileRequest(Body):
    lease: Id
    requester: Id


class DraftStart(Body):
    job: Id
    file_request: FileRequest | None = None
    title: str = Field(min_length=1, max_length=160)
    paths: list[str] = Field(min_length=1, max_length=MAX_FILES)
    assignment: str | None = Field(None, min_length=1, max_length=64)
    assignment_revision: int | None = Field(None, ge=0, le=2**31 - 1)
    _title = field_validator("title")(clean)

    @field_validator("assignment", mode="before")
    @classmethod
    def assignment_id(cls, value):
        # The assignments API returns integers. Drafts also support older string IDs.
        if type(value) is int and 0 < value < 2**63:
            return str(value)
        return value

    @field_validator("paths")
    @classmethod
    def unique(cls, items):
        paths = [allowed_path(p) for p in items]
        keys = set(map(key, paths))
        if len(keys) != len(paths):
            raise ValueError("Duplicate path")
        for name in keys:
            parent = name.rpartition("/")[0]
            while parent:
                if parent in keys:
                    raise ValueError("A draft file cannot also be a parent directory")
                parent = parent.rpartition("/")[0]
        return paths


class Entry(Body):
    path: str
    sha256: Hash
    size: int = Field(ge=0, le=MAX_BYTES)
    _path = field_validator("path")(allowed_path)


class StartBatch(Body):
    revision: Revision
    files: list[Entry] = Field(min_length=1, max_length=MAX_FILES)
    git: str | None = Field(None, pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")


class Checkpoint(Body):
    revision: Revision
    batch: Id


class Action(Body):
    job: Id
    file_request: FileRequest | None = None
    revision: Revision
    goal: int | None = Field(None, ge=0)
    reviewed: bool = False
    confirm_failed: bool = False
    note: str | None = Field(None, max_length=1000)
    outcome: Outcome | None = None

    @field_validator("note")
    @classmethod
    def public(cls, v):
        return clean(v) if v else v


class Report(Checkpoint):
    note: str = Field(min_length=1, max_length=1000)
    outcome: Outcome = "unknown"
    _note = field_validator("note")(clean)


class Issue(Body):
    revision: Revision
    code: Literal[
        "scope",
        "conflict",
        "quota",
        "offline",
        "invalid",
        "changed",
        "reservation",
        "waiting",
        "existing",
        "ready",
    ]
