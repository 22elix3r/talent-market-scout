"""Validated MarketBrief contract consumed by the API, UI, JSON, Markdown and PDF renderers."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from scout.contracts.provider import CountryCode, CurrencyCode

RunMode = Literal["offline_demo", "live_research"]
ConfidenceLevel = Literal["High", "Medium", "Low"]
HiringOutlookLabel = Literal["Favourable", "Competitive", "Hard to fill"]
InsightDimension = Literal["demand", "compensation", "skills"]


class BriefMetadata(BaseModel):
    """Versioned provenance, mode, approval and expiry metadata for a brief revision."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str
    method_version: str
    graph_version: str
    prompt_version: str
    model_id: str
    taxonomy_version: str
    provider_id: str | None = None
    provider_contract_version: str
    calculator_version: str
    renderer_version: str
    run_id: str
    revision_number: int = Field(ge=1)
    parent_revision_number: int | None = None
    mode: RunMode
    audience: Literal["assessment_full", "client_handoff"] = "assessment_full"
    approval_status: Literal["unapproved", "approved", "invalidated"] = "unapproved"
    approved_at_utc: datetime | None = None
    generated_at_utc: datetime
    snippet_expires_at_utc: datetime | None = None
    run_expires_at_utc: datetime | None = None
    evidence_expired: bool = False
    provenance_fingerprint: str
    provider_attribution: str
    provider_attribution_url: str
    replayable: bool = True


class BriefScope(BaseModel):
    """Requested vs effective search scope and collection boundaries."""

    model_config = ConfigDict(extra="forbid")

    original_request: str
    requested_role: str
    effective_role: str
    title_variants_searched: list[str]
    requested_location: str
    normalized_location: str
    country_code: CountryCode
    seniority: str
    work_mode: str
    market_country_hint: CountryCode | None = None
    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    currency: CurrencyCode
    currency_source: Literal["explicit_request", "saved_preference", "market_default"]
    source_name: str
    collected_at_utc: datetime
    lookback_days_requested: int
    lookback_days_effective: int
    window_start_utc: datetime
    window_end_utc: datetime
    sort_order: str = "relevance"


class ConfidenceRecord(BaseModel):
    """Transparent per-insight confidence tag with denominator, coverage and reason."""

    model_config = ConfigDict(extra="forbid")

    level: ConfidenceLevel
    support_count: int = Field(ge=0)
    eligible_denominator: int = Field(ge=0)
    coverage_ratio: float = Field(ge=0.0, le=1.0)
    reason: str
    capped_or_downgraded_reason: str | None = None


class InsightItem(BaseModel):
    """Single evidence-backed finding covering demand, compensation or skills."""

    model_config = ConfigDict(extra="forbid")

    insight_id: str
    dimension: InsightDimension
    title: str
    finding: str
    confidence: ConfidenceLevel
    confidence_detail: ConfidenceRecord
    support_count: int = Field(ge=0)
    denominator: int = Field(ge=0)
    support_label: str = Field(
        default="supporting postings",
        description="Explicit label stating what support_count/denominator measures.",
    )
    top_skill_support_count: int | None = Field(
        default=None,
        ge=0,
        description="Populated on skills insights: posting count of the #1 canonical skill.",
    )
    analyzed_with_text_count: int | None = Field(
        default=None,
        ge=0,
        description="Populated on skills insights: relevant postings with usable text analyzed.",
    )
    evidence_key: str
    caveat: str | None = None


class CompensationRecommendation(BaseModel):
    """Recommended salary band when >=5 comparable observations exist."""

    model_config = ConfigDict(extra="forbid")

    available: bool
    currency: CurrencyCode
    period: Literal["annual"] = "annual"
    p25: float | None = None
    median: float | None = None
    p75: float | None = None
    comparable_count: int = Field(ge=0)
    directional_only: bool = True
    evidence_key: str
    explanation: str

    @model_validator(mode="after")
    def validate_band(self) -> CompensationRecommendation:
        if self.available:
            if self.comparable_count < 5:
                raise ValueError("Recommended pay band requires at least 5 comparable postings.")
            if self.p25 is None or self.median is None or self.p75 is None:
                raise ValueError("Available pay band must include p25, median and p75.")
            if not (self.p25 <= self.median <= self.p75):
                raise ValueError("Pay quartiles must satisfy p25 <= median <= p75.")
        else:
            if not self.explanation.strip():
                raise ValueError("Unavailable pay band requires an explicit explanation.")
        return self


