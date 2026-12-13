"""Durable PostgreSQL queue worker with SKIP LOCKED claims, advisory locks & crash recovery."""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from langgraph.types import Command
from sqlalchemy import update

from scout import PROMPT_VERSION
from scout.contracts.brief import MarketBrief
from scout.contracts.provider import NormalizedPosting
from scout.graph.builder import build_scout_graph, make_initial_state
from scout.graph.state import GraphRuntimeDeps
from scout.providers.adzuna import AdzunaJobsProvider
from scout.providers.base import JobsProvider
from scout.providers.fixtures import FixtureJobsProvider
from scout.providers.headcount_labs import HeadcountLabsJobsProvider
from scout.providers.llm import build_model_client
from scout.security import redact_secrets
from scout.settings import Settings, get_settings
from scout.storage.database import DatabaseManager
from scout.storage.models import AuditEventRow, JobQueueRow, RunCommandRow, RunRow
from scout.storage.preferences import PreferenceStoreService
from scout.storage.repositories import (
    append_run_event,
    claim_next_job,
    get_daily_live_spend_usd,
    get_recorded_search_attempt,
    purge_expired_data,
    reclaim_expired_leases,
    record_search_attempt,
    record_usage_entry,
    renew_job_lease,
    save_brief_revision,
    upsert_posting_extraction,
    upsert_source_observation,
    upsert_worker_heartbeat,
)

log = structlog.get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def build_jobs_provider(
    mode: str,
    settings: Settings,
    live_provider: str | None = None,
) -> JobsProvider:
    """Strict mode & provider boundary: never silently switch sources or fall back to fixtures."""
    if mode == "offline_demo":
        return FixtureJobsProvider()
    if mode == "live_research":
        if not settings.scout_allow_live_research:
            raise ValueError("Live Research is disabled (SCOUT_ALLOW_LIVE_RESEARCH=false).")
        # Legacy live runs without an explicit live_provider default to Adzuna
        chosen = (live_provider or "adzuna").strip().lower()
        if chosen == "adzuna":
            return AdzunaJobsProvider(settings=settings)
        if chosen == "headcount_labs":
            return HeadcountLabsJobsProvider(settings=settings)
        raise ValueError(
            f"Unknown live jobs provider '{live_provider}'. Expected 'adzuna' or 'headcount_labs'."
        )
    raise ValueError(f"Unknown execution mode: {mode}")


