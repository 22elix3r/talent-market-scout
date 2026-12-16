"""FastAPI REST request/response contracts (used to generate the typed TypeScript client)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from scout.contracts.brief import MarketBrief, RunMode
from scout.contracts.graph_io import ClarifyingQuestion, PlanEdit, SearchPlan
from scout.contracts.provider import CountryCode, CurrencyCode, LiveJobsProviderId

RunStatus = Literal[
    "queued",
    "running",
    "awaiting_answers",
    "awaiting_approval",
    "completed",
    "partial",
    "insufficient_evidence",
    "retryable_error",
    "failed",
    "cancelled",
    "expired",
]


class ApiErrorResponse(BaseModel):
    """Structured safe error returned by all API endpoints."""

    model_config = ConfigDict(extra="forbid")

    error_code: str
    message: str
    recovery_action: str
    correlation_id: str
    details: dict[str, object] | None = None


class ReviewerInviteBudgetSummary(BaseModel):
    """Scoped reviewer invitation budget and expiry returned to an active reviewer session."""

    model_config = ConfigDict(extra="forbid")

    invite_id: str
    label: str
    max_live_runs: int
    live_runs_used: int
    remaining_live_runs: int
    expires_at_utc: datetime


class AuthStatusResponse(BaseModel):
    """Current authentication, owner setup state, and optional reviewer invitation summary."""

    model_config = ConfigDict(extra="forbid")

    owner_initialized: bool
    authenticated: bool
    profile_id: str | None = None
    username: str | None = None
    csrf_token: str | None = None
    role: Literal["owner", "reviewer"] | None = None
    is_owner: bool = False
    reviewer_invite: ReviewerInviteBudgetSummary | None = None


class CreateReviewerInviteRequest(BaseModel):
    """Owner request to generate an expiring, budgeted reviewer invitation link."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="Recruiter review", min_length=2, max_length=120)
    max_live_runs: int = Field(default=0, ge=0, le=10000)
    ttl_hours: int = Field(default=168, ge=1, le=720)
    max_sessions: int = Field(default=25, ge=1, le=200)


class ReviewerInviteItem(BaseModel):
    """Sanitized invitation record visible to the workspace owner (never exposes raw token)."""

    model_config = ConfigDict(extra="forbid")

    invite_id: str
    label: str
    status: Literal["active", "expired", "revoked"]
    max_live_runs: int
    live_runs_used: int
    remaining_live_runs: int
    max_sessions: int
    sessions_created: int
    created_at_utc: datetime
    expires_at_utc: datetime
    revoked_at_utc: datetime | None = None


class CreateReviewerInviteResponse(BaseModel):
    """One-time response carrying the shareable reviewer link immediately after creation."""

    model_config = ConfigDict(extra="forbid")

    invite: ReviewerInviteItem
    invite_url: str
    reviewer_invites_enabled: bool


class LiveSampleSummary(BaseModel):
    """Metadata summary for a bundled genuine live sample brief."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str
    label: str
    title: str
    request_text: str
    effective_role: str
    normalized_location: str
    country_code: str
    live_provider: LiveJobsProviderId | None = None
    source_name: str
    collected_at_utc: datetime
    relevant_count: int
    comparable_pay_count: int
    hiring_outlook: str
    qa_count: int
    summary: str


class LiveSampleDetailResponse(BaseModel):
    """Read-only genuine live sample brief with verified integrity report."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str
    label: str
    request: dict[str, object]
    qa: list[dict[str, object]]
    brief: MarketBrief
    integrity: IntegrityCheckResult


