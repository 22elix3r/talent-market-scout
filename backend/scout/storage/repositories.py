"""Transactional PostgreSQL repositories for auth, runs, queue, evidence and retention."""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import and_, delete, desc, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from scout import GRAPH_VERSION
from scout.security import (
    generate_opaque_token,
    generate_setup_code,
    hash_password,
    hash_token,
    verify_password,
)
from scout.settings import Settings
from scout.storage.models import (
    AuditEventRow,
    BriefRevisionRow,
    DeletionTombstoneRow,
    HumanCorrectionRow,
    JobQueueRow,
    PostingExtractionRow,
    ProfileRow,
    ReviewerInviteRow,
    RunCommandRow,
    RunEventRow,
    RunRow,
    SearchAttemptRow,
    SessionRow,
    SetupCodeRow,
    SourceObservationRow,
    UsageLedgerRow,
    WorkerHeartbeatRow,
)


class RepositoryError(Exception):
    """Structured domain error raised by repository invariants."""

    def __init__(
        self,
        error_code: str,
        message: str,
        status_code: int = 400,
        recovery_action: str = "Review the request and try again.",
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code
        self.recovery_action = recovery_action


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _body_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


# ---------------------------------------------------------------------------
# Auth & Local Owner Setup
# ---------------------------------------------------------------------------


async def has_owner(session: AsyncSession) -> bool:
    result = await session.execute(
        select(func.count(ProfileRow.id)).where(ProfileRow.is_owner.is_(True))
    )
    return (result.scalar_one() or 0) > 0


async def create_one_time_setup_code(session: AsyncSession, ttl_hours: int = 24) -> str:
    """Create and persist a one-time terminal setup code; returns plaintext code once."""
    code = generate_setup_code()
    row = SetupCodeRow(
        id=_new_id("setup"),
        code_hash=hash_token(code.strip().upper()),
        expires_at=_utcnow() + timedelta(hours=ttl_hours),
    )
    session.add(row)
    await session.flush()
    return code


async def initialize_owner(
    session: AsyncSession,
    setup_code: str,
    username: str,
    password: str,
) -> ProfileRow:
    """Consume a valid setup code and initialize the local owner account."""
    if await has_owner(session):
        raise RepositoryError(
            "owner_already_initialized",
            "Local owner account is already initialized.",
            status_code=409,
            recovery_action=(
                "Sign in with your owner credentials or run `scout owner recover` locally."
            ),
        )
    digest = hash_token(setup_code.strip().upper())
    res = await session.execute(select(SetupCodeRow).where(SetupCodeRow.code_hash == digest))
    code_row = res.scalar_one_or_none()
    now = _utcnow()
    if code_row is None or code_row.used_at is not None or code_row.expires_at < now:
        raise RepositoryError(
            "invalid_setup_code",
            "Setup code is invalid, already used, or expired.",
            status_code=401,
            recovery_action="Generate a fresh code from the terminal with `scout owner init`.",
        )

    profile = ProfileRow(
        id=_new_id("prof"),
        username=username.strip(),
        password_hash=hash_password(password),
        is_owner=True,
    )
    code_row.used_at = now
    session.add(profile)
    session.add(
        AuditEventRow(
            profile_id=profile.id,
            action="owner_initialized",
            detail_json={"username": profile.username},
        )
    )
    await session.flush()
    return profile


async def create_profile_direct(
    session: AsyncSession,
    username: str,
    password: str,
    is_owner: bool = False,
) -> ProfileRow:
    """Create a profile directly (used by CLI owner init and multi-profile isolation tests)."""
    existing = await session.execute(
        select(ProfileRow).where(ProfileRow.username == username.strip())
    )
    if existing.scalar_one_or_none() is not None:
        raise RepositoryError(
            "username_exists",
            f"Profile '{username}' already exists.",
            status_code=409,
        )
    profile = ProfileRow(
        id=_new_id("prof"),
        username=username.strip(),
        password_hash=hash_password(password),
        is_owner=is_owner,
    )
    session.add(profile)
    await session.flush()
    return profile


async def recover_owner_password(
    session: AsyncSession,
    username: str,
    new_password: str,
) -> ProfileRow:
    """Local terminal recovery: reset password and revoke all active sessions for the owner."""
    res = await session.execute(
        select(ProfileRow).where(
            ProfileRow.username == username.strip(),
            ProfileRow.is_owner.is_(True),
        )
    )
    profile = res.scalar_one_or_none()
    if profile is None:
        raise RepositoryError("profile_not_found", f"Owner profile '{username}' not found.", 404)
    profile.password_hash = hash_password(new_password)
    profile.updated_at = _utcnow()
    await session.execute(
        update(SessionRow)
        .where(SessionRow.profile_id == profile.id, SessionRow.revoked_at.is_(None))
        .values(revoked_at=_utcnow())
    )
    session.add(
        AuditEventRow(
            profile_id=profile.id,
            action="owner_password_recovered",
            detail_json={"sessions_revoked": True},
        )
    )
    await session.flush()
    return profile


async def authenticate_user(
    session: AsyncSession,
    username: str,
    password: str,
) -> ProfileRow:
    res = await session.execute(select(ProfileRow).where(ProfileRow.username == username.strip()))
    profile = res.scalar_one_or_none()
    if (
        profile is None
        or profile.invite_id is not None
        or not verify_password(password, profile.password_hash)
    ):
        raise RepositoryError(
            "invalid_credentials",
            "Invalid username or password.",
            status_code=401,
            recovery_action="Verify your credentials or run `scout owner recover` locally.",
        )
    return profile


async def create_session(
    session: AsyncSession,
    profile_id: str,
    ttl_hours: int = 24,
) -> tuple[SessionRow, str]:
    raw_token = generate_opaque_token(32)
    csrf_token = generate_opaque_token(24)
    now = _utcnow()
    row = SessionRow(
        id=_new_id("sess"),
        profile_id=profile_id,
        token_hash=hash_token(raw_token),
        csrf_token=csrf_token,
        expires_at=now + timedelta(hours=ttl_hours),
        last_seen_at=now,
    )
    session.add(row)
    session.add(
        AuditEventRow(
            profile_id=profile_id,
            action="session_created",
            detail_json={"session_id": row.id},
        )
    )
    await session.flush()
    return row, raw_token


async def get_valid_session(
    session: AsyncSession,
    raw_token: str,
    *,
    allow_reviewer: bool = True,
) -> tuple[SessionRow, ProfileRow] | None:
    if not raw_token:
        return None
    digest = hash_token(raw_token)
    now = _utcnow()
    res = await session.execute(
        select(SessionRow, ProfileRow)
        .join(ProfileRow, ProfileRow.id == SessionRow.profile_id)
        .where(
            SessionRow.token_hash == digest,
            SessionRow.revoked_at.is_(None),
            SessionRow.expires_at > now,
        )
    )
    pair = res.first()
    if pair is None:
        return None
    sess_row, prof_row = pair[0], pair[1]
    if prof_row.invite_id is not None:
        if not allow_reviewer:
            return None
        invite = await session.get(ReviewerInviteRow, prof_row.invite_id)
        if invite is None or invite.revoked_at is not None or invite.expires_at <= now:
            return None
    sess_row.last_seen_at = now
    return sess_row, prof_row


async def revoke_session(session: AsyncSession, session_id: str, profile_id: str) -> None:
    now = _utcnow()
    await session.execute(
        update(SessionRow)
        .where(SessionRow.id == session_id, SessionRow.profile_id == profile_id)
        .values(revoked_at=now)
    )
    session.add(
        AuditEventRow(
            profile_id=profile_id,
            action="session_revoked",
            detail_json={"session_id": session_id},
        )
    )
    stmt = (
        pg_insert(DeletionTombstoneRow)
        .values(entity_type="session", entity_id=session_id, deleted_at=now)
        .on_conflict_do_nothing(constraint="uq_tombstone_entity")
    )
    await session.execute(stmt)
    await session.flush()


# ---------------------------------------------------------------------------
# Owner-Managed Reviewer Invitations & Shared Budget Enforcement
# ---------------------------------------------------------------------------


async def create_reviewer_invite(
    session: AsyncSession,
    *,
    created_by_profile_id: str | None,
    label: str,
    max_live_runs: int,
    ttl_hours: int,
    max_sessions: int = 25,
) -> tuple[ReviewerInviteRow, str]:
    """Create an expiring, revocable reviewer invitation; returns (row, plaintext_token_once)."""
    raw_token = generate_opaque_token(32)
    now = _utcnow()
    row = ReviewerInviteRow(
        id=_new_id("inv"),
        created_by_profile_id=created_by_profile_id,
        label=label.strip()[:120] or "Recruiter review",
        token_hash=hash_token(raw_token),
        max_live_runs=max(0, int(max_live_runs)),
        live_runs_used=0,
        max_sessions=max(1, int(max_sessions)),
        sessions_created=0,
        expires_at=now + timedelta(hours=max(1, int(ttl_hours))),
        created_at=now,
    )
    session.add(row)
    session.add(
        AuditEventRow(
            profile_id=created_by_profile_id,
            action="reviewer_invite_created",
            detail_json={
                "invite_id": row.id,
                "label": row.label,
                "max_live_runs": row.max_live_runs,
                "max_sessions": row.max_sessions,
                "expires_at": row.expires_at.isoformat(),
            },
        )
    )
    await session.flush()
    return row, raw_token


async def list_reviewer_invites(session: AsyncSession) -> list[ReviewerInviteRow]:
    res = await session.execute(
        select(ReviewerInviteRow).order_by(ReviewerInviteRow.created_at.desc())
    )
    return list(res.scalars().all())


async def get_reviewer_invite_by_id(
    session: AsyncSession,
    invite_id: str,
) -> ReviewerInviteRow | None:
    return await session.get(ReviewerInviteRow, invite_id)


async def revoke_reviewer_invite(
    session: AsyncSession,
    invite_id: str,
    *,
    revoked_by_profile_id: str | None = None,
) -> ReviewerInviteRow:
    """Revoke a reviewer invitation and immediately invalidate all of its active sessions."""
    res = await session.execute(
        select(ReviewerInviteRow).where(ReviewerInviteRow.id == invite_id).with_for_update()
    )
    invite = res.scalar_one_or_none()
    if invite is None:
        raise RepositoryError(
            "invite_not_found",
            f"Reviewer invitation '{invite_id}' was not found.",
            status_code=404,
        )
    now = _utcnow()
    if invite.revoked_at is None:
        invite.revoked_at = now

    # Immediately revoke every active session owned by reviewer profiles minted from this invite.
    profile_ids_res = await session.execute(
        select(ProfileRow.id).where(ProfileRow.invite_id == invite.id)
    )
    reviewer_profile_ids = [str(r[0]) for r in profile_ids_res.all()]
    revoked_sessions = 0
    if reviewer_profile_ids:
        upd = await session.execute(
            update(SessionRow)
            .where(
                SessionRow.profile_id.in_(reviewer_profile_ids),
                SessionRow.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        revoked_sessions = int(cast(CursorResult[Any], upd).rowcount or 0)

    session.add(
        AuditEventRow(
            profile_id=revoked_by_profile_id,
            action="reviewer_invite_revoked",
            detail_json={"invite_id": invite.id, "sessions_revoked": revoked_sessions},
        )
    )
    stmt = (
        pg_insert(DeletionTombstoneRow)
        .values(entity_type="reviewer_invite", entity_id=invite.id, deleted_at=now)
        .on_conflict_do_nothing(constraint="uq_tombstone_entity")
    )
    await session.execute(stmt)
    await session.flush()
    return invite


async def redeem_reviewer_invite(
    session: AsyncSession,
    *,
    raw_token: str,
    existing_session_token: str | None,
    session_ttl_hours: int = 12,
) -> tuple[ReviewerInviteRow, ProfileRow, SessionRow, str, bool]:
    """Exchange a valid invite token for an isolated reviewer profile + session cookie.

    Reuses the caller's existing active session if it already belongs to this same invite
    so re-opening the invite link does not orphan in-progress clarification threads.
    Returns (invite, profile, session_row, raw_session_token, reused_existing).
    """
    cleaned = raw_token.strip()
    if not cleaned:
        raise RepositoryError(
            "invite_not_found",
            "This reviewer invitation link is invalid.",
            status_code=404,
            recovery_action="Request a fresh reviewer link from the workspace owner.",
        )

    digest = hash_token(cleaned)
    res = await session.execute(
        select(ReviewerInviteRow).where(ReviewerInviteRow.token_hash == digest).with_for_update()
    )
    invite = res.scalar_one_or_none()
    if invite is None:
        raise RepositoryError(
            "invite_not_found",
            "This reviewer invitation link is invalid.",
            status_code=404,
            recovery_action="Verify the full URL or request a fresh reviewer link from the owner.",
        )

    now = _utcnow()
    if invite.revoked_at is not None:
        raise RepositoryError(
            "invite_revoked",
            "This reviewer invitation link has been revoked.",
            status_code=410,
            recovery_action="Ask the workspace owner for a new invitation link if review is still needed.",
        )
    if invite.expires_at <= now:
        raise RepositoryError(
            "invite_expired",
            "This reviewer invitation link has expired.",
            status_code=410,
            recovery_action="Ask the workspace owner to generate a new expiring reviewer link.",
        )

    # Reuse existing reviewer session if already bound to this exact invite
    if existing_session_token:
        existing_pair = await get_valid_session(
            session, existing_session_token, allow_reviewer=True
        )
        if existing_pair is not None:
            existing_sess, existing_prof = existing_pair
            if existing_prof.invite_id == invite.id:
                return invite, existing_prof, existing_sess, existing_session_token, True

    if invite.sessions_created >= invite.max_sessions:
        raise RepositoryError(
            "invite_session_limit_reached",
            "This reviewer invitation has reached its maximum number of reviewer sessions.",
            status_code=429,
            recovery_action="Ask the workspace owner to issue a new reviewer invitation.",
        )

    invite.sessions_created += 1
    suffix = uuid.uuid4().hex[:8]
    profile = ProfileRow(
        id=_new_id("rev"),
        username=f"reviewer-{suffix}",
        password_hash=hash_password(generate_opaque_token(24)),
        is_owner=False,
        invite_id=invite.id,
    )
    session.add(profile)
    await session.flush()

    raw_session_token = generate_opaque_token(32)
    csrf_token = generate_opaque_token(24)
    session_expires = min(invite.expires_at, now + timedelta(hours=max(1, int(session_ttl_hours))))
    sess_row = SessionRow(
        id=_new_id("sess"),
        profile_id=profile.id,
        token_hash=hash_token(raw_session_token),
        csrf_token=csrf_token,
        expires_at=session_expires,
        last_seen_at=now,
    )
    session.add(sess_row)
    session.add(
        AuditEventRow(
            profile_id=profile.id,
            action="reviewer_invite_redeemed",
            detail_json={
                "invite_id": invite.id,
                "session_id": sess_row.id,
                "session_index": invite.sessions_created,
            },
        )
    )
    await session.flush()
    return invite, profile, sess_row, raw_session_token, False


async def consume_reviewer_live_run_budget(
    session: AsyncSession,
    *,
    invite_id: str,
    profile_id: str,
    reason: str,
    now: datetime | None = None,
) -> tuple[int, int]:
    """Atomically reserve 1 live-run credit from the shared invitation budget."""
    ts = now or _utcnow()
    res = await session.execute(
        update(ReviewerInviteRow)
        .where(
            ReviewerInviteRow.id == invite_id,
            ReviewerInviteRow.revoked_at.is_(None),
            ReviewerInviteRow.expires_at > ts,
            or_(
                ReviewerInviteRow.max_live_runs <= 0,
                ReviewerInviteRow.live_runs_used < ReviewerInviteRow.max_live_runs,
            ),
        )
        .values(live_runs_used=ReviewerInviteRow.live_runs_used + 1)
        .returning(ReviewerInviteRow.live_runs_used, ReviewerInviteRow.max_live_runs)
    )
    row = res.first()
    if row is not None:
        used, max_runs = int(row[0]), int(row[1])
        session.add(
            AuditEventRow(
                profile_id=profile_id,
                action="reviewer_budget_consumed",
                detail_json={
                    "invite_id": invite_id,
                    "reason": reason,
                    "live_runs_used": used,
                    "max_live_runs": max_runs,
                },
            )
        )
        await session.flush()
        return used, max_runs

    invite = await session.get(ReviewerInviteRow, invite_id)
    if invite is None or invite.revoked_at is not None:
        raise RepositoryError(
            "invite_revoked",
            "This reviewer invitation has been revoked.",
            status_code=401,
            recovery_action="Ask the workspace owner for a new invitation link.",
        )
    if invite.expires_at <= ts:
        raise RepositoryError(
            "invite_expired",
            "This reviewer invitation has expired.",
            status_code=401,
            recovery_action="Ask the workspace owner for a new invitation link.",
        )
    raise RepositoryError(
        "reviewer_budget_exceeded",
        (
            f"Shared reviewer invitation live-run budget reached "
            f"({invite.live_runs_used}/{invite.max_live_runs} live runs used)."
        ),
        status_code=429,
        recovery_action=(
            "Inspect completed runs and supplied live sample briefs, use Offline Demo, "
            "or ask the workspace owner to issue an invitation with additional budget."
        ),
    )


# ---------------------------------------------------------------------------
# Run Events
# ---------------------------------------------------------------------------


async def append_run_event(
    session: AsyncSession,
    run_id: str,
    stage: str,
    message: str,
    detail: dict[str, Any] | None = None,
) -> RunEventRow:
    # Serialize per-run sequence assignment across concurrent Send batch workers & API writes
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:rid))"),
        {"rid": f"run_events:{run_id}"},
    )
    res = await session.execute(
        select(func.coalesce(func.max(RunEventRow.seq), 0)).where(RunEventRow.run_id == run_id)
    )
    next_seq = int(res.scalar_one()) + 1
    row = RunEventRow(
        run_id=run_id,
        seq=next_seq,
        stage=stage,
        message=message,
        detail_json=detail or {},
    )
    session.add(row)
    await session.flush()
    return row


