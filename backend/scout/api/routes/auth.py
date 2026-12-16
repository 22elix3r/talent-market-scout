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
from scout.contracts.api import (
    AuthLoginRequest,
    AuthSetupRequest,
    AuthStatusResponse,
    ReviewerInviteBudgetSummary,
)
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import ProfileRow, ReviewerInviteRow
from scout.storage.repositories import (
    RepositoryError,
    authenticate_user,
    create_session,
    get_reviewer_invite_by_id,
    get_valid_session,
    has_owner,
    initialize_owner,
    revoke_session,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _build_auth_status(
    *,
    owner_initialized: bool,
    profile: ProfileRow,
    csrf_token: str,
    invite: ReviewerInviteRow | None = None,
) -> AuthStatusResponse:
    is_reviewer = profile.invite_id is not None and not profile.is_owner
    invite_summary: ReviewerInviteBudgetSummary | None = None
    if is_reviewer and invite is not None:
        remaining = (
            999_999
            if invite.max_live_runs <= 0
            else max(0, invite.max_live_runs - invite.live_runs_used)
        )
        invite_summary = ReviewerInviteBudgetSummary(
            invite_id=invite.id,
            label=invite.label,
            max_live_runs=invite.max_live_runs,
            live_runs_used=invite.live_runs_used,
            remaining_live_runs=remaining,
            expires_at_utc=invite.expires_at,
        )
    return AuthStatusResponse(
        owner_initialized=owner_initialized,
        authenticated=True,
        profile_id=profile.id,
        username=profile.username,
        csrf_token=csrf_token,
        role="reviewer" if is_reviewer else "owner",
        is_owner=bool(profile.is_owner and profile.invite_id is None),
        reviewer_invite=invite_summary,
    )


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
    settings: Settings = Depends(get_app_settings),
) -> AuthStatusResponse:
    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    async with db.session() as session:
        initialized = await has_owner(session)
        pair = (
            await get_valid_session(
                session,
                raw_token,
                allow_reviewer=settings.scout_reviewer_invites_enabled,
            )
            if raw_token
            else None
        )
        invite_row: ReviewerInviteRow | None = None
        if pair is not None and pair[1].invite_id is not None:
            invite_row = await get_reviewer_invite_by_id(session, pair[1].invite_id)
        await session.commit()
    if pair is None:
        return AuthStatusResponse(owner_initialized=initialized, authenticated=False)
    sess_row, prof_row = pair
    return _build_auth_status(
        owner_initialized=initialized,
        profile=prof_row,
        csrf_token=sess_row.csrf_token,
        invite=invite_row,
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
    return _build_auth_status(
        owner_initialized=True,
        profile=profile,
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
    return _build_auth_status(
        owner_initialized=True,
        profile=profile,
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
