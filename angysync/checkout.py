"""Local, network-free Git identity for project detection."""

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit


def repository(root: Path) -> tuple[str | None, str]:
    """Read local metadata only. Discard credentials, query strings and the full origin."""
    if not (root / ".git").exists() or not (git := shutil.which("git")):
        return None, root.name

    def read(*args):
        proc = subprocess.run(
            [git, "--no-pager", "--git-dir", str(root / ".git"), *args],
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            timeout=3,
            check=False,
        )
        return proc.stdout.decode().strip() if proc.returncode == 0 else ""

    try:
        origin = read("config", "--local", "--no-includes", "--get", "remote.origin.url")
        if "://" not in origin and re.match(r"^(?:[^/@]+@)?[^/:]{2,}:", origin):
            origin = "ssh://" + origin.replace(":", "/", 1)
        url = urlsplit(origin)
        if url.hostname and url.scheme in {"https", "http", "git", "ssh"}:
            path = url.path.strip("/").removesuffix(".git")
            name = path.rsplit("/", 1)[-1]
            host = url.hostname.casefold()
            if host == "github.com":
                path = path.casefold()
            if path:
                port = f":{url.port}" if url.port and url.port not in (22, 443, 80, 9418) else ""
                raw = f"{host}{port}/{path}"
                return hashlib.sha256(raw.encode()).hexdigest(), name
        common = read("rev-parse", "--path-format=absolute", "--git-common-dir")
        if common:
            return "local:" + hashlib.sha256(
                os.fsencode(os.path.normcase(common))
            ).hexdigest(), root.name
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return None, root.name
