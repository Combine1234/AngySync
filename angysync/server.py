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
    assignments,
    community,
    continuity,
    coordination,
    exchanges,
    files,
    flow,
    google_auth,
    pairing,
    projects,
    repository,
    room,
    studio,
    trash,
    workspace_trash,
)
from .google_identity import GoogleKeys, configuration
from .store import CHUNK_BYTES, DEFAULT_QUOTA, Store

WEB_ROOT = Path(__file__).with_name("web")


def create_app(data_dir: Path, admin_key: str, quota: int = DEFAULT_QUOTA) -> FastAPI:
    app = FastAPI(
        lifespan=workspace_trash.lifespan,
        title="AngySync",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        description="Coordinate coding agents, exchange plans and share selected files.",
    )
    app.state.store = Store(data_dir, admin_key, quota)
    app.state.google_keys = GoogleKeys()
    app.state.dashboard = (WEB_ROOT / "index.html").is_file()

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
        if (
            app.state.dashboard
            and request.url.path in ("/", "/index.html", "/google-button.html")
            and configuration(request)
        ):
            response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
            if request.url.path == "/google-button.html":
                # Keep Google's SDK and its popup permissions off the main workspace document.
                response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                response.headers["Content-Security-Policy"] = (
                    "default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'; "
                    "script-src 'self' https://accounts.google.com/gsi/client; "
                    # GIS generates sizing rules and style attributes inside this frame.
                    "style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style; "
                    "connect-src https://accounts.google.com/gsi/; "
                    "frame-src https://accounts.google.com/gsi/; img-src 'self' data:"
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
    app.include_router(google_auth.router)
    app.include_router(coordination.router)
    app.include_router(assignments.router)
    app.include_router(exchanges.router)
    app.include_router(pairing.router)
    app.include_router(files.router)
    flow.install(app)
    continuity.install(app)
    app.include_router(studio.router)
    repository.install(app)
    community.install(app)
    app.include_router(trash.router)
    if app.state.dashboard:
        app.mount("/", StaticFiles(directory=WEB_ROOT, html=True), name="dashboard")
    else:

        @app.get("/", include_in_schema=False)
        def service_info():
            return {
                "service": "AngySync",
                "mode": "core",
                "health": "/health",
                "api": "/openapi.json",
            }

    return app
