"""Live Adzuna Search API v1 adapter with retries, Retry-After, circuit breaker & quarantine."""

from __future__ import annotations

import asyncio
import random
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog

from scout import PROVIDER_CONTRACT_VERSION
from scout.contracts.provider import ProviderContract, RawPosting, SearchPageResult
from scout.providers.base import (
    CircuitBreaker,
    ProviderAuthError,
    ProviderOutageError,
    ProviderRateLimitError,
)
from scout.security import sanitize_url_for_logs, validate_external_link
from scout.settings import Settings

log = structlog.get_logger(__name__)

ADZUNA_CONTRACT = ProviderContract(
    provider_id="adzuna",
    display_name="Adzuna Jobs API",
    contract_version=PROVIDER_CONTRACT_VERSION,
    supported_countries=["in", "us", "gb", "ca", "au"],
    max_results_per_page=50,
    default_sort_order="relevance",
    snippet_only=True,
    attribution_text="Job listings powered by The Adzuna API",
    attribution_url="https://www.adzuna.co.uk/",
    allows_external_llm_processing=True,
    allows_local_snippet_caching_days=7,
    commercial_restriction_note=(
        "Adzuna API terms require visible attribution and prohibit unauthorized commercial "
        "redistribution or scraping linked employer pages. Snippet retention is capped at 7 days."
    ),
    qualified=True,
    qualification_notes=(
        "Mapped to GET /v1/api/jobs/{country}/search/{page}. Supports 'in' (INR) and 'us' (USD). "
        "Structured salary has no pay-period field; predicted values flagged via salary_is_predicted."
    ),
)

_EXPECTED_ITEM_KEYS = {
    "id",
    "title",
    "description",
    "company",
    "location",
    "created",
    "redirect_url",
    "salary_min",
    "salary_max",
    "salary_is_predicted",
    "contract_type",
    "contract_time",
    "category",
    "adref",
    "latitude",
    "longitude",
    "__CLASS__",
}


_ADZUNA_COUNTRY_TOKENS: dict[str, set[str]] = {
    "in": {"india", "in"},
    "us": {"united states", "usa", "us", "u.s.", "u.s.a."},
    "gb": {"united kingdom", "uk", "gb", "great britain"},
    "ca": {"canada", "ca"},
    "au": {"australia", "au"},
}


def _normalize_adzuna_where(country_code: str, location: str) -> str:
    """Strip redundant trailing country names since Adzuna scopes country in the URL path."""
    raw = location.strip()
    if not raw:
        return ""
    country_tokens = _ADZUNA_COUNTRY_TOKENS.get(country_code.lower(), set())
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    while parts and parts[-1].lower() in country_tokens:
        parts.pop()
    return ", ".join(parts)


def _parse_created_at(raw_value: Any) -> datetime | None:
    if not raw_value or not isinstance(raw_value, str):
        return None
    cleaned = raw_value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
        return parsed if parsed == parsed else None  # reject NaN
    except (TypeError, ValueError):
        return None