class SkillRecommendation(BaseModel):
    """Evidenced canonical skill recommended for the job description."""

    model_config = ConfigDict(extra="forbid")

    canonical_skill: str
    posting_count: int = Field(ge=1)
    eligible_denominator: int = Field(ge=1)
    share: float = Field(ge=0.0, le=1.0)
    confidence: ConfidenceLevel
    evidence_key: str


class Recommendations(BaseModel):
    """Actionable CSM recommendations backed by evidence keys."""

    model_config = ConfigDict(extra="forbid")

    recommended_title: str | None = None
    title_rationale: str
    title_evidence_key: str | None = None
    salary_band: CompensationRecommendation
    top_skills: list[SkillRecommendation] = Field(default_factory=list, max_length=5)
    skills_gap_explanation: str | None = None
    next_steps: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_missing_explanations(self) -> Recommendations:
        if not self.recommended_title and not self.title_rationale.strip():
            raise ValueError("Missing recommended title requires a rationale.")
        if not self.top_skills and not (self.skills_gap_explanation or "").strip():
            raise ValueError("Missing skill recommendations require an explanation.")
        return self


class HiringOutlook(BaseModel):
    """Single anchored hiring-difficulty classification per brief."""

    model_config = ConfigDict(extra="forbid")

    label: HiringOutlookLabel
    reason: str
    confidence: ConfidenceLevel
    is_planning_default: bool = False
    suppressed_in_client_view: bool = False
    supporting_fact_ids: list[str] = Field(min_length=1)


class EmployerSummary(BaseModel):
    """Compact observed employer posting count."""

    model_config = ConfigDict(extra="forbid")

    employer_name: str
    posting_count: int = Field(ge=1)
    share_of_relevant: float = Field(ge=0.0, le=1.0)
    evidence_key: str


class SkillSummaryRow(BaseModel):
    """Ranked skill row with support count and denominator."""

    model_config = ConfigDict(extra="forbid")

    canonical_skill: str
    posting_count: int = Field(ge=1)
    eligible_denominator: int = Field(ge=1)
    share: float = Field(ge=0.0, le=1.0)
    confidence: ConfidenceLevel
    evidence_key: str


class DemandStats(BaseModel):
    """Structured demand block for UI charts and deterministic exports."""

    model_config = ConfigDict(extra="forbid")

    relevant_count: int = Field(ge=0)
    posted_last_7_days: int = Field(ge=0)
    posted_last_30_days: int = Field(ge=0)
    valid_date_denominator: int = Field(ge=0)
    distinct_known_employers: int = Field(ge=0)
    missing_employer_count: int = Field(ge=0)
    top_employers: list[EmployerSummary] = Field(default_factory=list, max_length=5)
    original_scope_relevant_count: int = Field(ge=0)
    expanded_scope_relevant_count: int = Field(ge=0)


class CompensationStats(BaseModel):
    """Structured compensation block with strict separation of disclosed vs comparable."""

    model_config = ConfigDict(extra="forbid")

    currency: CurrencyCode
    period: Literal["annual"] = "annual"
    relevant_count: int = Field(ge=0)
    disclosed_count: int = Field(ge=0)
    disclosure_rate: float = Field(ge=0.0, le=1.0)
    comparable_count: int = Field(ge=0)
    comparable_coverage: float = Field(ge=0.0, le=1.0)
    predicted_excluded_count: int = Field(ge=0)
    other_excluded_count: int = Field(ge=0)
    min_value: float | None = None
    p25: float | None = None
    median: float | None = None
    p75: float | None = None
    max_value: float | None = None
    descriptive_only: bool = False
    unavailable_reason: str | None = None
    annualization_notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_compensation_invariants(self) -> CompensationStats:
        if self.comparable_count > self.disclosed_count:
            raise ValueError("comparable_count cannot exceed disclosed_count.")
        if self.disclosed_count > self.relevant_count:
            raise ValueError("disclosed_count cannot exceed relevant_count.")
        if self.comparable_count > 0:
            if (
                self.min_value is None
                or self.p25 is None
                or self.median is None
                or self.p75 is None
                or self.max_value is None
            ):
                raise ValueError("Comparable pay summary requires min, p25, median, p75, max.")
            if not (self.min_value <= self.p25 <= self.median <= self.p75 <= self.max_value):
                raise ValueError("Pay distribution values must be monotonically non-decreasing.")
        return self


