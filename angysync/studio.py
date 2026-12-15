"""Bounded host operations over immutable artifacts. No guest shell or repository execution."""

import csv
import io
import json
from pathlib import PurePosixPath
from typing import Literal

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import Response
from PIL import Image, ImageOps
from pydantic import Field

from .coordination import Relative
from .files import check_base, published
from .paths import key, portable
from .room import Body as Model
from .store import CHUNK_BYTES, Auth
from .versions import BASE, ID, computing, current, new_version, read_version, worker

router = APIRouter(prefix="/v1", tags=["Hosted files"])
MAX_TEXT = 256 * 1024
MAX_PIXELS = 16_000_000
MAX_ROWS = 20_000
MAX_OUTPUT = 8 * 1024**2
FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP", ".gif": "GIF"}
LABELS = {
    "format-json": "Format JSON",
    "csv-json": "Convert CSV to JSON",
    "normalize": "Normalize line endings",
    "thumbnail": "Make a thumbnail",
    "webp": "Convert to WebP",
}


class Save(Model):
    path: Relative
    base: BASE
    text: str = Field(max_length=MAX_TEXT)
    job: ID | None = None


class Transform(Model):
    source: ID
    operation: Literal["format-json", "csv-json", "normalize", "thumbnail", "webp"]
    path: Relative
    base: BASE = 0
    job: ID | None = None


def as_text(raw: bytes):
    try:
        if len(raw) > MAX_TEXT or b"\0" in raw:
            raise HTTPException(422, "Choose a UTF-8 text file up to 256 KiB.")
        return raw.decode("utf-8")
    except UnicodeError as exc:
        raise HTTPException(422, "This version is not UTF-8 text.") from exc


def encode(text: str):
    try:
        raw = text.encode("utf-8")
    except UnicodeError as exc:
        raise HTTPException(422, "Invalid Unicode text.") from exc
    as_text(raw)
    return raw


@router.get("/studio/files")
def browse(access: Auth, q: str = Query("", max_length=180), skip: int = Query(0, ge=0)):
    """Search the latest workspace paths. Keep file bodies out of the directory response."""
    with access.session() as s:
        rows = s.db.execute(
            """SELECT f.id,f.path,f.version,f.size,f.revision
               FROM active_files f WHERE f.room=? AND instr(f.path_key,?)
               AND NOT EXISTS (SELECT 1 FROM active_files n WHERE n.room=f.room
                   AND n.path_key=f.path_key AND n.version>f.version)
               ORDER BY f.path_key LIMIT 101 OFFSET ?""",
            (s.room, q.strip().casefold(), skip),
        ).fetchall()
        return {"files": list(map(dict, rows[:100])), "more": len(rows) > 100}


@router.get("/studio/version/{file_id}")
def metadata(file_id: ID, access: Auth):
    """Resolve a Flow event to an immutable version and its original GitHub source."""
    with access.session() as s:
        file = published(s, file_id)
        if not file:
            raise HTTPException(404, "Shared version not found")
        latest = current(s, file["path"])
        original = s.db.execute(
            """SELECT p.repo,p.head,f.version FROM file_sources p JOIN active_files f ON f.id=p.file_id
               WHERE f.room=? AND f.path_key=? AND f.version<=? AND p.head=?
               ORDER BY f.version DESC LIMIT 1""",
            (s.room, key(file["path"]), file["version"], file["revision"]),
        ).fetchone()
        return {
            "file": dict(file),
            "latest": dict(latest),
            "source": dict(original) if original else None,
        }


@router.get("/studio/text/{file_id}")
def open_text(file_id: ID, access: Auth):
    with access.session() as s:
        data, raw = read_version(s, file_id, MAX_TEXT)
        return {"file": dict(data), "text": as_text(raw)}


@router.post("/studio/save", status_code=201)
def save(body: Save, access: Auth):
    raw = encode(body.text)
    with access.session() as s:
        prior = current(s, body.path)
        revision = prior["revision"] if prior else None
    with new_version(
        access,
        body.path,
        body.base,
        raw,
        revision=revision,
        job=body.job,
        label="Saved in the workspace editor",
    ) as (_, version):
        return version


def safe_image(blob: bytes, filename: str):
    extension = PurePosixPath(filename).suffix.lower()
    try:
        with Image.open(io.BytesIO(blob), formats=list(set(FORMATS.values()))) as source:
            if source.format != FORMATS.get(extension):
                raise HTTPException(422, "File extension does not match the image.")
            if source.width * source.height > MAX_PIXELS or max(source.size) > 16384:
                raise HTTPException(
                    413, "Choose an image up to 16 megapixels and 16,384 pixels per side."
                )
            source.seek(0)
            source.load()
            return ImageOps.exif_transpose(source).convert("RGBA")
    except (ValueError, OSError, Image.DecompressionBombError, OverflowError, SyntaxError) as exc:
        raise HTTPException(422, "Choose a valid PNG, JPEG, WebP or GIF image.") from exc