class AuthSetupRequest(BaseModel):
    """Initialize local owner account using the terminal one-time setup code."""

    model_config = ConfigDict(extra="forbid")

    setup_code: str = Field(min_length=4, max_length=64)
    username: str = Field(default="owner", min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class AuthLoginRequest(BaseModel):
    """Authenticate local owner session."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)


def _clean_keyword_list(raw: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw:
        val = item.strip()
        if not val:
            continue
        key = val.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(val[:60])
    return cleaned[:10]


class CreateRunRequest(BaseModel):
    """Start a new talent market research run via structured role/location or free-text request."""

    model_config = ConfigDict(extra="forbid")

    request_text: str | None = Field(default=None, min_length=2, max_length=500)
    role: str | None = Field(default=None, min_length=2, max_length=160)
    location: str | None = Field(default=None, min_length=2, max_length=160)
    market_country: CountryCode | None = None
    seniority: Literal["intern", "junior", "mid", "senior", "lead", "staff", "manager", "any"] = (
        "any"
    )
    work_mode: Literal["any", "remote", "hybrid", "onsite"] = "any"
    currency: CurrencyCode | None = None
    lookback_days: int | None = Field(default=None, ge=1, le=60)
    include_keywords: list[str] = Field(default_factory=list, max_length=10)
    exclude_keywords: list[str] = Field(default_factory=list, max_length=10)
    review_plan_before_search: bool | None = None
    mode: RunMode = "offline_demo"
    live_provider: LiveJobsProviderId | None = None
    live_disclosure_acknowledged: bool = False
    idempotency_key: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=140)

    @field_validator("include_keywords", "exclude_keywords")
    @classmethod
    def _normalize_keywords(cls, values: list[str]) -> list[str]:
        return _clean_keyword_list(values)

    @model_validator(mode="after")
    def _validate_request_inputs(self) -> CreateRunRequest:
        role_c = self.role.strip() if self.role else None
        loc_c = self.location.strip() if self.location else None
        text_c = self.request_text.strip() if self.request_text else None
        self.role = role_c or None
        self.location = loc_c or None
        if self.role and self.location:
            self.request_text = text_c or f"{self.role} — {self.location}"
        elif text_c:
            self.request_text = text_c
        else:
            raise ValueError(
                "Provide both role and location, or supply a hiring request_text."
            )
        return self


class DuplicateRunRequest(BaseModel):
    """Clone an existing run into a new thread with optionally edited constraints."""

    model_config = ConfigDict(extra="forbid")

    request_text: str | None = Field(default=None, min_length=2, max_length=500)
    role: str | None = Field(default=None, min_length=2, max_length=160)
    location: str | None = Field(default=None, min_length=2, max_length=160)
    market_country: CountryCode | None = None
    seniority: (
        Literal["intern", "junior", "mid", "senior", "lead", "staff", "manager", "any"] | None
    ) = None
    work_mode: Literal["any", "remote", "hybrid", "onsite"] | None = None
    currency: CurrencyCode | None = None
    lookback_days: int | None = Field(default=None, ge=1, le=60)
    include_keywords: list[str] | None = Field(default=None, max_length=10)
    exclude_keywords: list[str] | None = Field(default=None, max_length=10)
    review_plan_before_search: bool | None = None
    mode: RunMode | None = None
    live_provider: LiveJobsProviderId | None = None
    live_disclosure_acknowledged: bool = False

    @field_validator("include_keywords", "exclude_keywords")
    @classmethod
    def _normalize_optional_keywords(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        return _clean_keyword_list(values)


class RenameRunRequest(BaseModel):
    """Rename or pin/unpin a saved run in the library."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=140)
    pinned: bool | None = None


class ResumeRunRequest(BaseModel):
    """Resume a paused run at either the clarification or plan-review interrupt."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    interrupt_id: str = Field(min_length=1, max_length=128)
    answers: dict[str, str] | None = None
    plan_edit: PlanEdit | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class RetryRunRequest(BaseModel):
    """Retry a failed/retryable run after confirming potential additional cost."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    acknowledge_additional_cost: bool = False
    idempotency_key: str | None = Field(default=None, max_length=128)


class RunEventPayload(BaseModel):
    """Sequenced durable stage event for SSE streaming and polling."""

    model_config = ConfigDict(extra="forbid")

    seq: int
    run_id: str
    stage: str
    message: str
    detail: dict[str, object] = Field(default_factory=dict)
    created_at_utc: datetime


class RevisionSummary(BaseModel):
    """Metadata for one immutable brief revision."""

    model_config = ConfigDict(extra="forbid")

    revision_number: int
    parent_revision_number: int | None = None
    approval_status: Literal["unapproved", "approved", "invalidated"]
    approved_at_utc: datetime | None = None
    created_at_utc: datetime
    correction_count: int = 0
    diff_summary: list[str] = Field(default_factory=list)


class RunSummaryResponse(BaseModel):
    """Compact row for the Research Library."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    parent_run_id: str | None = None
    title: str
    request_text: str
    effective_role: str | None = None
    normalized_location: str | None = None
    country_code: str | None = None
    mode: RunMode
    live_provider: LiveJobsProviderId | None = None
    status: RunStatus
    pinned: bool = False
    version: int
    current_stage: str
    latest_revision_number: int | None = None
    relevant_count: int | None = None
    hiring_outlook: str | None = None
    created_at_utc: datetime
    updated_at_utc: datetime
    expires_at_utc: datetime | None = None


class RunListResponse(BaseModel):
    """Cursor-paginated research library list."""

    model_config = ConfigDict(extra="forbid")

    items: list[RunSummaryResponse]
    next_cursor: str | None = None
    total_matching: int


class RunDetailResponse(BaseModel):
    """Full run state snapshot safe for the browser."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    parent_run_id: str | None = None
    title: str
    request_text: str
    constraints: dict[str, object]
    mode: RunMode
    live_provider: LiveJobsProviderId | None = None
    status: RunStatus
    pinned: bool
    version: int
    current_stage: str
    last_checkpoint_node: str | None = None
    pending_interrupt_id: str | None = None
    pending_interrupt_kind: Literal["clarification", "plan_review"] | None = None
    pending_questions: list[ClarifyingQuestion] = Field(default_factory=list)
    proposed_plan: SearchPlan | None = None
    qa_history: list[dict[str, object]] = Field(default_factory=list)
    applied_preferences: dict[str, object] = Field(default_factory=dict)
    progress_events: list[RunEventPayload] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    recovery_action: str | None = None
    retry_cost_warning: str | None = None
    revisions: list[RevisionSummary] = Field(default_factory=list)
    latest_brief: MarketBrief | None = None
    usage: dict[str, object] = Field(default_factory=dict)
    created_at_utc: datetime
    updated_at_utc: datetime
    expires_at_utc: datetime | None = None


class EvidencePageResponse(BaseModel):
    """Paged supporting records filtered by fact and inclusion status."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    revision_number: int
    fact_id: str | None = None
    fact: dict[str, object] | None = None
    status_filter: str | None = None
    total_count: int
    offset: int
    limit: int
    items: list[dict[str, object]]


class CorrectionItem(BaseModel):
    """Single anchored analyst override applied to a posting to build a new revision."""

    model_config = ConfigDict(extra="forbid")

    posting_id: str
    override_inclusion: Literal["included", "excluded", "uncertain"] | None = None
    override_skills_add: list[str] = Field(default_factory=list)
    override_skills_remove: list[str] = Field(default_factory=list)
    override_annual_pay: float | None = Field(default=None, gt=0)
    override_pay_currency: CurrencyCode | None = None
    override_pay_exclude_reason: str | None = None
    source_reference: str = Field(min_length=2, max_length=200)
    reason: str = Field(min_length=5, max_length=300)


class CreateCorrectionRevisionRequest(BaseModel):
    """Recompute a new immutable brief revision from anchored human corrections."""

    model_config = ConfigDict(extra="forbid")

    base_revision_number: int = Field(ge=1)
    corrections: list[CorrectionItem] = Field(min_length=1, max_length=50)
    analyst_note: str | None = Field(default=None, max_length=400)


class ApproveRevisionRequest(BaseModel):
    """Record explicit review approval against a specific revision number."""

    model_config = ConfigDict(extra="forbid")

    reviewer_note: str | None = Field(default=None, max_length=300)


class ExportPreviewResponse(BaseModel):
    """Redaction and attribution preview before downloading an export."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    revision_number: int
    audience: Literal["assessment_full", "client_handoff"]
    allowed: bool
    blocking_reason: str | None = None
    approval_status: str
    mode: RunMode
    attribution: str
    redactions_applied: list[str]
    warnings: list[str]


class CompareMetricDelta(BaseModel):
    """Single row in a side-by-side comparison of two saved brief revisions."""

    model_config = ConfigDict(extra="forbid")

    metric_name: str
    left_display: str
    right_display: str
    delta_display: str | None = None
    comparable: bool
    suppression_reason: str | None = None


class BriefComparisonResponse(BaseModel):
    """Side-by-side comparison of two saved revisions with strict comparability checks."""

    model_config = ConfigDict(extra="forbid")

    left_run_id: str
    left_revision: int
    right_run_id: str
    right_revision: int
    left_summary: dict[str, object]
    right_summary: dict[str, object]
    compatibility_warnings: list[str]
    metrics: list[CompareMetricDelta]
    shared_skills: list[dict[str, object]]
    caveat: str


class PreferenceSet(BaseModel):
    """Profile-scoped preferences persisted in the LangGraph PostgreSQL Store."""

    model_config = ConfigDict(extra="forbid")

    remember_currency: bool = False
    default_currency: CurrencyCode | None = None
    remember_lookback_days: bool = False
    default_lookback_days: int | None = Field(default=None, ge=1, le=60)
    remember_review_plan: bool = False
    review_plan_before_search: bool | None = None
    updated_at_utc: datetime | None = None


class PreferenceUpdateRequest(BaseModel):
    """Explicit opt-in preference updates (never stores free-form prompts)."""

    model_config = ConfigDict(extra="forbid")

    remember_currency: bool = False
    default_currency: CurrencyCode | None = None
    remember_lookback_days: bool = False
    default_lookback_days: int | None = Field(default=None, ge=1, le=60)
    remember_review_plan: bool = False
    review_plan_before_search: bool | None = None


class DiagnosticsResponse(BaseModel):
    """Authenticated sanitized local operator diagnostics."""

    model_config = ConfigDict(extra="forbid")

    generated_at_utc: datetime
    database_ready: bool
    migration_head: str
    worker_alive: bool
    worker_last_heartbeat_utc: datetime | None = None
    worker_active_jobs: int
    queue_depth: int
    oldest_queued_seconds: float | None = None
    free_disk_mb: float
    total_runs: int
    active_runs: int
    stage_latency_ms_avg: dict[str, float]
    retry_counts: dict[str, int]
    schema_failure_count: int
    source_coverage_summary: dict[str, float]
    usage_summary: dict[str, object]
    pricing_metadata: dict[str, object]
    mode_config: dict[str, object]


class IntegrityCheckResult(BaseModel):
    """Pre-export independent verification proving every headline metric matches stored evidence."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    checked_at_utc: datetime
    checks_run: list[str]
    discrepancies: list[str] = Field(default_factory=list)
    verified_counts: dict[str, int] = Field(default_factory=dict)


class DraftJDCompareRequest(BaseModel):
    """Client draft job ad submitted for market comparison against a completed brief."""

    model_config = ConfigDict(extra="forbid")

    draft_title: str = Field(min_length=2, max_length=160)
    draft_text: str = Field(min_length=10, max_length=8000)
    offered_pay_min: float | None = Field(default=None, gt=0)
    offered_pay_max: float | None = Field(default=None, gt=0)
    offered_currency: CurrencyCode | None = None
    offered_period: Literal["annual", "monthly", "hourly"] = "annual"


class DraftJDComparisonResponse(BaseModel):
    """Deterministic comparison of a client's draft JD against observed market evidence."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    revision_number: int
    market_role: str
    market_location: str
    title_assessment: dict[str, object]
    pay_assessment: dict[str, object]
    skills_assessment: dict[str, object]
    rewrite_checklist: list[str]
    evidence_fact_ids: list[str]
    caveat: str
