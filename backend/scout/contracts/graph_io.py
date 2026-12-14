"""Typed schemas for LangGraph LLM stages, tool calls, clarifications and plan review."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from scout.contracts.provider import CountryCode, CurrencyCode


class LocationHierarchy(BaseModel):
    """Normalized location resolution keeping both original and canonical strings."""

    model_config = ConfigDict(extra="forbid")

    original_text: str
    normalized_display: str
    city: str | None = None
    state_or_region: str | None = None
    country_code: Literal["in", "us", "gb", "ca", "au", "unsupported"]
    country_name: str
    scope_level: Literal["city", "state", "country", "remote_country", "ambiguous"]
    alias_applied: str | None = None


class ClarifyingQuestion(BaseModel):
    """Single focused clarifying question rendered as selectable options + free text."""

    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=2, max_length=64)
    field_name: Literal["role_discipline", "location_scope", "currency", "seniority", "work_mode"]
    prompt: str = Field(min_length=5, max_length=240)
    rationale: str = Field(default="", max_length=240)
    options: list[str] = Field(min_length=2, max_length=6)
    allow_free_text: bool = True
    required: bool = True


class QARecord(BaseModel):
    """Recorded question-and-answer pair from a clarification round."""

    model_config = ConfigDict(extra="forbid")

    round_number: int = Field(ge=1)
    question_id: str
    prompt: str
    answer: str
    accepted: bool = True
    follow_up_reason: str | None = None


class IntentDecision(BaseModel):
    """Structured output of the Interpret stage."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["clear", "needs_clarification", "blocked_unsupported", "still_ambiguous"]
    normalized_role: str | None = None
    role_aliases: list[str] = Field(default_factory=list, max_length=6)
    location: LocationHierarchy | None = None
    seniority: Literal["intern", "junior", "mid", "senior", "lead", "staff", "manager", "any"] = (
        "any"
    )
    work_mode: Literal["any", "remote", "hybrid", "onsite"] = "any"
    currency: CurrencyCode | None = None
    currency_source: Literal["explicit_request", "saved_preference", "market_default"] = (
        "market_default"
    )
    unresolved_fields: list[str] = Field(default_factory=list)
    questions: list[ClarifyingQuestion] = Field(default_factory=list, max_length=3)
    assumptions: list[str] = Field(default_factory=list)
    blocking_reason: str | None = None

    @model_validator(mode="after")
    def validate_decision_consistency(self) -> IntentDecision:
        if self.status == "needs_clarification" and not (1 <= len(self.questions) <= 3):
            raise ValueError("needs_clarification requires 1 to 3 clarifying questions.")
        if self.status == "clear":
            if not self.normalized_role:
                raise ValueError("clear intent must specify normalized_role.")
            if self.location is None or self.location.country_code == "unsupported":
                raise ValueError("clear intent must specify a supported location.")
            if self.questions:
                raise ValueError("clear intent must not carry pending clarifying questions.")
        return self


class SearchPlan(BaseModel):
    """Approved or proposed bounded search plan controlling tool execution."""

    model_config = ConfigDict(extra="forbid")

    primary_query: str = Field(min_length=2, max_length=120)
    title_variants: list[str] = Field(min_length=1, max_length=5)
    country_code: CountryCode
    location_display: str = Field(min_length=2, max_length=120)
    location_query: str = Field(min_length=2, max_length=120)
    location_locked: bool = True
    lookback_days: int = Field(default=30, ge=1, le=60)
    max_lookback_days: int = Field(default=60, ge=7, le=90)
    lookback_locked: bool = False
    target_relevant_postings: int = Field(default=40, ge=5, le=250)
    page_size: int = Field(default=50, ge=10, le=50)
    max_pages_per_round: int = Field(default=2, ge=1, le=5)
    max_expansions: int = Field(default=2, ge=0, le=2)
    max_provider_calls: int = Field(default=6, ge=1, le=12)
    seniority: Literal["intern", "junior", "mid", "senior", "lead", "staff", "manager", "any"] = (
        "any"
    )
    work_mode: Literal["any", "remote", "hybrid", "onsite"] = "any"
    currency: CurrencyCode = "USD"
    include_keywords: list[str] = Field(default_factory=list, max_length=10)
    exclude_keywords: list[str] = Field(default_factory=list, max_length=10)
    permitted_expansions: list[str] = Field(default_factory=list)
    estimated_call_budget: int = Field(default=4, ge=1, le=12)
    approved: bool = False
    user_edits_applied: list[str] = Field(default_factory=list)

    @field_validator("title_variants")
    @classmethod
    def deduplicate_variants(cls, values: list[str]) -> list[str]:
        seen: set[str] = set()
        cleaned: list[str] = []
        for item in values:
            stripped = item.strip()
            if stripped and stripped.lower() not in seen:
                seen.add(stripped.lower())
                cleaned.append(stripped)
        if not cleaned:
            raise ValueError("title_variants must contain at least one non-empty query.")
        return cleaned