class BoundedBuffer(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_OUTPUT:
            raise HTTPException(413, "Result exceeds the 8 MiB processing limit.")
        return super().write(data)


def render_image(image: Image.Image, operation: str):
    out = BoundedBuffer()
    image.info.clear()
    if operation == "thumbnail":
        image.thumbnail((640, 640), Image.Resampling.LANCZOS)
        image.save(out, "PNG")
    else:
        image.save(out, "WEBP", quality=88, method=3)
    return out.getvalue()


@router.get("/studio/preview/{file_id}", response_class=Response)
def preview(file_id: ID, access: Auth):
    """Re-encode as a small static PNG. Never embed active user content in the page."""
    with worker():
        with access.session() as s:
            item, blob = read_version(s, file_id, MAX_OUTPUT)
        with safe_image(blob, item["path"]) as image:
            return Response(render_image(image, "thumbnail"), media_type="image/png")


def reject_constant(value):
    raise ValueError("Not JSON")


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Formatting would drop repeated keys")
    return result


def transform_text(operation: str, blob: bytes):
    value = as_text(blob).removeprefix("\ufeff")
    if operation == "normalize":
        return value.replace("\r\n", "\n").replace("\r", "\n").encode()
    out = BoundedBuffer()
    try:
        if operation == "csv-json":
            rows = csv.reader(io.StringIO(value, newline=""), strict=True)
            headers = next(rows, [])
            if (
                not headers
                or len(headers) > 150
                or len(set(headers)) != len(headers)
                or any(not h.strip() or len(h) > 180 for h in headers)
            ):
                raise HTTPException(422, "CSV needs unique, non-empty column names.")
            out.write(b"[\n")
            for number, row in enumerate(rows):
                if number >= MAX_ROWS or len(row) != len(headers):
                    raise HTTPException(
                        422, "Check column counts. The CSV limit is 20,000 data rows."
                    )
                if number:
                    out.write(b",\n")
                out.write(
                    (
                        "  " + json.dumps(dict(zip(headers, row, strict=True)), ensure_ascii=False)
                    ).encode()
                )
            out.write(b"\n]\n")
        else:
            obj = json.loads(value, parse_constant=reject_constant, object_pairs_hook=unique_keys)
            encoder = json.JSONEncoder(indent=2, ensure_ascii=False, allow_nan=False)
            for part in encoder.iterencode(obj):
                out.write(part.encode("utf-8"))
            out.write(b"\n")
    except (csv.Error, ValueError, RecursionError, OverflowError) as exc:
        raise HTTPException(422, "Check the contents and encoding of the input file.") from exc
    return out.getvalue()


@router.post("/studio/process", status_code=201)
def process(body: Transform, access: Auth):
    image_op = body.operation in {"thumbnail", "webp"}
    with access.session() as s:
        if body.job:
            s.job(body.job)
        row, data = read_version(s, body.source, MAX_OUTPUT if image_op else MAX_TEXT)
        if key(row["path"]) == key(body.path):
            raise HTTPException(409, "Use a separate output path to keep the original.")
        check_base(s, key(body.path), body.base)
    expected = {
        "thumbnail": ".png",
        "webp": ".webp",
        "csv-json": ".json",
        "format-json": ".json",
    }.get(body.operation)
    if expected and not body.path.lower().endswith(expected):
        raise HTTPException(422, f"Output name must end in {expected}.")
    kind = "image" if image_op else "process"
    with computing(access, kind, LABELS[body.operation], job=body.job, file_id=body.source):
        if image_op:
            with safe_image(data, row["path"]) as image:
                result = render_image(image, body.operation)
        else:
            result = transform_text(body.operation, data)
        with new_version(
            access,
            body.path,
            body.base,
            result,
            job=body.job,
            kind="image" if image_op else "file",
            label="Saved processing output",
        ) as (_, version):
            return version


@router.post("/jobs/{job_id}/outputs", status_code=201)
def output(
    job_id: ID,
    name: str,
    request: Request,
    access: Auth,
    data: bytes = Body(media_type="application/octet-stream"),
):
    """Publish only an image in the caller's per-task output namespace."""
    if request.headers.get("content-type") != "application/octet-stream" or len(data) > CHUNK_BYTES:
        raise HTTPException(413, "Use a binary image up to 8 MiB.")
    try:
        path = portable(name)
    except ValueError as exc:
        raise HTTPException(422, "Invalid image name.") from exc
    if "/" in path or len(path) > 128 or PurePosixPath(path).suffix.lower() not in FORMATS:
        raise HTTPException(422, "Choose a single PNG, JPEG, GIF or WebP filename.")
    with access.session() as s:
        job = s.job(job_id)
        dest = f"outputs/task-{job['seq']}/{path}"
        check_base(s, key(dest), 0)
    with computing(access, "image", "Check generated image", job=job_id):
        with safe_image(data, path):
            pass
        with new_version(
            access, dest, 0, data, job=job_id, kind="image", label="Published generated image"
        ) as (_, version):
            return version