async def list_run_events(
    session: AsyncSession,
    run_id: str,
    after_seq: int = 0,
    limit: int = 200,
) -> list[RunEventRow]:
    res = await session.execute(
        select(RunEventRow)
        .where(RunEventRow.run_id == run_id, RunEventRow.seq > after_seq)
        .order_by(RunEventRow.seq.asc())
        .limit(limit)
    )
    return list(res.scalars().all())


# ---------------------------------------------------------------------------
# Runs & Transactional Command Enqueueing
# ---------------------------------------------------------------------------


async def _check_idempotency(
    session: AsyncSession,
    profile_id: str,
    command_type: str,
    idempotency_key: str | None,
    payload_hash: str,
) -> RunCommandRow | None:
    if not idempotency_key:
        return None
    res = await session.execute(
        select(RunCommandRow).where(
            RunCommandRow.profile_id == profile_id,
            RunCommandRow.command_type == command_type,
            RunCommandRow.idempotency_key == idempotency_key,
        )
    )
    existing = res.scalar_one_or_none()
    if existing is None:
        return None
    if existing.body_hash != payload_hash:
        raise RepositoryError(
            "idempotency_conflict",
            "An idempotency key was reused with a different request payload.",
            status_code=409,
            recovery_action="Generate a new idempotency key or resend the exact original payload.",
        )
    return existing