class SkillsStats(BaseModel):
    """Structured skills block showing analyzed denominator and text coverage."""

    model_config = ConfigDict(extra="forbid")

    relevant_count: int = Field(ge=0)
    analyzed_with_text_count: int = Field(ge=0)
    text_coverage: float = Field(ge=0.0, le=1.0)
    snippet_lower_bound_note: str
    ranked_skills: list[SkillSummaryRow] = Field(default_factory=list)


class RunNotes(BaseModel):
    """Complete execution audit trail, reconciliation counts, Q&A, edits and caveats."""

    model_config = ConfigDict(extra="forbid")

    qa_history: list[dict[str, object]] = Field(default_factory=list)
    approved_plan_edits: list[str] = Field(default_factory=list)
    raw_rows_fetched: int = Field(ge=0)
    invalid_rows_dropped: int = Field(ge=0)
    duplicate_rows_collapsed: int = Field(ge=0)
    unique_candidates: int = Field(ge=0)
    relevant_count: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    uncertain_count: int = Field(ge=0)
    unprocessed_count: int = Field(ge=0)
    exclusion_breakdown: dict[str, int] = Field(default_factory=dict)
    expansions_performed: list[str] = Field(default_factory=list)
    expansion_count: int = Field(ge=0, le=2)
    pages_fetched: int = Field(ge=0)
    failed_pages: int = Field(ge=0)
    partial_search: bool = False
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    method_version: str
    analyst_notes: list[str] = Field(default_factory=list)
    client_redaction_applied: bool = False
    execution_trace: list[str] = Field(default_factory=list)
    search_attempts: list[dict[str, object]] = Field(default_factory=list)
    provider_quota_telemetry: dict[str, object] | None = None

    @model_validator(mode="after")
    def validate_reconciliation(self) -> RunNotes:
        expected_raw = (
            self.invalid_rows_dropped + self.duplicate_rows_collapsed + self.unique_candidates
        )
        if self.raw_rows_fetched != expected_raw:
            raise ValueError(
                f"Reconciliation mismatch: raw_rows_fetched ({self.raw_rows_fetched}) != "
                f"invalid ({self.invalid_rows_dropped}) + duplicates "
                f"({self.duplicate_rows_collapsed}) + unique ({self.unique_candidates})."
            )
        expected_candidates = (
            self.relevant_count
            + self.excluded_count
            + self.uncertain_count
            + self.unprocessed_count
        )
        if self.unique_candidates != expected_candidates:
            raise ValueError(
                f"Candidate partition mismatch: unique_candidates ({self.unique_candidates}) != "
                f"relevant ({self.relevant_count}) + excluded ({self.excluded_count}) + "
                f"uncertain ({self.uncertain_count}) + unprocessed ({self.unprocessed_count})."
            )
        return self


class EvidenceFact(BaseModel):
    """Exact formula, value, supporting IDs and exclusion explanations behind a reported number."""

    model_config = ConfigDict(extra="forbid")

    fact_id: str
    label: str
    dimension: Literal["demand", "compensation", "skills", "outlook", "recommendation"]
    formula: str
    value_display: str
    numeric_value: float | int | None = None
    unit: str | None = None
    supporting_posting_ids: list[str] = Field(default_factory=list)
    eligible_posting_ids: list[str] = Field(default_factory=list)
    excluded_explanations: dict[str, str] = Field(default_factory=dict)
    normalization_notes: list[str] = Field(default_factory=list)


