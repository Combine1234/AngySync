"""AngySync HTTP entry point. A data directory belongs to one running provider."""

import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import (
    __version__,
    accounts,
    community,
    coordination,
    exchanges,
    files,
    flow,
    pairing,
    projects,
    repository,
    room,
    studio,
    trash,
)
from .store import CHUNK_BYTES, DEFAULT_QUOTA, Store


def create_app(data_dir: Path, admin_key: str, quota: int = DEFAULT_QUOTA) -> FastAPI:
    app = FastAPI(
        title="AngySync",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        description="Coordinate coding agents, exchange plans and share selected files.",
    )
    app.state.store = Store(data_dir, admin_key, quota)

    @app.middleware("http")
    async def boundaries(request: Request, call_next):
        if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            # Bound memory ahead of JSON parsing. Streamed unknown-length bodies are unsupported.
            size = request.headers.get("content-length", "0")
            # JSON editor submissions may include escaped multi-byte text.
            limit = (
                CHUNK_BYTES
                if request.method == "PATCH"
                or (
                    re.fullmatch(r"/v1/jobs/[0-9a-f]{24}/outputs", request.url.path)
                    and request.headers.get("content-type") == "application/octet-stream"
                )
                else 2 * 1024 * 1024
                if request.url.path == "/v1/studio/save"
                else 64 * 1024
            )
            if "transfer-encoding" in request.headers or not size.isdecimal() or len(size) > 10:
                return JSONResponse({"detail": "A fixed content length is required"}, 411)
            if int(size) > limit:
                return JSONResponse({"detail": "Request too large"}, 413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, exc: RequestValidationError):
        # Do not echo submitted tokens, raw user data or the rejected request body.
        issue = exc.errors()[0]
        field = ".".join(map(str, issue["loc"][:3]))
        return JSONResponse({"detail": f"{field}: {issue['msg']}"}, 422)

    @app.get("/health")
    def health():
        health = {"status": "ok", "version": __version__}
        if hasattr(app.state, "instance"):
            health["instance"] = app.state.instance
        return health

    app.include_router(room.router)
    app.include_router(projects.router)
    app.include_router(accounts.router)
    app.include_router(coordination.router)
    app.include_router(exchanges.router)
    app.include_router(pairing.router)
    app.include_router(files.router)
    flow.install(app)
    app.include_router(studio.router)
    repository.install(app)
    community.install(app)
    app.include_router(trash.router)
    app.mount(
        "/", StaticFiles(directory=Path(__file__).parent / "web", html=True), name="dashboard"
    )
    return app