async def create_run_and_enqueue(
    session: AsyncSession,
    profile_id: str,
    request_text: str,
    constraints: dict[str, Any],
    mode: str,
    applied_preferences: dict[str, Any],
    settings: Settings,
    title: str | None = None,
    parent_run_id: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[RunRow, bool]:
    """Create a run, first command, job queue item and initial event atomically.

    Returns (RunRow, replayed_from_idempotency).
    """
    payload = {
        "request_text": request_text,
        "constraints": constraints,
        "mode": mode,
        "parent_run_id": parent_run_id,
    }
    bhash = _body_hash(payload)
    replayed = await _check_idempotency(session, profile_id, "start", idempotency_key, bhash)
    if replayed is not None:
        existing_run = await session.get(RunRow, replayed.run_id)
        if existing_run is not None:
            return existing_run, True

    now = _utcnow()
    if mode == "live_research":
        prof = await session.get(ProfileRow, profile_id)
        if prof is not None and prof.invite_id is not None:
            await consume_reviewer_live_run_budget(
                session,
                invite_id=prof.invite_id,
                profile_id=profile_id,
                reason="duplicate_run" if parent_run_id else "create_run",
                now=now,
            )

    run_id = _new_id("run")
    thread_id = _new_id("thr")
    cmd_id = _new_id("cmd")
    job_id = _new_id("job")
    clean_title = (title or request_text.strip())[:140]

    run = RunRow(
        id=run_id,
        profile_id=profile_id,
        parent_run_id=parent_run_id,
        thread_id=thread_id,
        graph_version=GRAPH_VERSION,
        title=clean_title,
        request_text=request_text.strip(),
        constraints_json=constraints,
        mode=mode,
        status="queued",
        version=1,
        current_stage="queued",
        applied_preferences_json=applied_preferences,
        snippet_expires_at=now + timedelta(days=settings.scout_snippet_retention_days),
        expires_at=now + timedelta(days=settings.scout_run_retention_days),
        created_at=now,
        updated_at=now,
    )
    cmd = RunCommandRow(
        id=cmd_id,
        run_id=run_id,
        profile_id=profile_id,
        command_type="start",
        idempotency_key=idempotency_key,
        body_hash=bhash,
        payload_json=payload,
        receipt_json={"run_id": run_id, "version": 1, "status": "queued"},
        status="accepted",
    )
    job = JobQueueRow(
        id=job_id,
        run_id=run_id,
        command_id=cmd_id,
        thread_id=thread_id,
        status="queued",
        max_attempts=settings.scout_worker_max_retries,
        available_at=now,
    )
    session.add(run)
    await session.flush()
    session.add(cmd)
    await session.flush()
    session.add(job)
    await session.flush()
    await append_run_event(
        session,
        run_id,
        stage="queued",
        message=(
            "Queued research run in "
            f"{'Offline demo' if mode == 'offline_demo' else 'Live research'} mode."
        ),
        detail={"mode": mode, "command_id": cmd_id},
    )
    session.add(
        AuditEventRow(
            profile_id=profile_id,
            run_id=run_id,
            action="run_created",
            detail_json={"mode": mode, "parent_run_id": parent_run_id},
        )
    )
    await session.flush()
    return run, False


async def enqueue_resume(
    session: AsyncSession,
    profile_id: str,
    run_id: str,
    expected_version: int,
    interrupt_id: str,
    payload: dict[str, Any],
    settings: Settings,
    idempotency_key: str | None = None,
) -> tuple[RunRow, bool]:
    """Validate version + matching pending interrupt and enqueue resume atomically."""
    bhash = _body_hash({"run_id": run_id, "interrupt_id": interrupt_id, "payload": payload})
    replayed = await _check_idempotency(session, profile_id, "resume", idempotency_key, bhash)
    if replayed is not None:
        existing_run = await session.get(RunRow, replayed.run_id)
        if existing_run is not None:
            return existing_run, True

    res = await session.execute(
        select(RunRow)
        .where(RunRow.id == run_id, RunRow.profile_id == profile_id, RunRow.deleted_at.is_(None))
        .with_for_update()
    )
    run = res.scalar_one_or_none()
    if run is None:
        raise RepositoryError("run_not_found", "Run not found.", 404)

    if run.status not in {"awaiting_answers", "awaiting_approval"}:
        raise RepositoryError(
            "run_not_paused",
            f"Run is currently '{run.status}' and is not waiting for input.",
            status_code=409,
            recovery_action="Reload the run to view its latest status.",
        )
    if run.version != expected_version:
        raise RepositoryError(
            "stale_version",
            f"Expected run version {expected_version}, but current version is {run.version}.",
            status_code=409,
            recovery_action="Refresh the run state before submitting again.",
        )
    if run.pending_interrupt_id != interrupt_id:
        raise RepositoryError(
            "stale_interrupt",
            "This prompt has already been answered or superseded.",
            status_code=409,
            recovery_action="Reload the run to see the current step.",
        )

    now = _utcnow()
    if run.pause_expires_at and run.pause_expires_at < now:
        run.status = "expired"
        run.pending_interrupt_id = None
        run.updated_at = now
        await session.flush()
        raise RepositoryError(
            "pause_expired",
            "This paused run expired before it was resumed.",
            status_code=410,
            recovery_action="Duplicate the run to start a fresh search.",
        )

    # Check if user explicitly cancelled via plan review action="cancel"
    plan_edit = payload.get("plan_edit")
    if isinstance(plan_edit, dict) and plan_edit.get("action") == "cancel":
        run.status = "cancelled"
        run.current_stage = "cancelled"
        run.pending_interrupt_id = None
        run.pending_interrupt_kind = None
        run.cancel_requested = True
        run.version += 1
        run.updated_at = now
        await append_run_event(
            session, run_id, "cancelled", "Run cancelled during search plan review."
        )
        session.add(
            AuditEventRow(
                profile_id=profile_id,
                run_id=run_id,
                action="run_cancelled_at_review",
                detail_json={},
            )
        )
        await session.flush()
        return run, False

    cmd_id = _new_id("cmd")
    job_id = _new_id("job")
    run.status = "queued"
    run.current_stage = "resuming"
    run.version += 1
    run.updated_at = now
    run.pause_expires_at = None

    cmd = RunCommandRow(
        id=cmd_id,
        run_id=run_id,
        profile_id=profile_id,
        command_type="resume",
        idempotency_key=idempotency_key,
        body_hash=bhash,
        payload_json={"interrupt_id": interrupt_id, **payload},
        receipt_json={"run_id": run_id, "version": run.version, "status": "queued"},
        status="accepted",
    )
    job = JobQueueRow(
        id=job_id,
        run_id=run_id,
        command_id=cmd_id,
        thread_id=run.thread_id,
        status="queued",
        max_attempts=settings.scout_worker_max_retries,
        available_at=now,
    )
    session.add(cmd)
    await session.flush()
    session.add(job)
    await session.flush()
    kind_label = (
        "clarification answers"
        if run.pending_interrupt_kind == "clarification"
        else "approved search plan"
    )
    await append_run_event(
        session,
        run_id,
        stage="resuming",
        message=f"Received {kind_label}; resuming research thread.",
        detail={"command_id": cmd_id},
    )
    session.add(
        AuditEventRow(
            profile_id=profile_id,
            run_id=run_id,
            action="run_resumed",
            detail_json={"interrupt_kind": run.pending_interrupt_kind},
        )
    )
    await session.flush()
    return run, False


async def enqueue_retry(
    session: AsyncSession,
    profile_id: str,
    run_id: str,
    expected_version: int,
    acknowledge_additional_cost: bool,
    settings: Settings,
    idempotency_key: str | None = None,
) -> tuple[RunRow, bool]:
    """Retry a failed or retryable run from its last safe checkpoint."""
    bhash = _body_hash(
        {
            "run_id": run_id,
            "expected_version": expected_version,
            "ack": acknowledge_additional_cost,
        }
    )
    replayed = await _check_idempotency(session, profile_id, "retry", idempotency_key, bhash)
    if replayed is not None:
        existing_run = await session.get(RunRow, replayed.run_id)
        if existing_run is not None:
            return existing_run, True

    res = await session.execute(
        select(RunRow)
        .where(RunRow.id == run_id, RunRow.profile_id == profile_id, RunRow.deleted_at.is_(None))
        .with_for_update()
    )
    run = res.scalar_one_or_none()
    if run is None:
        raise RepositoryError("run_not_found", "Run not found.", 404)
    if run.status not in {"retryable_error", "failed"}:
        raise RepositoryError(
            "invalid_retry_state",
            f"Cannot retry run in status '{run.status}'.",
            status_code=409,
            recovery_action="Only failed or retryable runs can be retried.",
        )
    if run.version != expected_version:
        raise RepositoryError(
            "stale_version",
            f"Expected run version {expected_version}, but current version is {run.version}.",
            status_code=409,
        )
    if run.mode == "live_research" and not acknowledge_additional_cost:
        raise RepositoryError(
            "cost_acknowledgement_required",
            "Retrying a live research run may incur additional provider calls.",
            status_code=400,
            recovery_action="Confirm potential additional cost before retrying.",
        )

    now = _utcnow()
    if run.mode == "live_research":
        prof = await session.get(ProfileRow, profile_id)
        if prof is not None and prof.invite_id is not None:
            await consume_reviewer_live_run_budget(
                session,
                invite_id=prof.invite_id,
                profile_id=profile_id,
                reason="retry_run",
                now=now,
            )

    cmd_id = _new_id("cmd")
    job_id = _new_id("job")
    run.status = "queued"
    run.current_stage = "retrying"
    run.error_code = None
    run.error_message = None
    run.recovery_action = None
    run.cancel_requested = False
    run.version += 1
    run.updated_at = now

    cmd = RunCommandRow(
        id=cmd_id,
        run_id=run_id,
        profile_id=profile_id,
        command_type="retry",
        idempotency_key=idempotency_key,
        body_hash=bhash,
        payload_json={"acknowledge_additional_cost": acknowledge_additional_cost},
        receipt_json={"run_id": run_id, "version": run.version, "status": "queued"},
        status="accepted",
    )
    job = JobQueueRow(
        id=job_id,
        run_id=run_id,
        command_id=cmd_id,
        thread_id=run.thread_id,
        status="queued",
        max_attempts=settings.scout_worker_max_retries,
        available_at=now,
    )
    session.add(cmd)
    await session.flush()
    session.add(job)
    await session.flush()
    await append_run_event(
        session,
        run_id,
        stage="retrying",
        message="Retry scheduled from last committed checkpoint.",
        detail={"command_id": cmd_id},
    )
    return run, False


async def request_cancel_run(
    session: AsyncSession,
    profile_id: str,
    run_id: str,
) -> RunRow:
    """Cancel a queued, paused, or running run cleanly."""
    res = await session.execute(
        select(RunRow)
        .where(RunRow.id == run_id, RunRow.profile_id == profile_id, RunRow.deleted_at.is_(None))
        .with_for_update()
    )
    run = res.scalar_one_or_none()
    if run is None:
        raise RepositoryError("run_not_found", "Run not found.", 404)
    if run.status in {"completed", "partial", "insufficient_evidence", "cancelled"}:
        return run

    now = _utcnow()
    run.cancel_requested = True
    run.status = "cancelled"
    run.current_stage = "cancelled"
    run.pending_interrupt_id = None
    run.pending_interrupt_kind = None
    run.version += 1
    run.updated_at = now

    await session.execute(
        update(JobQueueRow)
        .where(JobQueueRow.run_id == run_id, JobQueueRow.status.in_(["queued", "claimed"]))
        .values(status="cancelled", updated_at=now)
    )
    await append_run_event(session, run_id, "cancelled", "Run cancelled by user.")
    session.add(
        AuditEventRow(
            profile_id=profile_id,
            run_id=run_id,
            action="run_cancelled",
            detail_json={},
        )
    )
    await session.flush()
    return run


async def get_run_for_profile(
    session: AsyncSession,
    profile_id: str,
    run_id: str,
) -> RunRow | None:
    res = await session.execute(
        select(RunRow).where(
            RunRow.id == run_id,
            RunRow.profile_id == profile_id,
            RunRow.deleted_at.is_(None),
        )
    )
    return res.scalar_one_or_none()


def _encode_cursor(pinned: bool, created_at: datetime, run_id: str) -> str:
    raw = json.dumps({"p": pinned, "c": created_at.isoformat(), "i": run_id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[bool, datetime, str]:
    data = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
    return bool(data["p"]), datetime.fromisoformat(data["c"]), str(data["i"])


async def list_runs_for_profile(
    session: AsyncSession,
    profile_id: str,
    query_text: str | None = None,
    status_filter: str | None = None,
    mode_filter: str | None = None,
    country_filter: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 25,
    cursor: str | None = None,
) -> tuple[list[RunRow], str | None, int]:
    """Cursor-paginated, filterable research library query strictly scoped to profile_id."""
    filters = [RunRow.profile_id == profile_id, RunRow.deleted_at.is_(None)]
    if status_filter:
        filters.append(RunRow.status == status_filter)
    if mode_filter:
        filters.append(RunRow.mode == mode_filter)
    if country_filter:
        filters.append(RunRow.country_code == country_filter.lower())
    if date_from:
        filters.append(RunRow.created_at >= date_from)
    if date_to:
        filters.append(RunRow.created_at <= date_to)
    if query_text and query_text.strip():
        like = f"%{query_text.strip()}%"
        filters.append(
            or_(
                RunRow.title.ilike(like),
                RunRow.request_text.ilike(like),
                RunRow.effective_role.ilike(like),
                RunRow.normalized_location.ilike(like),
            )
        )

    total_res = await session.execute(select(func.count(RunRow.id)).where(and_(*filters)))
    total_matching = int(total_res.scalar_one() or 0)

    page_filters = list(filters)
    if cursor:
        try:
            c_pinned, c_created, c_id = _decode_cursor(cursor)
            page_filters.append(
                or_(
                    RunRow.pinned < c_pinned,
                    and_(RunRow.pinned == c_pinned, RunRow.created_at < c_created),
                    and_(
                        RunRow.pinned == c_pinned,
                        RunRow.created_at == c_created,
                        RunRow.id < c_id,
                    ),
                )
            )
        except Exception as exc:
            raise RepositoryError("invalid_cursor", "Invalid pagination cursor.", 400) from exc

    stmt = (
        select(RunRow)
        .where(and_(*page_filters))
        .order_by(desc(RunRow.pinned), desc(RunRow.created_at), desc(RunRow.id))
        .limit(limit + 1)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    next_cursor: str | None = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        next_cursor = _encode_cursor(last.pinned, last.created_at, last.id)
    return rows, next_cursor, total_matching


async def delete_run_completely(
    session: AsyncSession,
    profile_id: str,
    run_id: str,
) -> dict[str, int]:
    """Hard-delete a run, its observations, revisions, events, checkpoints and record tombstone."""
    run = await get_run_for_profile(session, profile_id, run_id)
    if run is None:
        raise RepositoryError("run_not_found", "Run not found.", 404)
    thread_id = run.thread_id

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

    # Purge LangGraph PostgreSQL checkpoint tables if initialized (static queries only)
    lg_delete_statements = (
        (
            "checkpoint_writes",
            text("DELETE FROM checkpoint_writes WHERE thread_id = :tid"),
        ),
        (
            "checkpoint_blobs",
            text("DELETE FROM checkpoint_blobs WHERE thread_id = :tid"),
        ),
        (
            "checkpoints",
            text("DELETE FROM checkpoints WHERE thread_id = :tid"),
        ),
    )
    existing_tables_res = await session.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' "
            "AND table_name IN ('checkpoint_writes', 'checkpoint_blobs', 'checkpoints')"
        )
    )
    existing_tables = {str(r[0]) for r in existing_tables_res.all()}
    for tbl_name, del_stmt in lg_delete_statements:
        if tbl_name in existing_tables:
            await session.execute(del_stmt, {"tid": thread_id})

    await session.execute(delete(RunRow).where(RunRow.id == run_id))
    now = _utcnow()
    stmt = pg_insert(DeletionTombstoneRow).values(
        entity_type="run", entity_id=run_id, deleted_at=now
    )
    stmt = stmt.on_conflict_do_update(constraint="uq_tombstone_entity", set_={"deleted_at": now})
    await session.execute(stmt)
    session.add(
        AuditEventRow(
            profile_id=profile_id,
            run_id=None,
            action="run_deleted",
            detail_json={
                "deleted_run_id": run_id,
                "observations_removed": obs_count,
                "revisions_removed": rev_count,
            },
        )
    )
    await session.flush()
    return {"observations_removed": obs_count, "revisions_removed": rev_count}


# ---------------------------------------------------------------------------
# Durable Queue (FOR UPDATE SKIP LOCKED + Lease Fencing)
# ---------------------------------------------------------------------------


async def claim_next_job(
    session: AsyncSession,
    worker_id: str,
    lease_seconds: int = 120,
) -> tuple[JobQueueRow, RunCommandRow] | None:
    """Atomically claim one eligible job using FOR UPDATE SKIP LOCKED."""
    now = _utcnow()
    stmt = (
        select(JobQueueRow)
        .where(
            JobQueueRow.status == "queued",
            JobQueueRow.available_at <= now,
        )
        .order_by(JobQueueRow.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = (await session.execute(stmt)).scalar_one_or_none()
    if job is None:
        return None

    job.status = "claimed"
    job.worker_id = worker_id
    job.claim_token = int(job.claim_token) + 1
    job.attempt_count = int(job.attempt_count) + 1
    job.leased_until = now + timedelta(seconds=lease_seconds)
    job.updated_at = now

    cmd = await session.get(RunCommandRow, job.command_id)
    if cmd is None:
        job.status = "quarantined"
        job.last_error = "Missing associated run_command."
        await session.flush()
        return None
    await session.flush()
    return job, cmd


async def renew_job_lease(
    session: AsyncSession,
    job_id: str,
    claim_token: int,
    lease_seconds: int = 120,
) -> bool:
    """Extend a worker lease only if the claim token still matches."""
    now = _utcnow()
    res = await session.execute(
        update(JobQueueRow)
        .where(
            JobQueueRow.id == job_id,
            JobQueueRow.claim_token == claim_token,
            JobQueueRow.status == "claimed",
        )
        .values(leased_until=now + timedelta(seconds=lease_seconds), updated_at=now)
    )
    return int(cast(CursorResult[Any], res).rowcount or 0) > 0


async def reclaim_expired_leases(session: AsyncSession) -> int:
    """Reclaim jobs whose worker lease expired (after crash or laptop sleep)."""
    now = _utcnow()
    res = await session.execute(
        select(JobQueueRow)
        .where(JobQueueRow.status == "claimed", JobQueueRow.leased_until < now)
        .with_for_update(skip_locked=True)
    )
    expired = list(res.scalars().all())
    reclaimed = 0
    for job in expired:
        if job.attempt_count >= job.max_attempts:
            job.status = "quarantined"
            job.last_error = "Exceeded max retry attempts after worker lease expiry."
            await session.execute(
                update(RunRow)
                .where(RunRow.id == job.run_id, RunRow.status.in_(["queued", "running"]))
                .values(
                    status="failed",
                    current_stage="quarantined",
                    error_code="worker_retry_exhausted",
                    error_message="Job exceeded retry limit after repeated worker interruptions.",
                    recovery_action="Inspect diagnostics and retry or duplicate the run.",
                    updated_at=now,
                )
            )
        else:
            job.status = "queued"
            job.worker_id = None
            job.leased_until = None
            job.available_at = now
            job.updated_at = now
            reclaimed += 1
    await session.flush()
    return reclaimed


async def upsert_worker_heartbeat(
    session: AsyncSession,
    worker_id: str,
    active_jobs: int,
    metadata: dict[str, Any] | None = None,
) -> None:
    now = _utcnow()
    stmt = pg_insert(WorkerHeartbeatRow).values(
        worker_id=worker_id,
        status="healthy",
        active_jobs=active_jobs,
        last_heartbeat_at=now,
        metadata_json=metadata or {},
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["worker_id"],
        set_={
            "status": "healthy",
            "active_jobs": active_jobs,
            "last_heartbeat_at": now,
            "metadata_json": metadata or {},
        },
    )
    await session.execute(stmt)


# ---------------------------------------------------------------------------
# Source Observations, Extractions, Search Attempts & Revisions
# ---------------------------------------------------------------------------


async def upsert_source_observation(
    session: AsyncSession,
    run_id: str,
    posting_id: str,
    source_provider: str,
    provider_posting_id: str,
    query_fingerprint: str,
    query_variant: str,
    query_round: int,
    page_number: int,
    content_hash: str,
    normalized_json: dict[str, Any],
    snippet_text: str | None,
) -> None:
    stmt = pg_insert(SourceObservationRow).values(
        run_id=run_id,
        posting_id=posting_id,
        source_provider=source_provider,
        provider_posting_id=provider_posting_id,
        query_fingerprint=query_fingerprint,
        query_variant=query_variant,
        query_round=query_round,
        page_number=page_number,
        content_hash=content_hash,
        normalized_json=normalized_json,
        snippet_text=snippet_text,
    )
    stmt = stmt.on_conflict_do_nothing(constraint="uq_source_obs_run_provider_pid")
    await session.execute(stmt)


async def upsert_posting_extraction(
    session: AsyncSession,
    run_id: str,
    posting_id: str,
    extraction_version: str,
    status: str,
    extraction_json: dict[str, Any],
) -> None:
    stmt = pg_insert(PostingExtractionRow).values(
        run_id=run_id,
        posting_id=posting_id,
        extraction_version=extraction_version,
        status=status,
        extraction_json=extraction_json,
    )
    stmt = stmt.on_conflict_do_update(
        constraint="uq_extraction_run_posting_ver",
        set_={"status": status, "extraction_json": extraction_json},
    )
    await session.execute(stmt)


async def get_recorded_search_attempt(
    session: AsyncSession,
    run_id: str,
    fingerprint: str,
) -> dict[str, Any] | None:
    res = await session.execute(
        select(SearchAttemptRow).where(
            SearchAttemptRow.run_id == run_id,
            SearchAttemptRow.fingerprint == fingerprint,
        )
    )
    row = res.scalar_one_or_none()
    return dict(row.attempt_json) if row is not None else None


async def record_search_attempt(
    session: AsyncSession,
    run_id: str,
    call_id: str,
    fingerprint: str,
    attempt_json: dict[str, Any],
) -> None:
    stmt = pg_insert(SearchAttemptRow).values(
        run_id=run_id,
        call_id=call_id,
        fingerprint=fingerprint,
        attempt_json=attempt_json,
    )
    stmt = stmt.on_conflict_do_nothing(constraint="uq_search_attempts_run_fingerprint")
    await session.execute(stmt)


async def save_brief_revision(
    session: AsyncSession,
    run_id: str,
    revision_number: int,
    brief_json: dict[str, Any],
    provenance_fingerprint: str,
    parent_revision_number: int | None = None,
    diff_summary: list[str] | None = None,
) -> BriefRevisionRow:
    """Persist an immutable brief revision (idempotent on unique (run_id, revision_number))."""
    existing = await session.execute(
        select(BriefRevisionRow).where(
            BriefRevisionRow.run_id == run_id,
            BriefRevisionRow.revision_number == revision_number,
        )
    )
    found = existing.scalar_one_or_none()
    if found is not None:
        return found

    row = BriefRevisionRow(
        run_id=run_id,
        revision_number=revision_number,
        parent_revision_number=parent_revision_number,
        approval_status="unapproved",
        brief_json=brief_json,
        diff_summary_json=diff_summary or [],
        provenance_fingerprint=provenance_fingerprint,
    )
    session.add(row)
    await session.flush()
    return row


async def get_brief_revision(
    session: AsyncSession,
    run_id: str,
    revision_number: int,
) -> BriefRevisionRow | None:
    res = await session.execute(
        select(BriefRevisionRow).where(
            BriefRevisionRow.run_id == run_id,
            BriefRevisionRow.revision_number == revision_number,
        )
    )
    return res.scalar_one_or_none()


async def list_brief_revisions(
    session: AsyncSession,
    run_id: str,
) -> list[BriefRevisionRow]:
    res = await session.execute(
        select(BriefRevisionRow)
        .where(BriefRevisionRow.run_id == run_id)
        .order_by(BriefRevisionRow.revision_number.asc())
    )
    return list(res.scalars().all())


async def approve_brief_revision(
    session: AsyncSession,
    profile_id: str,
    run_id: str,
    revision_number: int,
    reviewer_note: str | None = None,
) -> BriefRevisionRow:
    rev = await get_brief_revision(session, run_id, revision_number)
    if rev is None:
        raise RepositoryError("revision_not_found", "Brief revision not found.", 404)
    if rev.evidence_expired:
        raise RepositoryError(
            "evidence_expired",
            "Cannot approve a revision whose source evidence has expired.",
            status_code=409,
        )
    now = _utcnow()
    rev.approval_status = "approved"
    rev.approved_at = now
    rev.reviewer_note = reviewer_note
    # Reflect approval inside stored brief metadata
    updated_brief = dict(rev.brief_json)
    meta = dict(updated_brief.get("metadata", {}))
    meta["approval_status"] = "approved"
    meta["approved_at_utc"] = now.isoformat()
    updated_brief["metadata"] = meta
    rev.brief_json = updated_brief
    session.add(
        AuditEventRow(
            profile_id=profile_id,
            run_id=run_id,
            action="revision_approved",
            detail_json={"revision_number": revision_number},
        )
    )
    await session.flush()
    return rev


async def invalidate_prior_approvals(session: AsyncSession, run_id: str) -> None:
    """Invalidate earlier approvals when a new corrected revision is created."""
    revs = await list_brief_revisions(session, run_id)
    for rev in revs:
        if rev.approval_status == "approved":
            rev.approval_status = "invalidated"
            updated_brief = dict(rev.brief_json)
            meta = dict(updated_brief.get("metadata", {}))
            meta["approval_status"] = "invalidated"
            updated_brief["metadata"] = meta
            rev.brief_json = updated_brief
    await session.flush()


async def record_usage_entry(
    session: AsyncSession,
    run_id: str,
    profile_id: str,
    mode: str,
    model_id: str,
    stage: str,
    provider_calls: int = 0,
    model_calls: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    estimated_cost_usd: float | None = None,
    latency_ms: int = 0,
    schema_failed: bool = False,
    retries_used: int = 0,
) -> UsageLedgerRow:
    row = UsageLedgerRow(
        run_id=run_id,
        profile_id=profile_id,
        mode=mode,
        model_id=model_id,
        stage=stage,
        provider_calls=provider_calls,
        model_calls=model_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_usd=estimated_cost_usd,
        latency_ms=latency_ms,
        schema_failed=schema_failed,
        retries_used=retries_used,
    )
    session.add(row)
    await session.flush()
    return row


async def get_daily_live_spend_usd(session: AsyncSession, profile_id: str) -> float:
    start_of_day = _utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    res = await session.execute(
        select(func.coalesce(func.sum(UsageLedgerRow.estimated_cost_usd), 0.0)).where(
            UsageLedgerRow.profile_id == profile_id,
            UsageLedgerRow.mode == "live_research",
            UsageLedgerRow.created_at >= start_of_day,
        )
    )
    return float(res.scalar_one() or 0.0)


# ---------------------------------------------------------------------------
# Retention, Expiry, Purge & Restore Tombstone Reapplication
# ---------------------------------------------------------------------------


async def purge_expired_data(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Enforce snippet TTL (7d), abandoned pause expiry (72h), and run retention (30d)."""
    ts = now or _utcnow()

    # 1. Expire abandoned pauses
    paused_res = await session.execute(
        select(RunRow).where(
            RunRow.status.in_(["awaiting_answers", "awaiting_approval"]),
            RunRow.pause_expires_at.is_not(None),
            RunRow.pause_expires_at <= ts,
        )
    )
    expired_pauses = list(paused_res.scalars().all())
    for run in expired_pauses:
        run.status = "expired"
        run.current_stage = "expired"
        run.pending_interrupt_id = None
        run.pending_interrupt_kind = None
        run.updated_at = ts

    # 2. Purge expired source snippets (7d default) & mark revisions evidence_expired=True
    snippet_runs_res = await session.execute(
        select(RunRow).where(
            RunRow.snippet_expires_at.is_not(None),
            RunRow.snippet_expires_at <= ts,
        )
    )
    snippet_expired_runs = list(snippet_runs_res.scalars().all())
    snippets_purged = 0
    for run in snippet_expired_runs:
        upd = await session.execute(
            update(SourceObservationRow)
            .where(
                SourceObservationRow.run_id == run.id,
                SourceObservationRow.snippet_text.is_not(None),
            )
            .values(snippet_text=None, snippet_purged_at=ts)
        )
        snippets_purged += int(cast(CursorResult[Any], upd).rowcount or 0)

        # Redact snippets inside stored brief revisions and mark evidence_expired
        revs = await list_brief_revisions(session, run.id)
        for rev in revs:
            if not rev.evidence_expired:
                rev.evidence_expired = True
                brief = dict(rev.brief_json)
                meta = dict(brief.get("metadata", {}))
                meta["evidence_expired"] = True
                meta["replayable"] = False
                brief["metadata"] = meta
                ev = dict(brief.get("evidence", {}))
                postings = dict(ev.get("postings", {}))
                for pid, pdata in list(postings.items()):
                    cleaned = dict(pdata)
                    cleaned["snippet_excerpt"] = None
                    cleaned["snippet_expired"] = True
                    postings[pid] = cleaned
                ev["postings"] = postings
                brief["evidence"] = ev
                rev.brief_json = brief

    # 3. Remove fully expired runs past run retention window (30d default)
    expired_runs_res = await session.execute(
        select(RunRow).where(RunRow.expires_at.is_not(None), RunRow.expires_at <= ts)
    )
    expired_runs = list(expired_runs_res.scalars().all())
    runs_purged = 0
    for run in expired_runs:
        await delete_run_completely(session, run.profile_id, run.id)
        runs_purged += 1

    await session.flush()
    return {
        "expired_pauses": len(expired_pauses),
        "snippets_purged": snippets_purged,
        "runs_purged": runs_purged,
    }


async def reapply_post_restore_hygiene(
    session: AsyncSession,
    external_tombstones: list[dict[str, str]] | None = None,
) -> dict[str, int]:
    """After backup restore: revoke sessions, cancel billable jobs, reapply tombstones."""
    now = _utcnow()
    # Revoke every session so restored backups require fresh authentication
    sess_res = await session.execute(
        update(SessionRow).where(SessionRow.revoked_at.is_(None)).values(revoked_at=now)
    )
    # Cancel any queued/claimed jobs so restore NEVER auto-replays billable commands
    job_res = await session.execute(
        update(JobQueueRow)
        .where(JobQueueRow.status.in_(["queued", "claimed"]))
        .values(
            status="cancelled",
            last_error="Cancelled during backup restore safety hygiene.",
            updated_at=now,
        )
    )
    tombstones_applied = 0
    if external_tombstones:
        for t in external_tombstones:
            if t.get("entity_type") == "run" and t.get("entity_id"):
                run = await session.get(RunRow, t["entity_id"])
                if run is not None:
                    await delete_run_completely(session, run.profile_id, run.id)
                    tombstones_applied += 1
            elif t.get("entity_type") == "reviewer_invite" and t.get("entity_id"):
                inv = await session.get(ReviewerInviteRow, t["entity_id"])
                if inv is not None and inv.revoked_at is None:
                    await revoke_reviewer_invite(session, inv.id)
                    tombstones_applied += 1
    purge_stats = await purge_expired_data(session, now=now)
    await session.flush()
    return {
        "sessions_revoked": int(cast(CursorResult[Any], sess_res).rowcount or 0),
        "queued_jobs_cancelled": int(cast(CursorResult[Any], job_res).rowcount or 0),
        "tombstones_applied": tombstones_applied,
        **purge_stats,
    }


async def count_profile_runs(session: AsyncSession, profile_id: str) -> int:
    res = await session.execute(
        select(func.count(RunRow.id)).where(
            RunRow.profile_id == profile_id, RunRow.deleted_at.is_(None)
        )
    )
    return int(res.scalar_one() or 0)


async def get_recent_corrections(session: AsyncSession, run_id: str) -> list[HumanCorrectionRow]:
    res = await session.execute(
        select(HumanCorrectionRow)
        .where(HumanCorrectionRow.run_id == run_id)
        .order_by(HumanCorrectionRow.created_at.asc())
    )
    return list(res.scalars().all())