class EvidencePosting(BaseModel):
    """Minimal auditable source record for evidence inspection and citations."""

    model_config = ConfigDict(extra="forbid")

    posting_id: str
    ref_code: str
    provider: str
    title: str
    employer: str | None = None
    location: str | None = None
    created_at_utc: datetime | None = None
    first_seen_at_utc: datetime | None = None
    updated_at_utc: datetime | None = None
    redirect_url: str | None = None
    source_vendor: str | None = None
    source_posting_id: str | None = None
    source_attribution_text: str | None = None
    source_attribution_url: str | None = None
    inclusion_status: Literal["included", "excluded", "uncertain", "duplicate", "unprocessed"]
    inclusion_reason: str
    query_variant: str = ""
    query_round: int = 0
    original_pay_display: str | None = None
    normalized_annual_pay: float | None = None
    pay_currency: str | None = None
    pay_normalization_method: str | None = None
    pay_status: Literal[
        "comparable",
        "disclosed_non_comparable",
        "predicted_excluded",
        "missing",
        "excluded",
    ] = "missing"
    pay_exclusion_reason: str | None = None
    extracted_skills: list[str] = Field(default_factory=list)
    extraction_status: str = "ok"
    supported_fact_ids: list[str] = Field(default_factory=list)
    snippet_excerpt: str | None = None
    snippet_expired: bool = False
    analyst_overridden: bool = False
    analyst_override_note: str | None = None


class EvidenceStore(BaseModel):
    """Compact index of facts and minimal source postings."""

    model_config = ConfigDict(extra="forbid")

    facts: dict[str, EvidenceFact] = Field(default_factory=dict)
    postings: dict[str, EvidencePosting] = Field(default_factory=dict)


class MarketBrief(BaseModel):
    """Single source-of-truth brief object validated with cross-field traceability invariants."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["completed", "partial", "insufficient_evidence"]
    metadata: BriefMetadata
    scope: BriefScope
    summary: str
    insights: list[InsightItem] = Field(min_length=3)
    demand: DemandStats
    compensation: CompensationStats
    skills: SkillsStats
    recommendations: Recommendations
    hiring_outlook: HiringOutlook
    run_notes: RunNotes
    evidence: EvidenceStore

    @model_validator(mode="after")
    def validate_traceability(self) -> MarketBrief:
        facts = self.evidence.facts
        postings = self.evidence.postings

        # Every insight evidence_key must resolve to a real fact
        for insight in self.insights:
            if insight.evidence_key not in facts:
                raise ValueError(
                    f"Insight {insight.insight_id} references unknown fact '{insight.evidence_key}'"
                )

        # Every outlook supporting fact must resolve
        for fid in self.hiring_outlook.supporting_fact_ids:
            if fid not in facts:
                raise ValueError(f"Hiring outlook references unknown fact '{fid}'")

        # Recommendations evidence keys must resolve
        if self.recommendations.salary_band.evidence_key not in facts:
            raise ValueError(
                f"Salary recommendation references unknown fact "
                f"'{self.recommendations.salary_band.evidence_key}'"
            )
        if (
            self.recommendations.title_evidence_key
            and self.recommendations.title_evidence_key not in facts
        ):
            raise ValueError(
                f"Title recommendation references unknown fact "
                f"'{self.recommendations.title_evidence_key}'"
            )
        for skill_rec in self.recommendations.top_skills:
            if skill_rec.evidence_key not in facts:
                raise ValueError(
                    f"Skill recommendation '{skill_rec.canonical_skill}' references unknown fact "
                    f"'{skill_rec.evidence_key}'"
                )

        # Every supporting posting ID referenced by a fact must exist in evidence.postings
        for fid, fact in facts.items():
            for pid in fact.supporting_posting_ids:
                if pid not in postings:
                    raise ValueError(f"Fact '{fid}' references unknown supporting posting '{pid}'")

        # Cross-check demand & compensation counts against run_notes
        if self.demand.relevant_count != self.run_notes.relevant_count:
            raise ValueError("demand.relevant_count must match run_notes.relevant_count.")
        if self.compensation.relevant_count != self.run_notes.relevant_count:
            raise ValueError("compensation.relevant_count must match run_notes.relevant_count.")
        if self.skills.relevant_count != self.run_notes.relevant_count:
            raise ValueError("skills.relevant_count must match run_notes.relevant_count.")

        # Zero-evidence check
        if self.run_notes.relevant_count == 0 and self.status != "insufficient_evidence":
            raise ValueError("Zero relevant postings must produce status='insufficient_evidence'.")
        if self.status == "insufficient_evidence":
            if self.recommendations.salary_band.available:
                raise ValueError("insufficient_evidence brief must withhold salary recommendation.")
            if self.recommendations.top_skills:
                raise ValueError("insufficient_evidence brief must withhold skill recommendations.")

        return self
