"""Only a user-initiated action transfers file contents."""

import hashlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

import httpx

from .client import Client, Problem, decode, home, safe_id
from .paths import portable


def put(
    client: Client,
    source: Path,
    name: str,
    base: int,
    revision: str | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    file = source.resolve(strict=True)
    if not file.is_file() or file.is_relative_to(home()) or ".git" in file.parts:
        raise Problem("Select a regular file outside credential and Git metadata directories.")
    size = file.stat().st_size
    with file.open("rb") as reader:
        sha = hashlib.file_digest(reader, "sha256").hexdigest()
        upload = client.post(
            "/uploads", path=portable(name), base=base, size=size, sha256=sha, revision=revision
        )
        url = "/uploads/" + safe_id(upload["id"])
        offset = upload["offset"]
        reader.seek(offset)
        while offset < size:
            part = reader.read(min(upload["chunk_bytes"], 8 * 1024 * 1024, size - offset))
            if not part:
                raise Problem("File changed during upload. Cancel the unfinished upload and retry.")
            response = client.request(
                "PATCH",
                url,
                content=part,
                headers={"Content-Type": "application/octet-stream", "Upload-Offset": str(offset)},
            )
            if response["offset"] != offset + len(part):
                raise Problem("Unexpected offset. Retry to resume the upload.")
            offset = response["offset"]
            if progress:
                progress(offset, size)
    return client.request("POST", url + "/complete", timeout=600)


def fetch(client: Client, version_id: str, destination: Path) -> str:
    """Stream to a sibling temp file, verify and install without overwriting local work."""
    if destination.exists() or destination.is_symlink():
        raise Problem("Destination exists. Choose a new filename to protect local edits.")
    if destination.resolve().is_relative_to(home()) or ".git" in destination.resolve().parts:
        raise Problem("Choose a location outside Git and AngySync configuration directories.")
    url = "/v1/files/" + safe_id(version_id)
    sha = hashlib.sha256()
    fd, name = tempfile.mkstemp(dir=destination.parent, suffix=".part")
    try:
        with (
            os.fdopen(fd, "wb") as file,
            client.http.stream("GET", url, headers=client.headers) as response,
        ):
            if not response.is_success:
                decode(response)
            for block in response.iter_bytes(1024 * 1024):
                sha.update(block)
                file.write(block)
            if response.headers.get("X-SHA256") != sha.hexdigest():
                raise Problem("Checksum mismatch. Download discarded.")
        os.link(name, destination)
        return sha.hexdigest()
    except httpx.HTTPError as exc:
        raise Problem("Download interrupted. No local file was replaced.") from exc
    finally:
        Path(name).unlink(missing_ok=True)
