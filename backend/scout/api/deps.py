"""FastAPI dependencies, session/CSRF authentication and structured error helpers."""

from __future__ import annotations

import shutil
import uuid
from dataclasses import dataclass
from typing import Any, NoReturn

from fastapi import Depends, HTTPException, Request

from scout.contracts.api import ApiErrorResponse
from scout.security import constant_time_equals
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import ProfileRow, SessionRow
from scout.storage.repositories import get_valid_session

SESSION_COOKIE_NAME = "scout_session"
CSRF_HEADER_NAME = "x-scout-csrf"


@dataclass
class AuthContext:
    """Authenticated local profile + active session."""

    session: SessionRow
    profile: ProfileRow


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_app_db(request: Request) -> DatabaseManager:
    db: DatabaseManager = request.app.state.db
    return db


def raise_api_error(
    *,
    status_code: int,
    error_code: str,
    message: str,
    recovery_action: str = "Review your input and try again.",
    details: dict[str, Any] | None = None,
) -> NoReturn:
    payload = ApiErrorResponse(
        error_code=error_code,
        message=message,
        recovery_action=recovery_action,
        correlation_id=uuid.uuid4().hex[:12],
        details=details,
    )
    raise HTTPException(status_code=status_code, detail=payload.model_dump(mode="json"))


async def require_auth(
    request: Request,
    db: DatabaseManager = Depends(get_app_db),
) -> AuthContext:
    """Verify HTTP-only session cookie and enforce CSRF header on state-changing requests."""
    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if not raw_token:
        raise_api_error(
            status_code=401,
            error_code="unauthenticated",
            message="Sign in is required to access Talent Market Scout.",
            recovery_action="Sign in with your local owner account.",
        )

    async with db.session() as db_sess:
        pair = await get_valid_session(db_sess, raw_token)
        if pair is None:
            raise_api_error(
                status_code=401,
                error_code="session_invalid_or_expired",
                message="Your session has expired or been revoked.",
                recovery_action="Sign in again to continue.",
            )
        sess_row, prof_row = pair
        await db_sess.commit()

    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        csrf_header = request.headers.get(CSRF_HEADER_NAME, "")
        if not csrf_header or not constant_time_equals(csrf_header, sess_row.csrf_token):
            raise_api_error(
                status_code=403,
                error_code="csrf_invalid",
                message="Missing or invalid CSRF protection token.",
                recovery_action="Refresh the page and try again.",
            )

    return AuthContext(session=sess_row, profile=prof_row)


def check_free_disk_mb(path: str = ".") -> float:
    usage = shutil.disk_usage(path)
    return round(usage.free / (1024 * 1024), 1)
