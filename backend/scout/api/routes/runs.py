"""Runs API: create, list (cursor-paged), detail, SSE events, resume, cancel, retry, duplicate, delete."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select

from scout.api.deps import (
    AuthContext,
    check_free_disk_mb,
    get_app_db,
    get_app_settings,
    raise_api_error,
    require_auth,
)
from scout.contracts.api import (
    CreateRunRequest,
    DuplicateRunRequest,
    RenameRunRequest,
    ResumeRunRequest,
    RetryRunRequest,
    RevisionSummary,
    RunDetailResponse,
    RunEventPayload,
    RunListResponse,
    RunSummaryResponse,
)
from scout.contracts.brief import MarketBrief
from scout.contracts.graph_io import ClarifyingQuestion, SearchPlan
from scout.contracts.provider import LiveJobsProviderId
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import (
    BriefRevisionRow,
    HumanCorrectionRow,
    RunRow,
    SourceObservationRow,
    WorkerHeartbeatRow,
)
from scout.storage.preferences import PreferenceStoreService
from scout.storage.repositories import (
    RepositoryError,
    create_run_and_enqueue,
    delete_run_completely,
    enqueue_resume,
    enqueue_retry,
    get_daily_live_spend_usd,
    get_run_for_profile,
    list_brief_revisions,
    list_run_events,
    list_runs_for_profile,
    request_cancel_run,
)

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


def _resolve_run_live_provider(run: RunRow) -> LiveJobsProviderId | None:
    """Resolve persisted live provider for a run (legacy live runs default to Adzuna)."""
    if run.mode != "live_research":
        return None
    raw = (run.constraints_json or {}).get("live_provider")
    if raw == "headcount_labs":
        return "headcount_labs"
    return "adzuna"


def _to_run_summary(run: RunRow) -> RunSummaryResponse:
    return RunSummaryResponse(
        run_id=run.id,
        parent_run_id=run.parent_run_id,
        title=run.title,
        request_text=run.request_text,
        effective_role=run.effective_role,
        normalized_location=run.normalized_location,
        country_code=run.country_code,
        mode=run.mode,  # type: ignore[arg-type]
        live_provider=_resolve_run_live_provider(run),
        status=run.status,  # type: ignore[arg-type]
        pinned=run.pinned,
        version=run.version,
        current_stage=run.current_stage,
        latest_revision_number=run.latest_revision_number,
        relevant_count=run.relevant_count,
        hiring_outlook=run.hiring_outlook,
        created_at_utc=run.created_at,
        updated_at_utc=run.updated_at,
        expires_at_utc=run.expires_at,
    )


async def _build_run_detail(
    db: DatabaseManager,
    run: RunRow,
) -> RunDetailResponse:
    async with db.session() as session:
        events = await list_run_events(session, run.id, after_seq=0, limit=250)
        revs = await list_brief_revisions(session, run.id)
        corr_counts_res = await session.execute(
            select(
                HumanCorrectionRow.target_revision_number,
                func.count(HumanCorrectionRow.id),
            )
            .where(HumanCorrectionRow.run_id == run.id)
            .group_by(HumanCorrectionRow.target_revision_number)
        )
        corr_map = {int(r[0]): int(r[1]) for r in corr_counts_res.all()}

    rev_summaries = [
        RevisionSummary(
            revision_number=r.revision_number,
            parent_revision_number=r.parent_revision_number,
            approval_status=r.approval_status,  # type: ignore[arg-type]
            approved_at_utc=r.approved_at,
            created_at_utc=r.created_at,
            correction_count=corr_map.get(r.revision_number, 0),
            diff_summary=list(r.diff_summary_json or []),
        )
        for r in revs
    ]

    latest_brief: MarketBrief | None = None
    if revs:
        latest_brief = MarketBrief.model_validate(revs[-1].brief_json)

    questions = [ClarifyingQuestion.model_validate(q) for q in (run.pending_questions_json or [])]
    proposed_plan = (
        SearchPlan.model_validate(run.proposed_plan_json)
        if run.proposed_plan_json is not None
        else None
    )

    return RunDetailResponse(
        run_id=run.id,
        parent_run_id=run.parent_run_id,
        title=run.title,
        request_text=run.request_text,
        constraints=dict(run.constraints_json or {}),
        mode=run.mode,  # type: ignore[arg-type]
        live_provider=_resolve_run_live_provider(run),
        status=run.status,  # type: ignore[arg-type]
        pinned=run.pinned,
        version=run.version,
        current_stage=run.current_stage,
        last_checkpoint_node=run.last_checkpoint_node,
        pending_interrupt_id=run.pending_interrupt_id,
        pending_interrupt_kind=run.pending_interrupt_kind,  # type: ignore[arg-type]
        pending_questions=questions,
        proposed_plan=proposed_plan,
        qa_history=list(run.qa_history_json or []),
        applied_preferences=dict(run.applied_preferences_json or {}),
        progress_events=[
            RunEventPayload(
                seq=e.seq,
                run_id=e.run_id,
                stage=e.stage,
                message=e.message,
                detail=dict(e.detail_json or {}),
                created_at_utc=e.created_at,
            )
            for e in events
        ],
        error_code=run.error_code,
        error_message=run.error_message,
        recovery_action=run.recovery_action,
        retry_cost_warning=run.retry_cost_warning,
        revisions=rev_summaries,
        latest_brief=latest_brief,
        usage=dict(run.usage_json or {}),
        created_at_utc=run.created_at,
        updated_at_utc=run.updated_at,
        expires_at_utc=run.expires_at,
    )


async def _validate_mode_and_admit(
    *,
    mode: str,
    live_provider: LiveJobsProviderId | None,
    live_disclosure_acknowledged: bool,
    profile_id: str,
    db: DatabaseManager,
    settings: Settings,
) -> None:
    """Enforce disk health, explicit live-mode gating and daily spend ceilings before admission."""
    free_mb = check_free_disk_mb(".")
    if free_mb < settings.scout_min_free_disk_mb:
        raise_api_error(
            status_code=503,
            error_code="low_disk_space",
            message=f"Insufficient local disk space ({free_mb:.0f} MB free; requires >= {settings.scout_min_free_disk_mb} MB).",
            recovery_action="Free local disk space or purge old runs/backups before starting a new run.",
        )

    if mode == "live_research":
        chosen_provider: LiveJobsProviderId = live_provider or settings.scout_default_live_provider
        provider_label = (
            "Headcount Labs Jobs API" if chosen_provider == "headcount_labs" else "Adzuna Jobs API"
        )
        required_provider_vars = (
            "HEADCOUNT_LABS_API_KEY"
            if chosen_provider == "headcount_labs"
            else "ADZUNA_APP_ID and ADZUNA_APP_KEY"
        )
        if not live_disclosure_acknowledged:
            raise_api_error(
                status_code=400,
                error_code="live_disclosure_required",
                message=(
                    f"Live Research sends approved search terms to {provider_label} and minimized "
                    "inputs to your configured LLM provider. Explicitly acknowledge live data "
                    "disclosure before running."
                ),
                recovery_action="Review and confirm the Live Research disclosure, or use Offline Demo mode.",
            )
        if not settings.scout_allow_live_research:
            raise_api_error(
                status_code=400,
                error_code="live_mode_disabled",
                message="Live Research mode is disabled in local settings (SCOUT_ALLOW_LIVE_RESEARCH=false).",
                recovery_action="Enable SCOUT_ALLOW_LIVE_RESEARCH=true with valid API keys in .env, or choose Offline Demo.",
            )
        llm_ok = settings.llm_credentials_configured
        provider_ok = settings.provider_credentials_configured(chosen_provider)
        worker_creds_ok = llm_ok and provider_ok
        if not worker_creds_ok:
            # In Docker Compose, provider keys live strictly in the worker container;
            # check the latest worker heartbeat readiness metadata without exposing secrets to API.
            async with db.session() as session:
                hb = (
                    (
                        await session.execute(
                            select(WorkerHeartbeatRow).order_by(
                                WorkerHeartbeatRow.last_heartbeat_at.desc()
                            )
                        )
                    )
                    .scalars()
                    .first()
                )
                if hb is not None and isinstance(hb.metadata_json, dict):
                    meta = hb.metadata_json
                    prov_map = meta.get("live_provider_readiness")
                    if isinstance(prov_map, dict):
                        hb_llm_ok = bool(
                            meta.get(
                                "live_llm_credentials_configured",
                                meta.get("live_credentials_configured"),
                            )
                        )
                        hb_prov_ok = bool(prov_map.get(chosen_provider, False))
                        worker_creds_ok = hb_llm_ok and hb_prov_ok
                    elif chosen_provider == "adzuna":
                        # Legacy heartbeat format only knew about Adzuna
                        worker_creds_ok = bool(meta.get("live_credentials_configured"))
        if not worker_creds_ok:
            raise_api_error(
                status_code=400,
                error_code="live_credentials_missing",
                message=(
                    f"Live Research via {provider_label} requires an LLM API key "
                    "(GEMINI_API_KEY, ANTHROPIC_API_KEY, OPENAI_API_KEY, or GROQ_API_KEY) "
                    f"plus {required_provider_vars} in the worker environment."
                ),
                recovery_action=(
                    f"Configure {required_provider_vars} and an LLM key in .env for the worker "
                    "(Scout will not switch providers automatically; Offline Demo remains available)."
                ),
            )
        async with db.session() as session:
            daily_spend = await get_daily_live_spend_usd(session, profile_id)
        if daily_spend >= settings.scout_max_daily_cost_usd:
            raise_api_error(
                status_code=429,
                error_code="daily_budget_exceeded",
                message=(
                    f"Daily Live Research spend ceiling reached "
                    f"(${daily_spend:.2f}/${settings.scout_max_daily_cost_usd:.2f})."
                ),
                recovery_action="Wait until tomorrow, increase SCOUT_MAX_DAILY_COST_USD, or use Offline Demo.",
            )


@router.post("", response_model=RunDetailResponse, status_code=202)
async def create_run(
    body: CreateRunRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> RunDetailResponse:
    resolved_live_provider: LiveJobsProviderId | None = (
        (body.live_provider or settings.scout_default_live_provider)
        if body.mode == "live_research"
        else None
    )
    await _validate_mode_and_admit(
        mode=body.mode,
        live_provider=resolved_live_provider,
        live_disclosure_acknowledged=body.live_disclosure_acknowledged,
        profile_id=auth.profile.id,
        db=db,
        settings=settings,
    )

    pref_service = PreferenceStoreService(db.store)
    saved_prefs = await pref_service.get_preferences(auth.profile.id)
    applied_prefs: dict[str, Any] = {}
    if body.currency is None and saved_prefs.remember_currency and saved_prefs.default_currency:
        applied_prefs["currency"] = saved_prefs.default_currency
    if (
        body.lookback_days is None
        and saved_prefs.remember_lookback_days
        and saved_prefs.default_lookback_days
    ):
        applied_prefs["lookback_days"] = saved_prefs.default_lookback_days
    if (
        body.review_plan_before_search is None
        and saved_prefs.remember_review_plan
        and saved_prefs.review_plan_before_search is not None
    ):
        applied_prefs["review_plan_before_search"] = saved_prefs.review_plan_before_search

    constraints: dict[str, Any] = {
        "role": body.role,
        "location": body.location,
        "market_country": body.market_country,
        "seniority": body.seniority,
        "work_mode": body.work_mode,
        "currency": body.currency,
        "lookback_days": body.lookback_days,
        "include_keywords": list(body.include_keywords),
        "exclude_keywords": list(body.exclude_keywords),
        "review_plan_before_search": body.review_plan_before_search,
    }
    if resolved_live_provider is not None:
        constraints["live_provider"] = resolved_live_provider

    effective_request_text = body.request_text or f"{body.role} — {body.location}"
    effective_title = (
        body.title
        or (f"{body.role} — {body.location}" if body.role and body.location else effective_request_text)
    )

    async with db.session() as session:
        try:
            run, _replayed = await create_run_and_enqueue(
                session,
                profile_id=auth.profile.id,
                request_text=effective_request_text,
                constraints=constraints,
                mode=body.mode,
                applied_preferences=applied_prefs,
                settings=settings,
                title=effective_title,
                idempotency_key=body.idempotency_key,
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

    return await _build_run_detail(db, run)


@router.get("", response_model=RunListResponse)
async def list_runs(
    q: str | None = Query(default=None, max_length=120),
    status: str | None = Query(default=None),
    mode: str | None = Query(default=None),
    country: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None),
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> RunListResponse:
    async with db.session() as session:
        try:
            rows, next_cursor, total = await list_runs_for_profile(
                session,
                profile_id=auth.profile.id,
                query_text=q,
                status_filter=status,
                mode_filter=mode,
                country_filter=country,
                date_from=date_from,
                date_to=date_to,
                limit=limit,
                cursor=cursor,
            )
        except RepositoryError as exc:
            raise_api_error(
                status_code=exc.status_code, error_code=exc.error_code, message=exc.message
            )
            raise

    return RunListResponse(
        items=[_to_run_summary(r) for r in rows],
        next_cursor=next_cursor,
        total_matching=total,
    )


@router.get("/{run_id}", response_model=RunDetailResponse)
async def get_run(
    run_id: str,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> RunDetailResponse:
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
    if run is None:
        raise_api_error(
            status_code=404,
            error_code="run_not_found",
            message="Research run not found.",
            recovery_action="Return to the research library to select an existing run.",
        )
        raise AssertionError
    return await _build_run_detail(db, run)


@router.get("/{run_id}/events/poll", response_model=list[RunEventPayload])
async def poll_run_events(
    run_id: str,
    after_seq: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> list[RunEventPayload]:
    """Polling fallback returning durable events strictly after `after_seq`."""
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
        events = await list_run_events(session, run_id, after_seq=after_seq, limit=200)
    return [
        RunEventPayload(
            seq=e.seq,
            run_id=e.run_id,
            stage=e.stage,
            message=e.message,
            detail=dict(e.detail_json or {}),
            created_at_utc=e.created_at,
        )
        for e in events
    ]


@router.get("/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> StreamingResponse:
    """Server-Sent Events stream of durable stage progress resuming cleanly by sequence number."""
    last_event_hdr = request.headers.get("last-event-id")
    start_seq = after_seq
    if last_event_hdr and last_event_hdr.isdigit():
        start_seq = max(start_seq, int(last_event_hdr))

    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
    if run is None:
        raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")

    terminal_or_paused = {
        "awaiting_answers",
        "awaiting_approval",
        "completed",
        "partial",
        "insufficient_evidence",
        "retryable_error",
        "failed",
        "cancelled",
        "expired",
    }

    async def event_generator() -> AsyncIterator[str]:
        cursor_seq = start_seq
        idle_ticks = 0
        while True:
            if await request.is_disconnected():
                break
            async with db.session() as session:
                current_run = await get_run_for_profile(session, auth.profile.id, run_id)
                if current_run is None:
                    break
                new_events = await list_run_events(session, run_id, after_seq=cursor_seq, limit=100)
                status_now = current_run.status
                version_now = current_run.version

            for ev in new_events:
                cursor_seq = ev.seq
                data = json.dumps(
                    {
                        "seq": ev.seq,
                        "run_id": ev.run_id,
                        "stage": ev.stage,
                        "message": ev.message,
                        "detail": ev.detail_json or {},
                        "created_at_utc": ev.created_at.isoformat(),
                    }
                )
                yield f"id: {ev.seq}\nevent: stage\ndata: {data}\n\n"
                idle_ticks = 0

            if status_now in terminal_or_paused:
                done_payload = json.dumps(
                    {"run_id": run_id, "status": status_now, "version": version_now}
                )
                yield f"event: status\ndata: {done_payload}\n\n"
                break

            idle_ticks += 1
            if idle_ticks % 10 == 0:
                yield ": keepalive\n\n"
            if idle_ticks >= 240:
                break
            await asyncio.sleep(0.35)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{run_id}/resume", response_model=RunDetailResponse, status_code=202)
async def resume_run(
    run_id: str,
    body: ResumeRunRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> RunDetailResponse:
    if body.answers is None and body.plan_edit is None:
        raise_api_error(
            status_code=400,
            error_code="missing_resume_payload",
            message="Resume requires either clarification answers or a plan review decision.",
        )

    payload: dict[str, Any] = {}
    if body.answers is not None:
        payload["answers"] = body.answers
    if body.plan_edit is not None:
        payload["plan_edit"] = body.plan_edit.model_dump(mode="json")

    async with db.session() as session:
        try:
            run, _replayed = await enqueue_resume(
                session,
                profile_id=auth.profile.id,
                run_id=run_id,
                expected_version=body.expected_version,
                interrupt_id=body.interrupt_id,
                payload=payload,
                settings=settings,
                idempotency_key=body.idempotency_key,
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

    return await _build_run_detail(db, run)


@router.post("/{run_id}/cancel", response_model=RunDetailResponse)
async def cancel_run(
    run_id: str,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> RunDetailResponse:
    async with db.session() as session:
        try:
            run = await request_cancel_run(session, auth.profile.id, run_id)
            await session.commit()
        except RepositoryError as exc:
            await session.rollback()
            raise_api_error(
                status_code=exc.status_code, error_code=exc.error_code, message=exc.message
            )
            raise
    return await _build_run_detail(db, run)


@router.post("/{run_id}/retry", response_model=RunDetailResponse, status_code=202)
async def retry_run(
    run_id: str,
    body: RetryRunRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> RunDetailResponse:
    async with db.session() as session:
        try:
            run, _replayed = await enqueue_retry(
                session,
                profile_id=auth.profile.id,
                run_id=run_id,
                expected_version=body.expected_version,
                acknowledge_additional_cost=body.acknowledge_additional_cost,
                settings=settings,
                idempotency_key=body.idempotency_key,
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
    return await _build_run_detail(db, run)


@router.post("/{run_id}/duplicate", response_model=RunDetailResponse, status_code=202)
async def duplicate_run(
    run_id: str,
    body: DuplicateRunRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> RunDetailResponse:
    """Duplicate a prior run into a brand-new thread linked via parent_run_id."""
    async with db.session() as session:
        parent = await get_run_for_profile(session, auth.profile.id, run_id)
    if parent is None:
        raise_api_error(
            status_code=404, error_code="run_not_found", message="Parent run not found."
        )
        raise AssertionError

    new_mode = body.mode or parent.mode
    parent_c = dict(parent.constraints_json or {})
    parent_live_provider = _resolve_run_live_provider(parent)
    new_live_provider: LiveJobsProviderId | None = (
        (body.live_provider or parent_live_provider or settings.scout_default_live_provider)
        if new_mode == "live_research"
        else None
    )
    await _validate_mode_and_admit(
        mode=new_mode,
        live_provider=new_live_provider,
        live_disclosure_acknowledged=body.live_disclosure_acknowledged,
        profile_id=auth.profile.id,
        db=db,
        settings=settings,
    )

    new_role = body.role if body.role is not None else parent_c.get("role")
    new_location = body.location if body.location is not None else parent_c.get("location")
    merged_constraints: dict[str, Any] = {
        "role": new_role,
        "location": new_location,
        "market_country": (
            body.market_country
            if body.market_country is not None
            else parent_c.get("market_country")
        ),
        "seniority": body.seniority
        if body.seniority is not None
        else parent_c.get("seniority", "any"),
        "work_mode": body.work_mode
        if body.work_mode is not None
        else parent_c.get("work_mode", "any"),
        "currency": body.currency if body.currency is not None else parent_c.get("currency"),
        "lookback_days": (
            body.lookback_days if body.lookback_days is not None else parent_c.get("lookback_days")
        ),
        "include_keywords": (
            list(body.include_keywords)
            if body.include_keywords is not None
            else list(parent_c.get("include_keywords") or [])
        ),
        "exclude_keywords": (
            list(body.exclude_keywords)
            if body.exclude_keywords is not None
            else list(parent_c.get("exclude_keywords") or [])
        ),
        "review_plan_before_search": (
            body.review_plan_before_search
            if body.review_plan_before_search is not None
            else parent_c.get("review_plan_before_search")
        ),
    }
    if new_live_provider is not None:
        merged_constraints["live_provider"] = new_live_provider

    dup_request_text = (
        body.request_text
        or (f"{new_role} — {new_location}" if new_role and new_location else parent.request_text)
    )

    async with db.session() as session:
        try:
            run, _replayed = await create_run_and_enqueue(
                session,
                profile_id=auth.profile.id,
                request_text=dup_request_text,
                constraints=merged_constraints,
                mode=new_mode,
                applied_preferences=dict(parent.applied_preferences_json or {}),
                settings=settings,
                title=f"{(dup_request_text or parent.title)[:120]} (copy)",
                parent_run_id=parent.id,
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
    return await _build_run_detail(db, run)


@router.patch("/{run_id}", response_model=RunSummaryResponse)
async def update_run_metadata(
    run_id: str,
    body: RenameRunRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> RunSummaryResponse:
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
            raise AssertionError
        if body.title is not None:
            run.title = body.title.strip()
        if body.pinned is not None:
            run.pinned = body.pinned
        await session.commit()
        return _to_run_summary(run)


@router.get("/{run_id}/delete-preview")
async def preview_delete_run(
    run_id: str,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> dict[str, Any]:
    """Show exactly what will be removed before the user confirms run deletion."""
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
            raise AssertionError
        obs_count = int(
            (
                await session.execute(
                    select(func.count(SourceObservationRow.id)).where(
                        SourceObservationRow.run_id == run_id
                    )
                )
            ).scalar_one()
            or 0
        )
        rev_count = int(
            (
                await session.execute(
                    select(func.count(BriefRevisionRow.id)).where(BriefRevisionRow.run_id == run_id)
                )
            ).scalar_one()
            or 0
        )
    return {
        "run_id": run_id,
        "title": run.title,
        "observations_to_remove": obs_count,
        "revisions_to_remove": rev_count,
        "checkpoints_to_purge": True,
        "note": "Downloaded JSON, Markdown or PDF files already saved on disk remain under your control.",
    }


@router.delete("/{run_id}")
async def delete_run(
    run_id: str,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> dict[str, Any]:
    async with db.session() as session:
        try:
            stats = await delete_run_completely(session, auth.profile.id, run_id)
            await session.commit()
        except RepositoryError as exc:
            await session.rollback()
            raise_api_error(
                status_code=exc.status_code, error_code=exc.error_code, message=exc.message
            )
            raise
    return {"deleted": True, "run_id": run_id, **stats}