class PlanEdit(BaseModel):
    """User-supplied modifications during the Search Review interrupt."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "edit_and_approve", "cancel"] = "approve"
    primary_query: str | None = Field(default=None, min_length=2, max_length=120)
    title_variants: list[str] | None = Field(default=None, min_length=1, max_length=5)
    location_display: str | None = Field(default=None, min_length=2, max_length=120)
    lookback_days: int | None = Field(default=None, ge=1, le=60)
    target_relevant_postings: int | None = Field(default=None, ge=5, le=250)
    max_provider_calls: int | None = Field(default=None, ge=1, le=12)
    lock_lookback: bool | None = None
    include_keywords: list[str] | None = Field(default=None, max_length=10)
    exclude_keywords: list[str] | None = Field(default=None, max_length=10)


class SearchToolArgs(BaseModel):
    """Pydantic schema bound to the LangChain `search_jobs` @tool."""

    model_config = ConfigDict(extra="forbid")

    country: CountryCode = Field(
        description="ISO 2-letter Adzuna market code: 'in', 'us', 'gb', 'ca', or 'au'."
    )
    query: str = Field(
        min_length=2,
        max_length=120,
        description="Approved job title or role synonym query string.",
    )
    location: str = Field(
        min_length=2,
        max_length=120,
        description="Approved normalized city, state, or country location string.",
    )
    max_days_old: int = Field(
        ge=1,
        le=90,
        description="Maximum posting age in days within the approved lookback window.",
    )
    page: int = Field(ge=1, le=10, description="1-indexed results page number.")
    page_size: int = Field(
        default=50,
        ge=10,
        le=50,
        description="Number of postings to request per page (max 50).",
    )


class SkillSpan(BaseModel):
    """Quoted skill span verified against the posting's supplied title or snippet."""

    model_config = ConfigDict(extra="forbid")

    raw_mention: str = Field(min_length=1, max_length=80)
    quoted_span: str = Field(min_length=1, max_length=120)
    source_field: Literal["title", "snippet"] = "snippet"
    canonical_skill: str | None = None
    verified_in_source: bool = False


class PayMention(BaseModel):
    """Explicit pay expression extracted from a posting's title or snippet."""

    model_config = ConfigDict(extra="forbid")

    quoted_span: str = Field(min_length=1, max_length=120)
    currency: Literal["INR", "USD", "GBP", "CAD", "AUD", "OTHER", "UNKNOWN"] = "UNKNOWN"
    period: Literal["annual", "monthly", "hourly", "daily", "weekly", "unknown"] = "unknown"
    amount_min: float | None = None
    amount_max: float | None = None
    compensation_type: Literal["base", "total_comp", "unspecified"] = "unspecified"
    is_part_time_ambiguous: bool = False


class ExtractionRow(BaseModel):
    """Per-posting LLM classification and evidence extraction record."""

    model_config = ConfigDict(extra="forbid")

    posting_id: str
    relevance: Literal["relevant", "excluded", "uncertain"]
    relevance_reason: str = Field(min_length=3, max_length=240)
    exclusion_category: (
        Literal[
            "none",
            "wrong_role",
            "wrong_seniority",
            "wrong_location",
            "wrong_work_mode",
            "stale_date",
            "spam_or_invalid",
        ]
        | None
    ) = "none"
    normalized_title_suggestion: str | None = None
    skills: list[SkillSpan] = Field(default_factory=list)
    pay_mention: PayMention | None = None
    employer_observation: str | None = None
    date_observation: str | None = None
    extraction_status: Literal["ok", "repaired", "failed", "unprocessed"] = "ok"
    extraction_warnings: list[str] = Field(default_factory=list)


class BatchResult(BaseModel):
    """Structured output returned by one Analyze batch invocation."""

    model_config = ConfigDict(extra="forbid")

    rows: list[ExtractionRow] = Field(default_factory=list)


class BriefDraft(BaseModel):
    """Model-selected narrative templates referencing validated server fact IDs only."""

    model_config = ConfigDict(extra="forbid")

    summary_sentences: list[str] = Field(min_length=2, max_length=3)
    referenced_fact_ids: list[str] = Field(min_length=1)
    outlook_reason: str = Field(min_length=10, max_length=220)
    priority_caveats: list[str] = Field(default_factory=list, max_length=6)
    recommended_next_steps: list[str] = Field(default_factory=list, max_length=4)