class AdzunaJobsProvider:
    """Bounded HTTPS client for Adzuna Search API."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self._settings = settings
        self._external_client = client
        self._breaker = circuit_breaker or CircuitBreaker()
        self._base_url = settings.scout_adzuna_base_url.rstrip("/")

    @property
    def contract(self) -> ProviderContract:
        return ADZUNA_CONTRACT

    async def search_page(
        self,
        country: str,
        query: str,
        location: str,
        max_days_old: int,
        page: int,
        page_size: int,
        query_fingerprint: str,
        cursor: str | None = None,
        as_of: datetime | None = None,
    ) -> SearchPageResult:
        _ = cursor, as_of  # Adzuna uses page numbers and relative max_days_old
        country_code = country.lower()
        if country_code not in self.contract.supported_countries:
            raise ValueError(f"Country '{country}' is not supported by Adzuna provider contract.")

        app_id = self._settings.adzuna_app_id.get_secret_value().strip()
        app_key = self._settings.adzuna_app_key.get_secret_value().strip()
        if not app_id or not app_key:
            raise ProviderAuthError(
                "Adzuna credentials (ADZUNA_APP_ID / ADZUNA_APP_KEY) are not configured."
            )

        self._breaker.before_call()

        clamped_size = min(max(page_size, 1), self.contract.max_results_per_page)
        url = f"{self._base_url}/v1/api/jobs/{country_code}/search/{page}"
        where_query = _normalize_adzuna_where(country_code, location)
        params: dict[str, str | int] = {
            "app_id": app_id,
            "app_key": app_key,
            "what": query,
            "max_days_old": max_days_old,
            "results_per_page": clamped_size,
            "sort_by": self.contract.default_sort_order,
            "content-type": "application/json",
        }
        if where_query:
            params["where"] = where_query
        currency = {
            "in": "INR",
            "us": "USD",
            "gb": "GBP",
            "ca": "CAD",
            "au": "AUD",
        }.get(country_code, "USD")
        max_retries = self._settings.scout_http_max_transient_retries
        retries_used = 0
        start_time = time.monotonic()

        timeout = httpx.Timeout(
            connect=self._settings.scout_http_connect_timeout_sec,
            read=self._settings.scout_http_read_timeout_sec,
            write=5.0,
            pool=5.0,
        )

        owns_client = self._external_client is None
        http_client = self._external_client or httpx.AsyncClient(timeout=timeout)
        try:
            while True:
                try:
                    response = await http_client.get(url, params=params)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    self._breaker.record_failure()
                    if retries_used < max_retries:
                        retries_used += 1
                        backoff = (0.4 * (2**retries_used)) + random.uniform(0.05, 0.25)  # noqa: S311
                        await asyncio.sleep(backoff)
                        continue
                    safe_url = sanitize_url_for_logs(url)
                    log.warning(
                        "adzuna_transport_error",
                        url=safe_url,
                        error_type=type(exc).__name__,
                        error=str(exc)[:300],
                    )
                    raise ProviderOutageError(
                        "Adzuna job search timed out or could not be reached. Please retry."
                    ) from exc

                if response.status_code in {401, 403}:
                    # Credential failures fail immediately without retries
                    raise ProviderAuthError(
                        "Adzuna rejected the configured credentials (HTTP "
                        f"{response.status_code}). Check ADZUNA_APP_ID and ADZUNA_APP_KEY."
                    )

                if response.status_code == 429:
                    self._breaker.record_failure()
                    retry_after_raw = response.headers.get("Retry-After")
                    retry_after = _parse_float(retry_after_raw)
                    if retries_used < max_retries:
                        retries_used += 1
                        wait_s = min(retry_after or (1.0 * retries_used), 5.0)
                        await asyncio.sleep(wait_s + random.uniform(0.05, 0.2))  # noqa: S311
                        continue
                    raise ProviderRateLimitError(
                        "Adzuna rate limit reached (HTTP 429).",
                        retry_after_seconds=retry_after,
                    )

                if response.status_code >= 500:
                    self._breaker.record_failure()
                    if retries_used < max_retries:
                        retries_used += 1
                        await asyncio.sleep(0.5 * retries_used + random.uniform(0.05, 0.2))  # noqa: S311
                        continue
                    raise ProviderOutageError(
                        f"Adzuna returned server error HTTP {response.status_code}."
                    )

                if response.status_code >= 400:
                    raise ProviderOutageError(
                        f"Adzuna returned unexpected client error HTTP {response.status_code}."
                    )

                self._breaker.record_success()
                latency_ms = int((time.monotonic() - start_time) * 1000)
                return self._parse_response_payload(
                    payload=response.json(),
                    country=country_code,
                    query=query,
                    location=location,
                    max_days_old=max_days_old,
                    page=page,
                    page_size=clamped_size,
                    currency=currency,
                    query_fingerprint=query_fingerprint,
                    http_status=response.status_code,
                    latency_ms=latency_ms,
                    retries_used=retries_used,
                )
        finally:
            if owns_client:
                await http_client.aclose()

    def _parse_response_payload(
        self,
        payload: Any,
        country: str,
        query: str,
        location: str,
        max_days_old: int,
        page: int,
        page_size: int,
        currency: str,
        query_fingerprint: str,
        http_status: int,
        latency_ms: int,
        retries_used: int,
    ) -> SearchPageResult:
        """Validate Adzuna JSON structure, quarantine unknown fields and drop malformed rows."""
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise ProviderOutageError(
                "Adzuna response schema drift detected: missing top-level 'results' array."
            )

        raw_items: list[Any] = payload.get("results", [])
        total_count = payload.get("count")
        total_reported = int(total_count) if isinstance(total_count, (int, float)) else None

        parsed_rows: list[RawPosting] = []
        invalid_count = 0
        quarantined_fields: set[str] = set()

        for item in raw_items:
            if not isinstance(item, dict):
                invalid_count += 1
                continue
            extra_keys = set(item.keys()) - _EXPECTED_ITEM_KEYS
            if extra_keys:
                quarantined_fields.update(sorted(extra_keys))

            pid = str(item.get("id") or "").strip()
            title = str(item.get("title") or "").strip()
            if not pid or not title:
                invalid_count += 1
                continue

            company_obj = item.get("company")
            company_name = (
                str(company_obj.get("display_name") or "").strip() or None
                if isinstance(company_obj, dict)
                else None
            )
            loc_obj = item.get("location")
            loc_display = (
                str(loc_obj.get("display_name") or "").strip() or None
                if isinstance(loc_obj, dict)
                else None
            )
            loc_area = (
                [str(x) for x in loc_obj.get("area", []) if x]
                if isinstance(loc_obj, dict) and isinstance(loc_obj.get("area"), list)
                else []
            )
            cat_obj = item.get("category")
            cat_label = (
                str(cat_obj.get("label") or "").strip() or None
                if isinstance(cat_obj, dict)
                else None
            )

            parsed_rows.append(
                RawPosting(
                    provider="adzuna",
                    provider_id=pid,
                    redirect_url=validate_external_link(
                        str(item.get("redirect_url") or "") or None
                    ),
                    title=title,
                    company_display_name=company_name,
                    location_display_name=loc_display,
                    location_area=loc_area,
                    created_at=_parse_created_at(item.get("created")),
                    description_snippet=str(item.get("description") or ""),
                    salary_min=_parse_float(item.get("salary_min")),
                    salary_max=_parse_float(item.get("salary_max")),
                    salary_is_predicted=item.get("salary_is_predicted"),
                    currency=currency,
                    contract_type=str(item.get("contract_type") or "") or None,
                    contract_time=str(item.get("contract_time") or "") or None,
                    category_label=cat_label,
                    query_fingerprint=query_fingerprint,
                    query_variant=query,
                    page_number=page,
                    sort_order=self.contract.default_sort_order,
                )
            )

        has_more = (
            total_reported is not None
            and (page * page_size) < total_reported
            and len(raw_items) > 0
        ) or (total_reported is None and len(raw_items) >= page_size)

        return SearchPageResult(
            provider="adzuna",
            country=country,
            query=query,
            location=location,
            max_days_old=max_days_old,
            page=page,
            page_size=page_size,
            total_reported_count=total_reported,
            raw_postings=parsed_rows,
            invalid_row_count=invalid_count,
            quarantined_fields=sorted(quarantined_fields),
            has_more_pages=has_more,
            http_status=http_status,
            latency_ms=latency_ms,
            retries_used=retries_used,
            sort_order=self.contract.default_sort_order,
            truncated_or_capped=bool(total_reported and total_reported > page_size * 2),
        )
