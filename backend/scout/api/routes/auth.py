"""Local owner initialization, Argon2id sign-in, session cookies and logout routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from scout.api.deps import (
    SESSION_COOKIE_NAME,
    AuthContext,
    get_app_db,
    get_app_settings,
    raise_api_error,
    require_auth,
)
from scout.contracts.api import AuthLoginRequest, AuthSetupRequest, AuthStatusResponse
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.repositories import (
    RepositoryError,
    authenticate_user,
    create_session,
    get_valid_session,
    has_owner,
    initialize_owner,
    revoke_session,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _set_session_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.scout_cookie_secure,
        max_age=settings.scout_session_ttl_hours * 3600,
        path="/",
    )


@router.get("/status", response_model=AuthStatusResponse)
async def auth_status(
    request: Request,
    db: DatabaseManager = Depends(get_app_db),
) -> AuthStatusResponse:
    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    async with db.session() as session:
        initialized = await has_owner(session)
        pair = await get_valid_session(session, raw_token) if raw_token else None
        await session.commit()
    if pair is None:
        return AuthStatusResponse(owner_initialized=initialized, authenticated=False)
    sess_row, prof_row = pair
    return AuthStatusResponse(
        owner_initialized=initialized,
        authenticated=True,
        profile_id=prof_row.id,
        username=prof_row.username,
        csrf_token=sess_row.csrf_token,
    )


@router.post("/setup", response_model=AuthStatusResponse, status_code=201)
async def auth_setup(
    body: AuthSetupRequest,
    response: Response,
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthStatusResponse:
    async with db.session() as session:
        try:
            profile = await initialize_owner(
                session,
                setup_code=body.setup_code,
                username=body.username,
                password=body.password,
            )
            sess_row, raw_token = await create_session(
                session, profile.id, ttl_hours=settings.scout_session_ttl_hours
            )
            await session.commit()
        except RepositoryError as exc:
            await session.rollback()
            raise_api_error(
                status_code=exc.status_code,
                error_code=exc.error_code,
                message=exc.message,
                recovery_action=exc.recovery_action,
            )
            raise  # unreachable
        except ValueError as exc:
            await session.rollback()
            raise_api_error(status_code=400, error_code="validation_error", message=str(exc))
            raise

    _set_session_cookie(response, raw_token, settings)
    return AuthStatusResponse(
        owner_initialized=True,
        authenticated=True,
        profile_id=profile.id,
        username=profile.username,
        csrf_token=sess_row.csrf_token,
    )


@router.post("/login", response_model=AuthStatusResponse)
async def auth_login(
    body: AuthLoginRequest,
    response: Response,
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthStatusResponse:
    async with db.session() as session:
        try:
            profile = await authenticate_user(session, body.username, body.password)
            sess_row, raw_token = await create_session(
                session, profile.id, ttl_hours=settings.scout_session_ttl_hours
            )
            await session.commit()
        except RepositoryError as exc:
            await session.rollback()
            raise_api_error(
                status_code=exc.status_code,
                error_code=exc.error_code,
                message=exc.message,
                recovery_action=exc.recovery_action,
            )
            raise

    _set_session_cookie(response, raw_token, settings)
    return AuthStatusResponse(
        owner_initialized=True,
        authenticated=True,
        profile_id=profile.id,
        username=profile.username,
        csrf_token=sess_row.csrf_token,
    )


@router.post("/logout")
async def auth_logout(
    response: Response,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> dict[str, bool]:
    async with db.session() as session:
        await revoke_session(session, auth.session.id, auth.profile.id)
        await session.commit()
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return {"logged_out": True}
