"""FastAPI application factory with Host/Origin/CSP guards, structured errors & static UI."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from scout import __version__
from scout.api.routes import auth, health, preferences, reviewer, revisions, runs
from scout.contracts.api import ApiErrorResponse
from scout.security import build_csp_header, redact_secrets
from scout.settings import Settings, get_settings
from scout.storage.database import DatabaseManager

log = structlog.get_logger(__name__)


def create_app(
    settings: Settings | None = None,
    db: DatabaseManager | None = None,
) -> FastAPI:
    """Create the local FastAPI application serving REST endpoints + static Next.js build."""
    cfg = settings or get_settings()
    database = db or DatabaseManager(settings=cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = cfg
        app.state.db = database
        await database.start_langgraph_backends()
        try:
            yield
        finally:
            if db is None:
                await database.close()

    app = FastAPI(
        title="Talent Market Scout Local API",
        version=__version__,
        description=(
            "Same-origin local REST API for Talent Market Scout — human-in-the-loop "
            "LangGraph research workspace."
        ),
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.db = database

    # Security middleware: Host validation, same-origin enforcement, restrictive CSP
    @app.middleware("http")
    async def security_headers_and_origin_guard(request: Request, call_next: Any) -> Response:
        host_header = (request.headers.get("host") or "").split(":")[0].strip().lower()
        allowed_hosts = cfg.effective_allowed_hosts
        if host_header and host_header not in allowed_hosts:
            err = ApiErrorResponse(
                error_code="invalid_host",
                message="Request targeted an unapproved hostname.",
                recovery_action=f"Access Talent Market Scout via {cfg.public_base_url_clean}.",
                correlation_id=uuid.uuid4().hex[:12],
            )
            return JSONResponse(status_code=400, content=err.model_dump(mode="json"))

        # Disable cross-origin API access strictly on state-changing requests
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin:
                parsed = urlparse(origin)
                origin_host = (parsed.hostname or "").lower()
                if origin_host not in allowed_hosts:
                    err = ApiErrorResponse(
                        error_code="cross_origin_forbidden",
                        message="Cross-origin write requests are disabled.",
                        recovery_action=f"Use the workspace at {cfg.public_base_url_clean}.",
                        correlation_id=uuid.uuid4().hex[:12],
                    )
                    return JSONResponse(status_code=403, content=err.model_dump(mode="json"))

        response: Response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", build_csp_header())
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if cfg.scout_cookie_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    # Structured exception handlers (never leak credentials or raw tracebacks)
    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict) and "error_code" in exc.detail:
            return JSONResponse(status_code=exc.status_code, content=exc.detail)
        err = ApiErrorResponse(
            error_code=f"http_{exc.status_code}",
            message=str(exc.detail),
            recovery_action="Check the request and try again.",
            correlation_id=uuid.uuid4().hex[:12],
        )
        return JSONResponse(status_code=exc.status_code, content=err.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        err = ApiErrorResponse(
            error_code="request_validation_error",
            message="One or more request fields failed validation.",
            recovery_action="Review highlighted fields and submit again.",
            correlation_id=uuid.uuid4().hex[:12],
            details={"errors": exc.errors()},
        )
        return JSONResponse(status_code=422, content=err.model_dump(mode="json"))

    @app.exception_handler(Exception)
    async def generic_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        secrets = [
            cfg.gemini_api_key.get_secret_value(),
            cfg.google_api_key.get_secret_value(),
            cfg.anthropic_api_key.get_secret_value(),
            cfg.openai_api_key.get_secret_value(),
            cfg.groq_api_key.get_secret_value(),
            cfg.adzuna_app_id.get_secret_value(),
            cfg.adzuna_app_key.get_secret_value(),
            cfg.headcount_labs_api_key.get_secret_value(),
            cfg.scout_secret_key.get_secret_value(),
        ]
        correlation_id = uuid.uuid4().hex[:12]
        log.exception(
            "api_unhandled_exception",
            correlation_id=correlation_id,
            error_type=type(exc).__name__,
            error=redact_secrets(str(exc), extra_secrets=secrets)[:400],
        )
        err = ApiErrorResponse(
            error_code="internal_error",
            message="An internal server error occurred. Please retry or check server diagnostics.",
            recovery_action="Check local diagnostics and retry.",
            correlation_id=correlation_id,
        )
        return JSONResponse(status_code=500, content=err.model_dump(mode="json"))

    # Register API and ops routes FIRST before mounting static Next.js assets
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(reviewer.router)
    app.include_router(runs.router)
    app.include_router(revisions.router)
    app.include_router(preferences.router)

    static_dir: Path = cfg.scout_static_dir
    if static_dir.exists() and (static_dir / "index.html").exists():
        resolved_static = static_dir.resolve()
        index_html = resolved_static / "index.html"
        assets_dir = resolved_static / "_next"
        if assets_dir.exists():
            app.mount("/_next", StaticFiles(directory=str(assets_dir)), name="next_assets")

        @app.get("/", include_in_schema=False)
        def serve_spa_root() -> FileResponse:
            return FileResponse(index_html)

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_fallback(full_path: str) -> Response:
            if full_path.startswith(("api/", "healthz", "readyz", "r/")):
                return JSONResponse(status_code=404, content={"error_code": "not_found"})
            candidate = (resolved_static / full_path).resolve()
            try:
                candidate.relative_to(resolved_static)
            except ValueError:
                return JSONResponse(status_code=403, content={"error_code": "forbidden"})
            if candidate.is_file():
                return FileResponse(candidate)
            clean_path = full_path.strip("/")
            if clean_path:
                html_candidate = (resolved_static / f"{clean_path}.html").resolve()
                try:
                    html_candidate.relative_to(resolved_static)
                except ValueError:
                    return JSONResponse(status_code=403, content={"error_code": "forbidden"})
                if html_candidate.is_file():
                    return FileResponse(html_candidate)
            return FileResponse(index_html)

    return app


# Typed alias to avoid unused import warning
from typing import Any  # noqa: E402
