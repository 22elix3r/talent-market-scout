"""One-click reviewer invitation entry, owner invite management, and supplied live sample routes."""

from __future__ import annotations

import html
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from scout.analysis.jd_compare import compare_draft_jd_to_brief
from scout.api.deps import (
    SESSION_COOKIE_NAME,
    AuthContext,
    get_app_db,
    get_app_settings,
    raise_api_error,
    require_auth,
    require_owner,
)
from scout.briefs.live_samples import list_live_samples, load_live_sample, page_brief_evidence
from scout.contracts.api import (
    ApiErrorResponse,
    CreateReviewerInviteRequest,
    CreateReviewerInviteResponse,
    DraftJDCompareRequest,
    DraftJDComparisonResponse,
    EvidencePageResponse,
    IntegrityCheckResult,
    LiveSampleDetailResponse,
    LiveSampleSummary,
    ReviewerInviteItem,
)
from scout.exports.json_export import render_brief_json
from scout.exports.markdown_export import render_brief_markdown
from scout.exports.pdf_export import render_brief_pdf
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import ReviewerInviteRow
from scout.storage.repositories import (
    RepositoryError,
    create_reviewer_invite,
    list_reviewer_invites,
    redeem_reviewer_invite,
    revoke_reviewer_invite,
)

router = APIRouter()


def _to_invite_item(row: ReviewerInviteRow, *, now: datetime | None = None) -> ReviewerInviteItem:
    ts = now or datetime.now(UTC)
    status: Literal["active", "expired", "revoked"]
    if row.revoked_at is not None:
        status = "revoked"
    elif row.expires_at <= ts:
        status = "expired"
    else:
        status = "active"
    remaining = (
        999_999
        if row.max_live_runs <= 0
        else max(0, row.max_live_runs - row.live_runs_used)
    )
    return ReviewerInviteItem(
        invite_id=row.id,
        label=row.label,
        status=status,
        max_live_runs=row.max_live_runs,
        live_runs_used=row.live_runs_used,
        remaining_live_runs=remaining,
        max_sessions=row.max_sessions,
        sessions_created=row.sessions_created,
        created_at_utc=row.created_at,
        expires_at_utc=row.expires_at,
        revoked_at_utc=row.revoked_at,
    )


