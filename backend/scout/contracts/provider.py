"""Provider contract, market profile and normalized job posting schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CountryCode = Literal["in", "us", "gb", "ca", "au"]
CurrencyCode = Literal["INR", "USD", "GBP", "CAD", "AUD"]
LiveJobsProviderId = Literal["adzuna", "headcount_labs"]
StructuredPayPeriod = Literal["annual", "monthly", "hourly", "daily", "weekly", "unknown"]


class MarketProfile(BaseModel):
    """Country-level market rules for location, currency, pay units and validation."""

    model_config = ConfigDict(extra="forbid")

    country_code: CountryCode
    country_name: str
    default_currency: CurrencyCode
    currency_symbol: str
    timezone_name: str
    supported_pay_periods: list[str]
    structured_salary_is_annual_verified: bool
    structured_salary_note: str
    city_aliases: dict[str, str] = Field(default_factory=dict)
    ambiguous_cities: dict[str, list[str]] = Field(default_factory=dict)
    states_and_regions: list[str] = Field(default_factory=list)


class ProviderContract(BaseModel):
    """Explicit provider adapter capabilities, attribution and data-rights boundary."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str
    display_name: str
    contract_version: str
    supported_countries: list[str]
    max_results_per_page: int = Field(ge=1, le=50)
    default_sort_order: str
    snippet_only: bool = True
    attribution_text: str
    attribution_url: str
    allows_external_llm_processing: bool
    allows_local_snippet_caching_days: int = Field(ge=0, le=30)
    commercial_restriction_note: str
    qualified: bool = True
    qualification_notes: str = ""


class RawPosting(BaseModel):
    """Validated record returned by a jobs provider adapter before deduplication."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    provider_id: str
    redirect_url: str | None = None
    title: str
    company_display_name: str | None = None
    location_display_name: str | None = None
    location_area: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    first_seen_at: datetime | None = None
    updated_at: datetime | None = None
    description_snippet: str = ""
    salary_min: float | None = None
    salary_max: float | None = None
    salary_is_predicted: bool | int | str | None = None
    currency: str | None = None
    pay_period: StructuredPayPeriod | None = None
    contract_type: str | None = None
    contract_time: str | None = None
    category_label: str | None = None
    source_posting_id: str | None = None
    source_vendor: str | None = None
    source_attribution_text: str | None = None
    source_attribution_url: str | None = None
    query_fingerprint: str = ""
    query_variant: str = ""
    page_number: int = 1
    sort_order: str = "relevance"


class NormalizedPosting(BaseModel):
    """Canonicalized job posting stored for analysis, deduplication and evidence replay."""

    model_config = ConfigDict(extra="forbid")

    posting_id: str
    provider: str
    provider_id: str
    source_provider_ids: list[str] = Field(default_factory=list)
    redirect_url: str | None = None
    title_raw: str
    title_normalized: str
    employer_raw: str | None = None
    employer_normalized: str | None = None
    location_raw: str | None = None
    location_normalized: str | None = None
    location_area: list[str] = Field(default_factory=list)
    country_code: str
    created_at_utc: datetime | None = None
    first_seen_at_utc: datetime | None = None
    updated_at_utc: datetime | None = None
    snippet_raw: str = ""
    snippet_sanitized: str = ""
    snippet_fingerprint: str = ""
    salary_min: float | None = None
    salary_max: float | None = None
    salary_is_predicted: bool = False
    currency: str | None = None
    pay_period: StructuredPayPeriod | None = None
    source_posting_id: str | None = None
    source_vendor: str | None = None
    source_attribution_text: str | None = None
    source_attribution_url: str | None = None
    work_mode_detected: Literal["remote", "hybrid", "onsite", "unspecified"] = "unspecified"
    seniority_detected: str | None = None
    query_fingerprint: str = ""
    query_variant: str = ""
    query_round: int = 0
    page_number: int = 1
    content_hash: str = ""
    duplicate_of: str | None = None
    hard_filter_status: Literal["candidate", "excluded"] = "candidate"
    hard_filter_reason: str | None = None


class SearchPageResult(BaseModel):
    """Result envelope returned by a single bounded provider search page."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    country: str
    query: str
    location: str
    max_days_old: int
    page: int
    page_size: int
    total_reported_count: int | None = None
    raw_postings: list[RawPosting] = Field(default_factory=list)
    invalid_row_count: int = 0
    quarantined_fields: list[str] = Field(default_factory=list)
    has_more_pages: bool = False
    next_cursor: str | None = None
    snapshot_watermark: str | None = None
    quota_telemetry: dict[str, object] = Field(default_factory=dict)
    http_status: int = 200
    latency_ms: int = 0
    retries_used: int = 0
    sort_order: str = "relevance"
    truncated_or_capped: bool = False
    error_code: str | None = None
    error_message: str | None = None


class QueryAttemptRecord(BaseModel):
    """Audit record of one executed search tool call."""

    model_config = ConfigDict(extra="forbid")

    call_id: str
    fingerprint: str
    provider: str = ""
    round_index: int
    country: str
    query: str
    location: str
    max_days_old: int
    page: int
    page_size: int
    status: Literal["ok", "empty", "rejected", "retryable_error", "fatal_error"]
    raw_count: int = 0
    invalid_count: int = 0
    duplicate_count: int = 0
    new_unique_count: int = 0
    total_reported_count: int | None = None
    has_more_pages: bool = False
    cursor_used: str | None = None
    next_cursor: str | None = None
    snapshot_watermark: str | None = None
    quota_telemetry: dict[str, object] = Field(default_factory=dict)
    latency_ms: int = 0
    retries_used: int = 0
    error_detail: str | None = None
