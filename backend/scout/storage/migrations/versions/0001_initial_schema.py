"""Initial schema for Talent Market Scout persistence, queue, revisions and audit logs.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-13 18:20:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "profiles",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("is_owner", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "setup_codes",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("code_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "sessions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "profile_id",
            sa.String(64),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("csrf_token", sa.String(128), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sessions_profile_id", "sessions", ["profile_id"])

    op.create_table(
        "runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "profile_id",
            sa.String(64),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("parent_run_id", sa.String(64), nullable=True),
        sa.Column("thread_id", sa.String(64), nullable=False, unique=True),
        sa.Column("graph_version", sa.String(32), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("request_text", sa.Text(), nullable=False),
        sa.Column("constraints_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("mode", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("current_stage", sa.String(64), nullable=False, server_default="queued"),
        sa.Column("last_checkpoint_node", sa.String(64), nullable=True),
        sa.Column("pending_interrupt_id", sa.String(128), nullable=True),
        sa.Column("pending_interrupt_kind", sa.String(32), nullable=True),
        sa.Column(
            "pending_questions_json", postgresql.JSONB(), nullable=False, server_default="[]"
        ),
        sa.Column("proposed_plan_json", postgresql.JSONB(), nullable=True),
        sa.Column("qa_history_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column(
            "applied_preferences_json", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
        sa.Column("effective_role", sa.String(160), nullable=True),
        sa.Column("normalized_location", sa.String(160), nullable=True),
        sa.Column("country_code", sa.String(8), nullable=True),
        sa.Column("latest_revision_number", sa.Integer(), nullable=True),
        sa.Column("relevant_count", sa.Integer(), nullable=True),
        sa.Column("hiring_outlook", sa.String(32), nullable=True),
        sa.Column("last_applied_command_id", sa.String(64), nullable=True),
        sa.Column("last_claim_token", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("recovery_action", sa.Text(), nullable=True),
        sa.Column("retry_cost_warning", sa.Text(), nullable=True),
        sa.Column("usage_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("snippet_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pause_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_runs_profile_created", "runs", ["profile_id", "pinned", "created_at", "id"]
    )
    op.create_index("ix_runs_profile_status", "runs", ["profile_id", "status"])
    op.create_index("ix_runs_profile_mode", "runs", ["profile_id", "mode"])

    op.create_table(
        "run_commands",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "profile_id",
            sa.String(64),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("command_type", sa.String(32), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("body_hash", sa.String(128), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("receipt_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(32), nullable=False, server_default="accepted"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "profile_id", "command_type", "idempotency_key", name="uq_run_commands_idempotency"
        ),
    )
    op.create_index("ix_run_commands_run_id", "run_commands", ["run_id"])

    op.create_table(
        "run_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("stage", sa.String(64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("detail_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "seq", name="uq_run_events_run_seq"),
    )
    op.create_index("ix_run_events_run_seq", "run_events", ["run_id", "seq"])

    op.create_table(
        "job_queue",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "command_id",
            sa.String(64),
            sa.ForeignKey("run_commands.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("thread_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="queued"),
        sa.Column("claim_token", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("worker_id", sa.String(128), nullable=True),
        sa.Column("leased_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_job_queue_run_id", "job_queue", ["run_id"])
    op.create_index("ix_job_queue_thread_id", "job_queue", ["thread_id"])
    op.create_index("ix_job_queue_status_available", "job_queue", ["status", "available_at"])

    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(128), primary_key=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="healthy"),
        sa.Column("active_jobs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False, server_default="{}"),
    )

    op.create_table(
        "source_observations",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("posting_id", sa.String(128), nullable=False),
        sa.Column("source_provider", sa.String(64), nullable=False),
        sa.Column("provider_posting_id", sa.String(128), nullable=False),
        sa.Column("query_fingerprint", sa.String(128), nullable=False),
        sa.Column("query_variant", sa.String(160), nullable=False, server_default=""),
        sa.Column("query_round", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("page_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("content_hash", sa.String(128), nullable=False),
        sa.Column("normalized_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("snippet_text", sa.Text(), nullable=True),
        sa.Column("snippet_purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "run_id",
            "source_provider",
            "provider_posting_id",
            name="uq_source_obs_run_provider_pid",
        ),
    )
    op.create_index("ix_source_obs_run_posting", "source_observations", ["run_id", "posting_id"])

    op.create_table(
        "posting_extractions",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("posting_id", sa.String(128), nullable=False),
        sa.Column("extraction_version", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="ok"),
        sa.Column("extraction_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "run_id", "posting_id", "extraction_version", name="uq_extraction_run_posting_ver"
        ),
    )

    op.create_table(
        "search_attempts",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("call_id", sa.String(128), nullable=False),
        sa.Column("fingerprint", sa.String(128), nullable=False),
        sa.Column("attempt_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "fingerprint", name="uq_search_attempts_run_fingerprint"),
    )

    op.create_table(
        "brief_revisions",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("parent_revision_number", sa.Integer(), nullable=True),
        sa.Column("approval_status", sa.String(32), nullable=False, server_default="unapproved"),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewer_note", sa.Text(), nullable=True),
        sa.Column("brief_json", postgresql.JSONB(), nullable=False),
        sa.Column("diff_summary_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("provenance_fingerprint", sa.String(128), nullable=False),
        sa.Column(
            "evidence_expired", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "revision_number", name="uq_brief_revisions_run_rev"),
    )
    op.create_index("ix_brief_revisions_run_rev", "brief_revisions", ["run_id", "revision_number"])

    op.create_table(
        "human_corrections",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("base_revision_number", sa.Integer(), nullable=False),
        sa.Column("target_revision_number", sa.Integer(), nullable=False),
        sa.Column("posting_id", sa.String(128), nullable=False),
        sa.Column("before_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("after_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("source_reference", sa.String(240), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("analyst_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_human_corrections_run_id", "human_corrections", ["run_id"])

    op.create_table(
        "usage_ledger",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(64),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "profile_id",
            sa.String(64),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mode", sa.String(32), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("stage", sa.String(64), nullable=False),
        sa.Column("provider_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("model_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("schema_failed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("retries_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_usage_ledger_run_id", "usage_ledger", ["run_id"])
    op.create_index("ix_usage_ledger_profile_id", "usage_ledger", ["profile_id"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("profile_id", sa.String(64), nullable=True),
        sa.Column("run_id", sa.String(64), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("detail_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_events_profile_id", "audit_events", ["profile_id"])
    op.create_index("ix_audit_events_run_id", "audit_events", ["run_id"])

    op.create_table(
        "deletion_tombstones",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.String(128), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("entity_type", "entity_id", name="uq_tombstone_entity"),
    )


def downgrade() -> None:
    op.drop_table("deletion_tombstones")
    op.drop_table("audit_events")
    op.drop_table("usage_ledger")
    op.drop_table("human_corrections")
    op.drop_table("brief_revisions")
    op.drop_table("search_attempts")
    op.drop_table("posting_extractions")
    op.drop_table("source_observations")
    op.drop_table("worker_heartbeats")
    op.drop_table("job_queue")
    op.drop_table("run_events")
    op.drop_table("run_commands")
    op.drop_table("runs")
    op.drop_table("sessions")
    op.drop_table("setup_codes")
    op.drop_table("profiles")
