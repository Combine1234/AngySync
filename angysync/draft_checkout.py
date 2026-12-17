"""Verify a complete source set before adopting it into the approved checkout."""

import contextlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from .client import Problem, config_path, home, private_write, safe_id
from .device_client import check_member_binding, checked_path
from .draft_rules import MAX_BYTES, allowed_path, as_source, checksum, in_scope


class UnsafeDraft(Problem):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def git(root, *args, stdin=None):
    try:
        return subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", str(root), *args],
            # The MCP reader owns the parent's stdin. Git for Windows can
            # block when checking that same pipe, even for a read-only query.
            stdin=subprocess.DEVNULL if stdin is None else None,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UnsafeDraft("invalid", "Cannot verify the Git baseline") from exc


def git_base(root, paths):
    if not any((p / ".git").exists() for p in (root, *root.parents)):
        return None
    ignore = git(
        root,
        "check-ignore",
        "--no-index",
        "--stdin",
        "-z",
        stdin=b"".join(name.encode("utf-8") + bytes([0]) for name in paths),
    )
    if ignore.returncode != 1:
        raise UnsafeDraft("scope", "A selected path is ignored or Git cannot verify it")
    head = git(root, "rev-parse", "--verify", "HEAD")
    if head.returncode:
        raise UnsafeDraft("invalid", "Commit the Git baseline before enabling draft sync")
    return head.stdout.decode("ascii").strip()


def select_paths(root, folders, task):
    paths = task["paths"]
    if not 1 <= len(paths) <= 100:
        raise UnsafeDraft("scope", "Invalid selection")
    for name in paths:
        if allowed_path(name) != name or not in_scope(name, folders):
            raise UnsafeDraft("scope", "Review selected files and approved folders")
    for directory in {(root / name).parent for name in paths}:
        check_member_binding(root, cwd=directory)
    base = git_base(root, paths)
    if task["batch"] and task["git"] != base:
        raise UnsafeDraft("conflict", "Check out the same Git commit before continuing")
    return sorted(paths), base


def read_file(root, name, *, missing=False):
    path = checked_path(root, name, missing=missing)
    check_member_binding(root, cwd=path.parent)
    try:
        before = path.lstat()
        with path.open("rb") as stream:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise UnsafeDraft("changed", "File changed before opening")
            data = stream.read(MAX_BYTES + 1)
        after = checked_path(root, name).lstat()
        if not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns:
            raise UnsafeDraft("changed", "File changed while reading")
    except FileNotFoundError:
        if missing:
            return None
        raise
    try:
        as_source(data)
    except ValueError as exc:
        raise UnsafeDraft("invalid", "Sensitive, non-text or oversized source withheld") from exc
    return data


def stage_dir(root, task):
    path = home() / "drafts" / config_path(root).stem / safe_id(task["id"]) / safe_id(task["batch"])
    if path.resolve().is_relative_to(root):
        raise UnsafeDraft("scope", "The staging directory must be outside the project")
    return path


def normalized_text(root, name, data):
    """Recognize a configured CRLF checkout without running a Git filter."""
    if b"\r\n" not in data or b"\n" in data.replace(b"\r\n", b""):
        return data
    attrs = git(
        root, "check-attr", "-z", "text", "eol", "filter", "working-tree-encoding", "--", name
    )
    if attrs.returncode:
        return data
    parts = attrs.stdout.split(b"\0")
    values = dict(zip(parts[1::3], parts[2::3], strict=True))
    if values.get(b"text") == b"unset" or any(
        values.get(k) not in (b"unspecified", b"unset")
        for k in (b"filter", b"working-tree-encoding")
    ):
        return data
    eol = values.get(b"eol")
    convert = eol == b"crlf"
    if eol == b"unspecified":
        auto = git(root, "config", "--get", "core.autocrlf").stdout.strip().lower()
        convert = auto in (b"true", b"yes", b"on", b"1")
        if not convert and auto != b"input" and values.get(b"text") in (b"set", b"auto"):
            default = git(root, "config", "--get", "core.eol").stdout.strip().lower()
            convert = default == b"crlf" or (os.name == "nt" and default in (b"", b"native"))
    return data.replace(b"\r\n", b"\n") if convert else data


def matches_base(root, name, base, original, commit):
    """Compare raw bytes only. Never invoke checkout filters or smudge commands."""
    if base["sha256"]:
        return checksum(original) == base["sha256"] or bool(
            commit and checksum(normalized_text(root, name, original)) == base["sha256"]
        )
    if commit:
        result = git(root, "rev-parse", "--verify", commit + ":./" + name)
        if result.returncode == 0:
            local = git(root, "hash-object", "--no-filters", "--stdin", stdin=original)
            if not local.returncode and local.stdout == result.stdout:
                return True
            normalized = normalized_text(root, name, original)
            if original != normalized:
                local = git(root, "hash-object", "--no-filters", "--stdin", stdin=normalized)
                return not local.returncode and local.stdout == result.stdout
    return False