def _invite_error_response(
    request: Request,
    *,
    status_code: int,
    error_code: str,
    message: str,
    recovery_action: str,
) -> Response:
    accept = (request.headers.get("accept") or "").lower()
    headers = {
        "Cache-Control": "no-store, private",
        "Referrer-Policy": "no-referrer",
    }
    wants_html = "text/html" in accept and "application/json" not in accept
    if wants_html:
        safe_title = html.escape(message)
        safe_recovery = html.escape(recovery_action)
        safe_badge = html.escape(
            "Invitation revoked"
            if error_code == "invite_revoked"
            else "Invitation expired"
            if error_code == "invite_expired"
            else "Reviewer access unavailable"
        )
        body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{safe_badge} · Talent Market Scout</title>
  <style>
    body {{ font-family: "IBM Plex Sans", system-ui, -apple-system, sans-serif; font-size: 16px; background: #f7f8fa; color: #111827; margin: 0; display: grid; place-items: center; min-height: 100vh; padding: 24px; }}
    main {{ max-width: 500px; width: 100%; background: #ffffff; border: 1px solid rgba(15,23,42,.08); border-radius: 16px; padding: 32px; box-shadow: 0 1px 2px rgba(15,23,42,.04); }}
    .brand {{ display: flex; align-items: center; gap: 10px; margin-bottom: 20px; font-size: 15px; font-weight: 500; color: #111827; }}
    .mark {{ width: 32px; height: 32px; border-radius: 8px; background: #2450a3; color: #ffffff; display: inline-flex; align-items: center; justify-content: center; font-family: ui-monospace, monospace; font-size: 13px; font-weight: 500; }}
    .badge {{ display: inline-block; margin-bottom: 10px; padding: 4px 10px; border-radius: 999px; background: #fdf2f2; color: #991b1b; border: 1px solid rgba(153,27,27,.2); font-size: 13px; font-weight: 500; }}
    h1 {{ margin: 0 0 10px; font-size: 20px; font-weight: 500; line-height: 1.3; }}
    p {{ margin: 0 0 20px; font-size: 15px; line-height: 1.6; color: #475467; }}
    a {{ display: inline-flex; align-items: center; height: 40px; padding: 0 16px; border-radius: 8px; background: #2450a3; color: #ffffff; text-decoration: none; font-size: 14px; font-weight: 500; }}
    a:hover {{ background: #1c3f82; }}
  </style>
</head>
<body>
  <main>
    <div class="brand"><span class="mark">TS</span><span>Talent Market Scout</span></div>
    <span class="badge">{safe_badge}</span>
    <h1>{safe_title}</h1>
    <p>{safe_recovery}</p>
    <a href="/">Owner sign-in</a>
  </main>
</body>
</html>"""
        return HTMLResponse(content=body, status_code=status_code, headers=headers)

    payload = ApiErrorResponse(
        error_code=error_code,
        message=message,
        recovery_action=recovery_action,
        correlation_id="invite",
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"), headers=headers)


@router.get("/r/{token}", include_in_schema=False)
async def enter_reviewer_invite(
    token: str,
    request: Request,
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Exchange a reviewer invite token for a scoped HTTP-only cookie and redirect to `/`."""
    if not settings.scout_reviewer_invites_enabled:
        return _invite_error_response(
            request,
            status_code=403,
            error_code="reviewer_invites_disabled",
            message="Hosted reviewer invitations are disabled on this server.",
            recovery_action="Ask the workspace owner to set SCOUT_REVIEWER_INVITES_ENABLED=true.",
        )

    existing_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    async with db.session() as session:
        try:
            _invite, _profile, sess_row, raw_session_token, _reused = await redeem_reviewer_invite(
                session,
                raw_token=token,
                existing_session_token=existing_cookie,
                session_ttl_hours=settings.scout_reviewer_session_ttl_hours,
            )
            await session.commit()
        except RepositoryError as exc:
            await session.rollback()
            return _invite_error_response(
                request,
                status_code=exc.status_code,
                error_code=exc.error_code,
                message=exc.message,
                recovery_action=exc.recovery_action,
            )

    now = datetime.now(UTC)
    max_age = max(60, int((sess_row.expires_at - now).total_seconds()))
    redirect = RedirectResponse(
        url="/",
        status_code=303,
        headers={
            "Cache-Control": "no-store, private",
            "Referrer-Policy": "no-referrer",
        },
    )
    redirect.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_session_token,
        httponly=True,
        samesite="lax",
        secure=settings.scout_cookie_secure,
        max_age=max_age,
        path="/",
    )
    return redirect


# ---------------------------------------------------------------------------
# Owner-only Reviewer Invitation Administration
# ---------------------------------------------------------------------------


@router.get(
    "/api/v1/owner/invites",
    response_model=list[ReviewerInviteItem],
    tags=["owner"],
)
async def owner_list_invites(
    _auth: AuthContext = Depends(require_owner),
    db: DatabaseManager = Depends(get_app_db),
) -> list[ReviewerInviteItem]:
    async with db.session() as session:
        rows = await list_reviewer_invites(session)
    now = datetime.now(UTC)
    return [_to_invite_item(r, now=now) for r in rows]


@router.post(
    "/api/v1/owner/invites",
    response_model=CreateReviewerInviteResponse,
    status_code=201,
    tags=["owner"],
)
async def owner_create_invite(
    body: CreateReviewerInviteRequest,
    auth: AuthContext = Depends(require_owner),
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> CreateReviewerInviteResponse:
    async with db.session() as session:
        row, raw_token = await create_reviewer_invite(
            session,
            created_by_profile_id=auth.profile.id,
            label=body.label,
            max_live_runs=body.max_live_runs,
            ttl_hours=body.ttl_hours,
            max_sessions=body.max_sessions,
        )
        await session.commit()
    invite_url = f"{settings.public_base_url_clean}/r/{raw_token}"
    return CreateReviewerInviteResponse(
        invite=_to_invite_item(row),
        invite_url=invite_url,
        reviewer_invites_enabled=settings.scout_reviewer_invites_enabled,
    )


@router.post(
    "/api/v1/owner/invites/{invite_id}/revoke",
    response_model=ReviewerInviteItem,
    tags=["owner"],
)
async def owner_revoke_invite(
    invite_id: str,
    auth: AuthContext = Depends(require_owner),
    db: DatabaseManager = Depends(get_app_db),
) -> ReviewerInviteItem:
    async with db.session() as session:
        try:
            row = await revoke_reviewer_invite(
                session,
                invite_id,
                revoked_by_profile_id=auth.profile.id,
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
    return _to_invite_item(row)


# ---------------------------------------------------------------------------
# Supplied Genuine Live Sample Briefs (Read-only for Authenticated Reviewers & Owner)
# ---------------------------------------------------------------------------


@router.get(
    "/api/v1/samples/live",
    response_model=list[LiveSampleSummary],
    tags=["samples"],
)
async def api_list_live_samples(
    _auth: AuthContext = Depends(require_auth),
    settings: Settings = Depends(get_app_settings),
) -> list[LiveSampleSummary]:
    """Return metadata summaries for supplied genuine live sample briefs."""
    return list_live_samples(settings.scout_samples_dir)


@router.get(
    "/api/v1/samples/live/{sample_id}",
    response_model=LiveSampleDetailResponse,
    tags=["samples"],
)
async def api_get_live_sample(
    sample_id: str,
    _auth: AuthContext = Depends(require_auth),
    settings: Settings = Depends(get_app_settings),
) -> LiveSampleDetailResponse:
    loaded = load_live_sample(settings.scout_samples_dir, sample_id)
    if loaded is None:
        raise_api_error(
            status_code=404,
            error_code="sample_not_found",
            message=f"Live sample '{sample_id}' was not found.",
        )
    req_data, qa_data, brief, integrity = loaded
    summaries = {s.sample_id: s.label for s in list_live_samples(settings.scout_samples_dir)}
    return LiveSampleDetailResponse(
        sample_id=sample_id,
        label=summaries.get(sample_id, sample_id),
        request=req_data,
        qa=qa_data,
        brief=brief,
        integrity=integrity,
    )


@router.get(
    "/api/v1/samples/live/{sample_id}/evidence",
    response_model=EvidencePageResponse,
    tags=["samples"],
)
async def api_get_live_sample_evidence(
    sample_id: str,
    fact_id: str | None = Query(default=None),
    status: Literal["all", "included", "excluded", "uncertain", "duplicate", "unprocessed"] = Query(
        default="all"
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _auth: AuthContext = Depends(require_auth),
    settings: Settings = Depends(get_app_settings),
) -> EvidencePageResponse:
    loaded = load_live_sample(settings.scout_samples_dir, sample_id)
    if loaded is None:
        raise_api_error(
            status_code=404,
            error_code="sample_not_found",
            message=f"Live sample '{sample_id}' was not found.",
        )
    _req, _qa, brief, _integrity = loaded
    paged = page_brief_evidence(
        run_id=brief.metadata.run_id,
        revision_number=brief.metadata.revision_number,
        brief=brief,
        fact_id=fact_id,
        status=status,
        offset=offset,
        limit=limit,
    )
    if paged is None:
        raise_api_error(
            status_code=404,
            error_code="fact_not_found",
            message=f"Evidence fact '{fact_id}' not found in live sample '{sample_id}'.",
        )
    return paged


@router.get(
    "/api/v1/samples/live/{sample_id}/integrity",
    response_model=IntegrityCheckResult,
    tags=["samples"],
)
async def api_get_live_sample_integrity(
    sample_id: str,
    _auth: AuthContext = Depends(require_auth),
    settings: Settings = Depends(get_app_settings),
) -> IntegrityCheckResult:
    loaded = load_live_sample(settings.scout_samples_dir, sample_id)
    if loaded is None:
        raise_api_error(
            status_code=404,
            error_code="sample_not_found",
            message=f"Live sample '{sample_id}' was not found.",
        )
    _req, _qa, _brief, integrity = loaded
    return integrity


@router.post(
    "/api/v1/samples/live/{sample_id}/compare-draft-jd",
    response_model=DraftJDComparisonResponse,
    tags=["samples"],
)
async def api_compare_live_sample_draft_jd(
    sample_id: str,
    body: DraftJDCompareRequest,
    _auth: AuthContext = Depends(require_auth),
    settings: Settings = Depends(get_app_settings),
) -> DraftJDComparisonResponse:
    loaded = load_live_sample(settings.scout_samples_dir, sample_id)
    if loaded is None:
        raise_api_error(
            status_code=404,
            error_code="sample_not_found",
            message=f"Live sample '{sample_id}' was not found.",
        )
    _req, _qa, brief, _integrity = loaded
    return compare_draft_jd_to_brief(brief, body)


@router.get("/api/v1/samples/live/{sample_id}/export", tags=["samples"])
async def api_export_live_sample(
    sample_id: str,
    format: Literal["json", "markdown", "pdf"] = Query(default="markdown"),
    _auth: AuthContext = Depends(require_auth),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    loaded = load_live_sample(settings.scout_samples_dir, sample_id)
    if loaded is None:
        raise_api_error(
            status_code=404,
            error_code="sample_not_found",
            message=f"Live sample '{sample_id}' was not found.",
        )
    _req, _qa, brief, integrity = loaded
    if not integrity.passed:
        raise_api_error(
            status_code=409,
            error_code="evidence_integrity_mismatch",
            message="Pre-export evidence integrity verification failed for this live sample.",
            details={"discrepancies": integrity.discrepancies},
        )
    filename_base = f"scout-live-sample-{sample_id}"
    if format == "json":
        return Response(
            content=render_brief_json(brief, audience="assessment_full"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename_base}.json"'},
        )
    if format == "markdown":
        return Response(
            content=render_brief_markdown(brief, audience="assessment_full"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename_base}.md"'},
        )
    return Response(
        content=render_brief_pdf(brief, audience="assessment_full"),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename_base}.pdf"'},
    )
