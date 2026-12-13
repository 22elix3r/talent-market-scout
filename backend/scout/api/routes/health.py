"""Health, readiness, public mode disclosure and authenticated sanitized diagnostics routes."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select

from scout import (
    CALCULATOR_VERSION,
    GRAPH_VERSION,
    METHOD_VERSION,
    PRICING_VERSION,
    PROMPT_VERSION,
    SCHEMA_VERSION,
)
from scout.api.deps import (
    AuthContext,
    check_free_disk_mb,
    get_app_db,
    get_app_settings,
    require_auth,
)
from scout.contracts.api import DiagnosticsResponse
from scout.settings import MODEL_PRICING_TABLE, Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import JobQueueRow, RunRow, UsageLedgerRow, WorkerHeartbeatRow

router = APIRouter()


@router.get("/healthz", tags=["ops"])
async def healthz() -> dict[str, str]:
    """Process liveness probe (never touches DB or paid providers)."""
    return {"status": "ok"}


@router.get("/readyz", tags=["ops"])
async def readyz(
    response: Response,
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    """Readiness probe verifying DB, migrations, disk space and recent worker heartbeat."""
    db_ok, migration_head = await db.check_ready()
    free_mb = check_free_disk_mb(".")
    disk_ok = free_mb >= settings.scout_min_free_disk_mb

    worker_alive = False
    last_hb: str | None = None
    if db_ok:
        async with db.session() as session:
            hb_res = await session.execute(
                select(WorkerHeartbeatRow).order_by(WorkerHeartbeatRow.last_heartbeat_at.desc())
            )
            hb = hb_res.scalars().first()
            if hb is not None:
                last_hb = hb.last_heartbeat_at.isoformat()
                worker_alive = hb.last_heartbeat_at >= datetime.now(UTC) - timedelta(seconds=60)

    ready = db_ok and migration_head != "unmigrated" and disk_ok
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "degraded",
        "database_ready": db_ok,
        "migration_head": migration_head,
        "disk_ok": disk_ok,
        "free_disk_mb": free_mb,
        "worker_alive": worker_alive,
        "worker_last_heartbeat_utc": last_hb,
    }


@router.get("/api/v1/config", tags=["ops"])
async def public_config(
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    """Public mode & outbound-data transparency disclosure (zero secrets)."""
    worker_live_ready: bool | None = None
    worker_llm_ready: bool | None = None
    worker_provider_readiness: dict[str, bool] | None = None
    worker_default_live_provider: str | None = None
    worker_provider: str | None = None
    worker_model: str | None = None
    with contextlib.suppress(Exception):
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
                if "live_credentials_configured" in meta:
                    worker_live_ready = bool(meta["live_credentials_configured"])
                if "live_llm_credentials_configured" in meta:
                    worker_llm_ready = bool(meta["live_llm_credentials_configured"])
                if isinstance(meta.get("live_provider_readiness"), dict):
                    worker_provider_readiness = {
                        str(k): bool(v) for k, v in meta["live_provider_readiness"].items()
                    }
                if meta.get("live_default_provider"):
                    worker_default_live_provider = str(meta["live_default_provider"])
                if meta.get("live_llm_provider"):
                    worker_provider = str(meta["live_llm_provider"])
                if meta.get("live_model_id"):
                    worker_model = str(meta["live_model_id"])

    return {
        "default_mode": settings.scout_default_mode,
        "supported_markets": [
            {"code": "in", "name": "India", "default_currency": "INR"},
            {"code": "us", "name": "United States", "default_currency": "USD"},
            {"code": "gb", "name": "United Kingdom", "default_currency": "GBP"},
            {"code": "ca", "name": "Canada", "default_currency": "CAD"},
            {"code": "au", "name": "Australia", "default_currency": "AUD"},
        ],
        "versions": {
            "schema": SCHEMA_VERSION,
            "method": METHOD_VERSION,
            "graph": GRAPH_VERSION,
            "prompt": PROMPT_VERSION,
            "calculator": CALCULATOR_VERSION,
        },
        "retention": {
            "snippet_days": settings.scout_snippet_retention_days,
            "run_days": settings.scout_run_retention_days,
            "pause_hours": settings.scout_pause_expiry_hours,
        },
        "modes": settings.public_outbound_disclosure(
            worker_live_ready=worker_live_ready,
            worker_llm_ready=worker_llm_ready,
            worker_provider_readiness=worker_provider_readiness,
            worker_default_live_provider=worker_default_live_provider,
            worker_llm_provider=worker_provider,
            worker_model_id=worker_model,
        ),
    }


@router.get("/api/v1/diagnostics", response_model=DiagnosticsResponse, tags=["ops"])
async def get_diagnostics(
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> DiagnosticsResponse:
    """Authenticated local operator diagnostics without leaking secrets or raw prompts."""
    now = datetime.now(UTC)
    db_ok, migration_head = await db.check_ready()
    free_mb = check_free_disk_mb(".")

    async with db.session() as session:
        # Worker heartbeat
        hb = (
            (
                await session.execute(
                    select(WorkerHeartbeatRow).order_by(WorkerHeartbeatRow.last_heartbeat_at.desc())
                )
            )
            .scalars()
            .first()
        )
        worker_alive = bool(hb is not None and hb.last_heartbeat_at >= now - timedelta(seconds=60))
        worker_active = int(hb.active_jobs) if hb is not None else 0
        worker_last_hb = hb.last_heartbeat_at if hb is not None else None

        # Queue stats
        q_depth = int(
            (
                await session.execute(
                    select(func.count(JobQueueRow.id)).where(JobQueueRow.status == "queued")
                )
            ).scalar_one()
            or 0
        )
        oldest_q = (
            await session.execute(
                select(func.min(JobQueueRow.created_at)).where(JobQueueRow.status == "queued")
            )
        ).scalar_one()
        oldest_age = (now - oldest_q).total_seconds() if oldest_q is not None else None

        # Run counts scoped to profile
        total_runs = int(
            (
                await session.execute(
                    select(func.count(RunRow.id)).where(
                        RunRow.profile_id == auth.profile.id, RunRow.deleted_at.is_(None)
                    )
                )
            ).scalar_one()
            or 0
        )
        active_runs = int(
            (
                await session.execute(
                    select(func.count(RunRow.id)).where(
                        RunRow.profile_id == auth.profile.id,
                        RunRow.deleted_at.is_(None),
                        RunRow.status.in_(
                            ["queued", "running", "awaiting_answers", "awaiting_approval"]
                        ),
                    )
                )
            ).scalar_one()
            or 0
        )

        # Stage latency averages & retry/schema counts
        usage_rows = list(
            (
                await session.execute(
                    select(UsageLedgerRow).where(UsageLedgerRow.profile_id == auth.profile.id)
                )
            )
            .scalars()
            .all()
        )
        lat_sums: dict[str, list[int]] = {}
        retries_by_stage: dict[str, int] = {}
        schema_failures = 0
        total_in = 0
        total_out = 0
        total_provider_calls = 0
        total_model_calls = 0
        total_cost: float | None = 0.0

        for u in usage_rows:
            lat_sums.setdefault(u.stage, []).append(int(u.latency_ms))
            if u.retries_used:
                retries_by_stage[u.stage] = retries_by_stage.get(u.stage, 0) + int(u.retries_used)
            if u.schema_failed:
                schema_failures += 1
            total_in += int(u.input_tokens)
            total_out += int(u.output_tokens)
            total_provider_calls += int(u.provider_calls)
            total_model_calls += int(u.model_calls)
            if u.estimated_cost_usd is None:
                total_cost = None
            elif total_cost is not None:
                total_cost = round(total_cost + float(u.estimated_cost_usd), 6)

        stage_lat_avg = {
            stage: round(sum(vals) / len(vals), 1) for stage, vals in sorted(lat_sums.items())
        }

        # Aggregate duplicate/coverage rates across completed runs
        completed_runs = list(
            (
                await session.execute(
                    select(RunRow)
                    .where(
                        RunRow.profile_id == auth.profile.id,
                        RunRow.deleted_at.is_(None),
                        RunRow.relevant_count.is_not(None),
                    )
                    .limit(100)
                )
            )
            .scalars()
            .all()
        )
        avg_rel = (
            round(sum(int(r.relevant_count or 0) for r in completed_runs) / len(completed_runs), 1)
            if completed_runs
            else 0.0
        )

    pricing_meta: dict[str, object] = {
        "pricing_version": PRICING_VERSION,
        "currency": "USD",
        "models": {
            mid: {
                "input_per_million_usd": p.input_per_million_usd,
                "output_per_million_usd": p.output_per_million_usd,
                "effective_date": p.effective_date,
            }
            for mid, p in MODEL_PRICING_TABLE.items()
        },
    }

    hb_meta = hb.metadata_json if (hb is not None and isinstance(hb.metadata_json, dict)) else {}
    diag_provider_readiness = (
        {str(k): bool(v) for k, v in hb_meta["live_provider_readiness"].items()}
        if isinstance(hb_meta.get("live_provider_readiness"), dict)
        else None
    )

    return DiagnosticsResponse(
        generated_at_utc=now,
        database_ready=db_ok,
        migration_head=migration_head,
        worker_alive=worker_alive,
        worker_last_heartbeat_utc=worker_last_hb,
        worker_active_jobs=worker_active,
        queue_depth=q_depth,
        oldest_queued_seconds=round(oldest_age, 1) if oldest_age is not None else None,
        free_disk_mb=free_mb,
        total_runs=total_runs,
        active_runs=active_runs,
        stage_latency_ms_avg=stage_lat_avg,
        retry_counts=retries_by_stage,
        schema_failure_count=schema_failures,
        source_coverage_summary={
            "evaluated_runs": float(len(completed_runs)),
            "avg_relevant_postings": avg_rel,
        },
        usage_summary={
            "provider_calls": total_provider_calls,
            "model_calls": total_model_calls,
            "input_tokens": total_in,
            "output_tokens": total_out,
            "estimated_cost_usd": total_cost if total_cost is not None else "unknown",
        },
        pricing_metadata=pricing_meta,
        mode_config=settings.public_outbound_disclosure(
            worker_live_ready=(
                bool(hb_meta["live_credentials_configured"])
                if "live_credentials_configured" in hb_meta
                else None
            ),
            worker_llm_ready=(
                bool(hb_meta["live_llm_credentials_configured"])
                if "live_llm_credentials_configured" in hb_meta
                else None
            ),
            worker_provider_readiness=diag_provider_readiness,
            worker_default_live_provider=(
                str(hb_meta["live_default_provider"])
                if hb_meta.get("live_default_provider")
                else None
            ),
            worker_llm_provider=(
                str(hb_meta["live_llm_provider"]) if hb_meta.get("live_llm_provider") else None
            ),
            worker_model_id=(
                str(hb_meta["live_model_id"]) if hb_meta.get("live_model_id") else None
            ),
        ),
    )


@router.get("/api/v1/diagnostics/bundle", tags=["ops"])
async def download_redacted_diagnostic_bundle(
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Download a sanitized diagnostic bundle (strictly free of credentials, prompts or snippets)."""
    diag = await get_diagnostics(auth=auth, db=db, settings=settings)
    payload = diag.model_dump_json(indent=2)
    return Response(
        content=payload,
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="scout-diagnostics-redacted.json"',
            "Cache-Control": "no-store",
        },
    )