def verify_index(root, commit, originals):
    """Only examine selected paths, without reading the worktree through Git filters."""
    if not commit:
        return
    result = git(
        root,
        "--literal-pathspecs",
        "diff-index",
        "--cached",
        "--quiet",
        "--no-ext-diff",
        "--no-textconv",
        commit,
        "--",
        *originals,
    )
    if result.returncode:
        raise UnsafeDraft("conflict", "Review staged changes before adopting this draft.")
    missing = [name for name, data in originals.items() if data is None]
    if missing:
        tracked = git(root, "--literal-pathspecs", "ls-files", "-z", "--", *missing)
        if tracked.returncode or tracked.stdout:
            raise UnsafeDraft("conflict", "A tracked file was deleted locally. Review it first.")


def recheck(root, task, originals):
    if git_base(root, task["paths"]) != task["git"]:
        raise UnsafeDraft("conflict", "Git baseline changed during handoff")
    verify_index(root, task["git"], originals)
    for name, old in originals.items():
        if read_file(root, name, missing=True) != old:
            raise UnsafeDraft("changed", "Local changes kept. Review the staged handoff.")


def verify_destination(root, name, base, incoming, commit):
    original = read_file(root, name, missing=True)
    verify_index(root, commit, {name: original})
    if original is None or checksum(original) == incoming:
        return original
    if matches_base(root, name, base, original, commit):
        return original
    raise UnsafeDraft(
        "conflict", "A local file differs from the reviewed base. Save it separately first."
    )


def staged_set(root, task, folders, download):
    paths, commit = select_paths(root, folders, task)
    if paths != sorted(e["path"] for e in task["files"]):
        raise UnsafeDraft("scope", "Incomplete handoff manifest")
    folder = stage_dir(root, task)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    originals = {}
    for i, entry in enumerate(task["files"]):
        name = entry["path"]
        sha = entry["sha256"]
        if (
            entry["size"] > MAX_BYTES
            or len(sha) != 64
            or not all(c in "0123456789abcdef" for c in sha)
        ):
            raise UnsafeDraft("invalid", "Invalid handoff manifest")
        originals[name] = verify_destination(root, name, task["paths"][name], sha, commit)
        data = download(sha)
        if checksum(data) != sha or len(data) != entry["size"]:
            raise UnsafeDraft("invalid", "Received draft checksum mismatch")
        as_source(data)
        private_write(folder / (str(i) + ".new"), data.decode("utf-8"), newline="")
        if originals[name] is not None:
            private_write(
                folder / (str(i) + ".original"), originals[name].decode("utf-8"), newline=""
            )
        else:
            (folder / (str(i) + ".original")).unlink(missing_ok=True)
    recheck(root, task, originals)
    private_write(folder / "manifest.json", json.dumps(task))
    return folder, originals


def install_file(root, name, old, data, mode):
    """Flush a complete sibling first. An unexpected new file always wins."""
    path = checked_path(root, name, missing=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    checked_path(root, name, missing=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".angysync-")
    try:
        with os.fdopen(fd, "wb") as out:
            if out.write(data) != len(data):
                raise OSError("Incomplete write")
            out.flush()
            os.fsync(out.fileno())
        if mode is not None:
            os.chmod(temp, mode)
        if read_file(root, name, missing=True) != old:
            raise UnsafeDraft("changed", "Destination changed before adoption")
        if old is not None:
            os.replace(temp, path)
        elif os.name == "nt":
            # Windows rename fails when a destination exists.
            os.rename(temp, path)
        else:
            os.link(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def install_set(root, task, folder, originals):
    recheck(root, task, originals)
    written = []
    try:
        for i, e in enumerate(task["files"]):
            name = e["path"]
            path = checked_path(root, name, missing=True)
            old = originals[name]
            data = (folder / (str(i) + ".new")).read_bytes()
            if checksum(data) != e["sha256"]:
                raise UnsafeDraft("invalid", "Staged data failed verification")
            if read_file(root, name, missing=True) != old:
                raise UnsafeDraft("changed", "Local changes kept. Review the staged handoff.")
            if old == data:
                continue
            mode = path.stat().st_mode & 0o777 if old is not None else None
            install_file(root, name, old, data, mode)
            written.append((path, old, data, mode))
    except (OSError, ValueError, Problem):
        for path, old, data, mode in reversed(written):
            with contextlib.suppress(OSError, Problem, ValueError):
                name = path.relative_to(root).as_posix()
                if read_file(root, name, missing=True) == data:
                    if old is None:
                        path.unlink()
                    else:
                        install_file(root, name, data, old, mode)
        raise