class ScoutWorker:
    """Executes queued LangGraph jobs safely with lease fencing and crash reconciliation."""

    def __init__(
        self,
        db: DatabaseManager,
        settings: Settings | None = None,
        worker_id: str | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.worker_id = (
            worker_id or f"worker-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        )
        self._stop_event = asyncio.Event()
        self._active_jobs = 0
        self._graph: Any = None

    async def initialize(self) -> None:
        """Initialize LangGraph PostgresSaver & PostgresStore and compile the graph."""
        await self.db.start_langgraph_backends()
        self._graph = build_scout_graph(
            checkpointer=self.db.checkpointer,
            store=self.db.store,
        )

    def stop(self) -> None:
        self._stop_event.set()

    async def run_forever(self) -> None:
        """Main worker event loop with periodic heartbeats and expired-lease recovery."""
        await self.initialize()
        heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        reclaim_task = asyncio.create_task(self._maintenance_loop())
        try:
            while not self._stop_event.is_set():
                did_work = await self.process_one_job()
                if not did_work:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(
                            self._stop_event.wait(),
                            timeout=self.settings.scout_worker_poll_interval_sec,
                        )
        finally:
            self._stop_event.set()
            heartbeat_task.cancel()
            reclaim_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat_task
            with contextlib.suppress(asyncio.CancelledError):
                await reclaim_task

    async def _heartbeat_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                async with self.db.session() as session:
                    await upsert_worker_heartbeat(
                        session,
                        worker_id=self.worker_id,
                        active_jobs=self._active_jobs,
                        metadata={
                            "pid": os.getpid(),
                            "live_credentials_configured": self.settings.live_credentials_configured,
                            "live_llm_credentials_configured": (
                                self.settings.llm_credentials_configured
                            ),
                            "live_provider_readiness": self.settings.live_provider_readiness(),
                            "live_default_provider": self.settings.scout_default_live_provider,
                            "live_llm_provider": self.settings.resolved_llm_provider,
                            "live_model_id": self.settings.active_live_model_id,
                            "live_fallback_model_id": (
                                self.settings.scout_fallback_model.strip() or None
                            ),
                        },
                    )
                    await session.commit()
            except Exception as exc:
                log.warning("worker_heartbeat_failed", error=type(exc).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.settings.scout_worker_heartbeat_seconds,
                )

    async def _maintenance_loop(self) -> None:
        """Reclaim expired leases and enforce retention schedules periodically."""
        while not self._stop_event.is_set():
            try:
                async with self.db.session() as session:
                    reclaimed = await reclaim_expired_leases(session)
                    purged = await purge_expired_data(session)
                    await session.commit()
                    if reclaimed or any(purged.values()):
                        log.info(
                            "worker_maintenance",
                            reclaimed_leases=reclaimed,
                            **purged,
                        )
            except Exception as exc:
                log.warning("worker_maintenance_failed", error=type(exc).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=15.0)

    async def process_one_job(self) -> bool:
        """Claim and execute a single queued job; returns True if a job was processed."""
        if self._graph is None:
            await self.initialize()

        # Short claim transaction — never held across provider/LLM calls
        async with self.db.session() as session:
            claimed = await claim_next_job(
                session,
                worker_id=self.worker_id,
                lease_seconds=self.settings.scout_worker_lease_seconds,
            )
            await session.commit()

        if claimed is None:
            return False

        job, cmd = claimed
        self._active_jobs += 1
        lease_task = asyncio.create_task(self._lease_renewer(job.id, int(job.claim_token)))
        try:
            # Serialize all execution on a given graph thread via PostgreSQL advisory lock
            async with self.db.thread_advisory_lock(job.thread_id) as locked:
                if not locked:
                    # Another worker holds this thread; requeue briefly without consuming an attempt
                    async with self.db.session() as session:
                        await session.execute(
                            update(JobQueueRow)
                            .where(
                                JobQueueRow.id == job.id,
                                JobQueueRow.claim_token == job.claim_token,
                            )
                            .values(
                                status="queued",
                                worker_id=None,
                                leased_until=None,
                                attempt_count=max(0, int(job.attempt_count) - 1),
                                available_at=_utcnow() + timedelta(seconds=1),
                                updated_at=_utcnow(),
                            )
                        )
                        await session.commit()
                    return True

                await self._execute_locked_job(job, cmd)
        finally:
            lease_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await lease_task
            self._active_jobs = max(0, self._active_jobs - 1)
        return True

    async def _lease_renewer(self, job_id: str, claim_token: int) -> None:
        interval = max(5.0, self.settings.scout_worker_lease_seconds / 3.0)
        while not self._stop_event.is_set():
            await asyncio.sleep(interval)
            try:
                async with self.db.session() as session:
                    ok = await renew_job_lease(
                        session,
                        job_id=job_id,
                        claim_token=claim_token,
                        lease_seconds=self.settings.scout_worker_lease_seconds,
                    )
                    await session.commit()
                    if not ok:
                        return
            except Exception:
                return

    async def _execute_locked_job(self, job: JobQueueRow, cmd: RunCommandRow) -> None:
        """Execute graph command under thread advisory lock with fenced state transitions."""
        run_id = job.run_id
        claim_token = int(job.claim_token)

        # Load run metadata and verify it wasn't cancelled or already applied
        async with self.db.session() as session:
            run = await session.get(RunRow, run_id)
            if run is None or run.deleted_at is not None or run.cancel_requested:
                await self._mark_job_status(session, job.id, claim_token, "cancelled")
                await session.commit()
                return
            if run.last_applied_command_id == cmd.id and run.status in {
                "completed",
                "partial",
                "insufficient_evidence",
                "awaiting_answers",
                "awaiting_approval",
            }:
                await self._mark_job_status(session, job.id, claim_token, "completed")
                await session.commit()
                return

            # Fence stale claim tokens
            if claim_token < int(run.last_claim_token):
                await self._mark_job_status(session, job.id, claim_token, "cancelled")
                await session.commit()
                return

            run.status = "running"
            run.current_stage = "running"
            run.last_claim_token = claim_token
            run.updated_at = _utcnow()
            daily_spend = await get_daily_live_spend_usd(session, run.profile_id)
            await session.commit()

            profile_id = run.profile_id
            thread_id = run.thread_id
            mode = run.mode
            request_text = run.request_text
            constraints = dict(run.constraints_json or {})
            created_at = run.created_at

        # Load saved profile preferences from PostgreSQL LangGraph Store
        pref_service = PreferenceStoreService(self.db.store)
        saved_prefs = await pref_service.get_preferences(profile_id)

        # Prepare runtime dependencies & DB-backed callbacks (no long-lived transactions)
        live_provider = (
            str(constraints.get("live_provider") or "adzuna")
            if mode == "live_research"
            else None
        )
        try:
            provider = build_jobs_provider(mode, self.settings, live_provider=live_provider)
            model = build_model_client(mode, self.settings)
        except Exception as exc:
            await self._record_fatal_error(
                run_id=run_id,
                job_id=job.id,
                claim_token=claim_token,
                error_code="mode_configuration_error",
                message=self._safe_error_message(exc),
                recovery_action=(
                    "Configure live provider credentials in .env and set "
                    "SCOUT_ALLOW_LIVE_RESEARCH=true, or run in Offline Demo mode."
                ),
            )
            return

        async def emit_event(stage: str, message: str, detail: dict[str, Any]) -> None:
            async with self.db.session() as s:
                await append_run_event(s, run_id, stage, message, detail)
                await s.execute(
                    update(RunRow)
                    .where(RunRow.id == run_id, RunRow.last_claim_token <= claim_token)
                    .values(current_stage=stage, last_checkpoint_node=stage, updated_at=_utcnow())
                )
                await s.commit()

        async def is_cancelled() -> bool:
            async with self.db.session() as s:
                r = await s.get(RunRow, run_id)
                return bool(r is None or r.cancel_requested or r.status == "cancelled")

        async def lookup_search(fp: str) -> dict[str, Any] | None:
            async with self.db.session() as s:
                return await get_recorded_search_attempt(s, run_id, fp)

        async def save_search(call_id: str, fp: str, attempt_json: dict[str, Any]) -> None:
            async with self.db.session() as s:
                await record_search_attempt(s, run_id, call_id, fp, attempt_json)
                await s.commit()

        async def persist_obs(postings: list[NormalizedPosting]) -> None:
            async with self.db.session() as s:
                for p in postings:
                    await upsert_source_observation(
                        s,
                        run_id=run_id,
                        posting_id=p.posting_id,
                        source_provider=p.provider,
                        provider_posting_id=p.provider_id,
                        query_fingerprint=p.query_fingerprint,
                        query_variant=p.query_variant,
                        query_round=p.query_round,
                        page_number=p.page_number,
                        content_hash=p.content_hash,
                        normalized_json=p.model_dump(mode="json"),
                        snippet_text=p.snippet_sanitized,
                    )
                await s.commit()

        async def persist_ext(rows: list[dict[str, Any]]) -> None:
            async with self.db.session() as s:
                for row in rows:
                    await upsert_posting_extraction(
                        s,
                        run_id=run_id,
                        posting_id=str(row["posting_id"]),
                        extraction_version=PROMPT_VERSION,
                        status=str(row.get("extraction_status", "ok")),
                        extraction_json=row,
                    )
                await s.commit()

        async def persist_usage(entry: dict[str, Any]) -> None:
            async with self.db.session() as s:
                await record_usage_entry(
                    s,
                    run_id=run_id,
                    profile_id=profile_id,
                    mode=mode,
                    model_id=str(entry.get("model_id", model.model_id)),
                    stage=str(entry.get("stage", "unknown")),
                    provider_calls=int(entry.get("provider_calls", 0)),
                    model_calls=int(entry.get("model_calls", 0)),
                    input_tokens=int(entry.get("input_tokens", 0)),
                    output_tokens=int(entry.get("output_tokens", 0)),
                    estimated_cost_usd=entry.get("estimated_cost_usd"),
                    latency_ms=int(entry.get("latency_ms", 0)),
                    schema_failed=bool(entry.get("schema_failed", False)),
                    retries_used=int(entry.get("retries_used", 0)),
                )
                await s.commit()

        deps = GraphRuntimeDeps(
            provider=provider,
            model=model,
            settings=self.settings,
            sequential_analysis=self.settings.scout_sequential_analysis,
            daily_live_spend_usd=daily_spend,
            emit_event=emit_event,
            is_cancelled=is_cancelled,
            lookup_search_attempt=lookup_search,
            save_search_attempt=save_search,
            persist_observations=persist_obs,
            persist_extractions=persist_ext,
            persist_usage=persist_usage,
        )
        config: dict[str, Any] = {
            "configurable": {
                "thread_id": thread_id,
                "deps": deps,
            }
        }

        try:
            # Inspect existing checkpoint before dispatching (crash/replay reconciliation!)
            snapshot = await self._graph.aget_state(config)
            has_checkpoint = bool(snapshot and snapshot.values)

            if cmd.command_type == "resume":
                resume_payload = dict(cmd.payload_json or {})
                result_state = await self._graph.ainvoke(
                    Command(resume=resume_payload),
                    config=config,
                )
            elif cmd.command_type == "retry" and has_checkpoint:
                # Re-run from last committed checkpoint or restart cleanly if earlier error ended graph
                if snapshot.next:
                    result_state = await self._graph.ainvoke(None, config=config)
                else:
                    # Restart graph with preserved state and reset error flags
                    init_state = self._build_initial_state(
                        run_id=run_id,
                        profile_id=profile_id,
                        request_text=request_text,
                        mode=mode,
                        constraints=constraints,
                        saved_prefs=saved_prefs.model_dump(mode="json"),
                        as_of=created_at,
                    )
                    # Preserve answered Q&A if previous failure occurred after clarification
                    prev_qa = snapshot.values.get("qa") or []
                    if prev_qa:
                        init_state["qa"] = list(prev_qa)
                        init_state["clarification_round"] = int(
                            snapshot.values.get("clarification_round", 0)
                        )
                    result_state = await self._graph.ainvoke(init_state, config=config)
            else:
                # `start` command: if crash happened after graph already completed, recover directly!
                if has_checkpoint and snapshot.values.get("brief") and not snapshot.next:
                    result_state = dict(snapshot.values)
                elif has_checkpoint and snapshot.next:
                    # Resuming interrupted non-paused step after worker crash
                    if snapshot.values.get("pending_interrupt_id"):
                        result_state = dict(snapshot.values)
                        result_state["__interrupt__"] = True
                    else:
                        result_state = await self._graph.ainvoke(None, config=config)
                else:
                    init_state = self._build_initial_state(
                        run_id=run_id,
                        profile_id=profile_id,
                        request_text=request_text,
                        mode=mode,
                        constraints=constraints,
                        saved_prefs=saved_prefs.model_dump(mode="json"),
                        as_of=created_at,
                    )
                    result_state = await self._graph.ainvoke(init_state, config=config)

            await self._finalize_graph_result(
                run_id=run_id,
                profile_id=profile_id,
                job_id=job.id,
                cmd_id=cmd.id,
                claim_token=claim_token,
                mode=mode,
                result_state=result_state,
            )

        except Exception as exc:
            safe_msg = self._safe_error_message(exc)
            log.exception("worker_job_failed", run_id=run_id, error=safe_msg)
            await self._record_fatal_error(
                run_id=run_id,
                job_id=job.id,
                claim_token=claim_token,
                error_code="execution_error",
                message=safe_msg,
                recovery_action=(
                    "Review diagnostics and retry the run from the last checkpoint or adjust inputs."
                ),
                retryable=True,
            )

    def _build_initial_state(
        self,
        *,
        run_id: str,
        profile_id: str,
        request_text: str,
        mode: str,
        constraints: dict[str, Any],
        saved_prefs: dict[str, Any],
        as_of: datetime,
    ) -> Any:
        explicit_review = constraints.get("review_plan_before_search")
        if explicit_review is not None:
            review_flag = bool(explicit_review)
        elif saved_prefs.get("remember_review_plan"):
            review_flag = bool(saved_prefs.get("review_plan_before_search", False))
        else:
            review_flag = False

        return make_initial_state(
            run_id=run_id,
            profile_id=profile_id,
            request_text=request_text,
            mode=mode,
            constraints=constraints,
            saved_preferences=saved_prefs,
            review_plan_before_search=review_flag,
            sequential_analysis=self.settings.scout_sequential_analysis,
            max_rows_per_run=self.settings.scout_max_rows_per_run,
            as_of=as_of,
        )

    async def _finalize_graph_result(
        self,
        *,
        run_id: str,
        profile_id: str,
        job_id: str,
        cmd_id: str,
        claim_token: int,
        mode: str,
        result_state: dict[str, Any],
    ) -> None:
        """Persist paused state, completed revision, or error atomically with claim_token fencing."""
        now = _utcnow()
        async with self.db.session() as session:
            run = await session.get(RunRow, run_id)
            if run is None or run.cancel_requested or int(run.last_claim_token) > claim_token:
                # Fenced! Never publish stale or cancelled worker results.
                await self._mark_job_status(session, job_id, claim_token, "cancelled")
                await session.commit()
                return

            run.last_applied_command_id = cmd_id
            run.usage_json = dict(result_state.get("usage") or {})
            run.qa_history_json = list(result_state.get("qa") or [])
            trace = result_state.get("node_trace") or []
            if trace:
                run.last_checkpoint_node = str(trace[-1])

            intent = result_state.get("intent") or {}
            if intent.get("normalized_role"):
                run.effective_role = str(intent["normalized_role"])
            loc_obj = intent.get("location") or {}
            if loc_obj.get("normalized_display"):
                run.normalized_location = str(loc_obj["normalized_display"])
            if loc_obj.get("country_code") in {"in", "us", "gb", "ca", "au"}:
                run.country_code = str(loc_obj["country_code"])

            # Case 1: Paused at LangGraph interrupt() (Clarification or Plan Review)
            if result_state.get("__interrupt__") or result_state.get("pending_interrupt_id"):
                kind = result_state.get("pending_interrupt_kind") or "clarification"
                run.status = "awaiting_answers" if kind == "clarification" else "awaiting_approval"
                run.current_stage = run.status
                run.pending_interrupt_id = str(result_state.get("pending_interrupt_id"))
                run.pending_interrupt_kind = str(kind)
                run.pending_questions_json = list(result_state.get("questions") or [])
                run.proposed_plan_json = result_state.get("plan")
                run.pause_expires_at = now + timedelta(hours=self.settings.scout_pause_expiry_hours)
                run.version += 1
                run.updated_at = now
                await self._mark_job_status(session, job_id, claim_token, "completed")
                await session.commit()
                return

            # Case 2: Finished with a validated MarketBrief
            raw_brief = result_state.get("brief")
            if raw_brief is not None:
                brief = MarketBrief.model_validate(raw_brief)
                rev = await save_brief_revision(
                    session,
                    run_id=run_id,
                    revision_number=brief.metadata.revision_number,
                    brief_json=brief.model_dump(mode="json"),
                    provenance_fingerprint=brief.metadata.provenance_fingerprint,
                )
                run.status = brief.status
                run.current_stage = "completed"
                run.pending_interrupt_id = None
                run.pending_interrupt_kind = None
                run.pending_questions_json = []
                run.proposed_plan_json = result_state.get("plan")
                run.effective_role = brief.scope.effective_role
                run.normalized_location = brief.scope.normalized_location
                run.country_code = brief.scope.country_code
                run.latest_revision_number = rev.revision_number
                run.relevant_count = brief.demand.relevant_count
                run.hiring_outlook = brief.hiring_outlook.label
                run.error_code = None
                run.error_message = None
                run.recovery_action = None
                run.version += 1
                run.updated_at = now
                session.add(
                    AuditEventRow(
                        profile_id=profile_id,
                        run_id=run_id,
                        action="brief_published",
                        detail_json={
                            "revision_number": rev.revision_number,
                            "status": brief.status,
                            "relevant_count": brief.demand.relevant_count,
                        },
                    )
                )
                await self._mark_job_status(session, job_id, claim_token, "completed")
                await session.commit()
                return

            # Case 3: Blocked request / Cancelled / Provider Error
            outcome = str(result_state.get("outcome") or "failed")
            detail = str(
                result_state.get("outcome_detail") or "Run ended without producing a brief."
            )
            if outcome == "cancelled":
                run.status = "cancelled"
                run.current_stage = "cancelled"
            elif outcome == "blocked_request":
                run.status = "failed"
                run.current_stage = "blocked_request"
                run.error_code = "request_needs_revision"
                run.error_message = detail
                run.recovery_action = (
                    "Edit the hiring request with a concrete India, US, UK, Canada, or Australia "
                    "role and location."
                )
            elif outcome == "retryable_error":
                run.status = "retryable_error"
                run.current_stage = "retryable_error"
                last_err = result_state.get("last_search_error") or {}
                run.error_code = str(last_err.get("error_code", "provider_outage"))
                run.error_message = detail
                run.recovery_action = "Provider was temporarily unavailable. Retry to resume from the last checkpoint."
                run.retry_cost_warning = (
                    "Retrying in Live Research mode may incur additional provider/model calls for "
                    "unsaved pages; already persisted search calls will not be reissued."
                    if mode == "live_research"
                    else None
                )
            else:
                run.status = "failed"
                run.current_stage = "failed"
                last_err = result_state.get("last_search_error") or {}
                err_code = str(last_err.get("error_code", "run_failed"))
                run.error_code = err_code
                run.error_message = detail
                if err_code == "provider_quota_exceeded":
                    run.recovery_action = (
                        "The selected provider's free-tier daily or monthly quota is exhausted. "
                        "Wait for the UTC quota reset, or start a new run with another provider "
                        "or Offline Demo (Scout never switches providers automatically)."
                    )
                else:
                    run.recovery_action = (
                        "Check configuration or duplicate this run with updated settings."
                    )

            run.pending_interrupt_id = None
            run.pending_interrupt_kind = None
            run.version += 1
            run.updated_at = now
            await self._mark_job_status(session, job_id, claim_token, "completed")
            await session.commit()

    async def _record_fatal_error(
        self,
        *,
        run_id: str,
        job_id: str,
        claim_token: int,
        error_code: str,
        message: str,
        recovery_action: str,
        retryable: bool = False,
    ) -> None:
        now = _utcnow()
        async with self.db.session() as session:
            run = await session.get(RunRow, run_id)
            if (
                run is not None
                and int(run.last_claim_token) <= claim_token
                and not run.cancel_requested
            ):
                run.status = "retryable_error" if retryable else "failed"
                run.current_stage = run.status
                run.error_code = error_code
                run.error_message = message
                run.recovery_action = recovery_action
                if retryable and run.mode == "live_research":
                    run.retry_cost_warning = (
                        "Retrying may incur additional live API calls for uncompleted steps."
                    )
                run.version += 1
                run.updated_at = now
                await append_run_event(
                    session, run_id, run.status, message, {"error_code": error_code}
                )
            await self._mark_job_status(session, job_id, claim_token, "failed", last_error=message)
            await session.commit()

    async def _mark_job_status(
        self,
        session: Any,
        job_id: str,
        claim_token: int,
        status: str,
        last_error: str | None = None,
    ) -> None:
        await session.execute(
            update(JobQueueRow)
            .where(JobQueueRow.id == job_id, JobQueueRow.claim_token == claim_token)
            .values(status=status, last_error=last_error, updated_at=_utcnow())
        )

    def _safe_error_message(self, exc: Exception) -> str:
        secrets = [
            self.settings.gemini_api_key.get_secret_value(),
            self.settings.google_api_key.get_secret_value(),
            self.settings.anthropic_api_key.get_secret_value(),
            self.settings.openai_api_key.get_secret_value(),
            self.settings.groq_api_key.get_secret_value(),
            self.settings.adzuna_app_id.get_secret_value(),
            self.settings.adzuna_app_key.get_secret_value(),
            self.settings.headcount_labs_api_key.get_secret_value(),
            self.settings.scout_secret_key.get_secret_value(),
        ]
        return redact_secrets(str(exc), extra_secrets=secrets)[:500]
