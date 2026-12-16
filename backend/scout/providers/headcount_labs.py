"""Live Headcount Labs Jobs API v1 adapter with cursor pagination, pacing & quota telemetry."""

from __future__ import annotations

import asyncio
import random
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog

from scout import PROVIDER_CONTRACT_VERSION
from scout.contracts.provider import (
    ProviderContract,
    RawPosting,
    SearchPageResult,
    StructuredPayPeriod,
)
from scout.providers.base import (
    CircuitBreaker,
    ProviderAuthError,
    ProviderOutageError,
    ProviderQuotaExceededError,
    ProviderRateLimitError,
)
from scout.security import redact_secrets, sanitize_url_for_logs, validate_external_link
from scout.settings import Settings

log = structlog.get_logger(__name__)

HEADCOUNT_LABS_ATTRIBUTION = (
    "Job data: Headcount Labs (https://headcountlabs.com), ODbL 1.0. "
    "Job descriptions belong to their employers. "
    "Location data © OpenStreetMap contributors and Overture Maps."
)
HEADCOUNT_LABS_ATTRIBUTION_URL = "https://headcountlabs.com/license/"

HEADCOUNT_LABS_CONTRACT = ProviderContract(
    provider_id="headcount_labs",
    display_name="Headcount Labs Jobs API",
    contract_version=f"headcount-labs-{PROVIDER_CONTRACT_VERSION}",
    supported_countries=["in", "us", "gb", "ca", "au"],
    max_results_per_page=50,
    default_sort_order="relevance",
    snippet_only=True,
    attribution_text=HEADCOUNT_LABS_ATTRIBUTION,
    attribution_url=HEADCOUNT_LABS_ATTRIBUTION_URL,
    allows_external_llm_processing=True,
    allows_local_snippet_caching_days=7,
    commercial_restriction_note=(
        "Headcount Labs structured job metadata is licensed under ODbL 1.0 with mandatory "
        "attribution. Employer-owned raw job description text is excluded from client handoff "
        "exports. Free tier: 100,000 returned records/UTC month, 1,000 requests/UTC day, "
        "1 request/second without enabling paid usage."
    ),
    qualified=True,
    qualification_notes=(
        "Mapped to GET /v1/jobs with Bearer auth, country, title, city/state/location, "
        "posted_since, currentness=current and cursor pagination. Normalizes source_posted_at "
        "separately from first_seen_at and updated_at, and extracts employer-published "
        "PublicMoney cents (excluding supplemental_pay). Maps Bangalore -> Bengaluru for India."
    ),
)

_EXPECTED_JOB_KEYS = {
    "job_id",
    "currentness",
    "stale",
    "company_id",
    "employer_name",
    "title",
    "description",
    "work_arrangement",
    "locations",
    "job_first_seen_at",
    "curated_at",
    "job_updated_at",
    "postings",
    # Common optional metadata fields in newer schema revisions
    "employment_type",
    "department",
    "seniority",
}

_COUNTRY_CURRENCY: dict[str, str] = {
    "in": "INR",
    "us": "USD",
    "gb": "GBP",
    "ca": "CAD",
    "au": "AUD",
}

_COUNTRY_NAMES: dict[str, set[str]] = {
    "in": {"india", "in"},
    "us": {"united states", "usa", "us", "u.s.", "u.s.a."},
    "gb": {"united kingdom", "uk", "gb", "great britain", "england", "scotland", "wales"},
    "ca": {"canada", "ca"},
    "au": {"australia", "au"},
}

# Canonical city names for Headcount Labs location filtering (notably Bangalore -> Bengaluru)
_CITY_CANONICAL_MAP: dict[str, dict[str, str]] = {
    "in": {
        "bangalore": "Bengaluru",
        "bengaluru": "Bengaluru",
        "blr": "Bengaluru",
        "bombay": "Mumbai",
        "mumbai": "Mumbai",
        "madras": "Chennai",
        "chennai": "Chennai",
        "calcutta": "Kolkata",
        "kolkata": "Kolkata",
        "gurgaon": "Gurugram",
        "gurugram": "Gurugram",
        "poona": "Pune",
        "pune": "Pune",
        "hyderabad": "Hyderabad",
        "new delhi": "New Delhi",
        "delhi": "Delhi",
        "noida": "Noida",
    },
    "us": {
        "sf": "San Francisco",
        "nyc": "New York",
        "la": "Los Angeles",
    },
    "gb": {
        "greater london": "London",
    },
    "ca": {
        "greater toronto": "Toronto",
        "gta": "Toronto",
    },
    "au": {
        "greater sydney": "Sydney",
    },
}

_SUBDIVISION_CODES: dict[str, dict[str, str]] = {
    "us": {
        "alabama": "AL",
        "alaska": "AK",
        "arizona": "AZ",
        "arkansas": "AR",
        "california": "CA",
        "colorado": "CO",
        "connecticut": "CT",
        "delaware": "DE",
        "district of columbia": "DC",
        "florida": "FL",
        "georgia": "GA",
        "hawaii": "HI",
        "idaho": "ID",
        "illinois": "IL",
        "indiana": "IN",
        "iowa": "IA",
        "kansas": "KS",
        "kentucky": "KY",
        "louisiana": "LA",
        "maine": "ME",
        "maryland": "MD",
        "massachusetts": "MA",
        "michigan": "MI",
        "minnesota": "MN",
        "mississippi": "MS",
        "missouri": "MO",
        "montana": "MT",
        "nebraska": "NE",
        "nevada": "NV",
        "new hampshire": "NH",
        "new jersey": "NJ",
        "new mexico": "NM",
        "new york": "NY",
        "north carolina": "NC",
        "north dakota": "ND",
        "ohio": "OH",
        "oklahoma": "OK",
        "oregon": "OR",
        "pennsylvania": "PA",
        "rhode island": "RI",
        "south carolina": "SC",
        "south dakota": "SD",
        "tennessee": "TN",
        "texas": "TX",
        "utah": "UT",
        "vermont": "VT",
        "virginia": "VA",
        "washington": "WA",
        "west virginia": "WV",
        "wisconsin": "WI",
        "wyoming": "WY",
    },
    "ca": {
        "alberta": "AB",
        "british columbia": "BC",
        "manitoba": "MB",
        "new brunswick": "NB",
        "newfoundland and labrador": "NL",
        "nova scotia": "NS",
        "ontario": "ON",
        "prince edward island": "PE",
        "quebec": "QC",
        "saskatchewan": "SK",
    },
    "au": {
        "australian capital territory": "ACT",
        "new south wales": "NSW",
        "northern territory": "NT",
        "queensland": "QLD",
        "south australia": "SA",
        "tasmania": "TAS",
        "victoria": "VIC",
        "western australia": "WA",
    },
    "in": {
        "karnataka": "KA",
        "maharashtra": "MH",
        "telangana": "TG",
        "tamil nadu": "TN",
        "delhi": "DL",
        "haryana": "HR",
        "uttar pradesh": "UP",
        "west bengal": "WB",
        "gujarat": "GJ",
        "kerala": "KL",
    },
}

_PERIOD_MAP: dict[str, StructuredPayPeriod] = {
    "year": "annual",
    "yearly": "annual",
    "annual": "annual",
    "annum": "annual",
    "month": "monthly",
    "monthly": "monthly",
    "hour": "hourly",
    "hourly": "hourly",
    "day": "daily",
    "daily": "daily",
    "week": "weekly",
    "weekly": "weekly",
}


def _parse_iso_datetime(raw_value: Any) -> datetime | None:
    if not raw_value or not isinstance(raw_value, str):
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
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
        return parsed if parsed == parsed else None
    except (TypeError, ValueError):
        return None


def _parse_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _unwrap_field_state(field: Any) -> Any:
    """Unwrap a Headcount Labs FieldState object only when state is 'known' or 'derived'."""
    if not isinstance(field, dict):
        return field
    state = field.get("state")
    if state is None:
        return field.get("value")
    if state in {"known", "derived"}:
        return field.get("value")
    return None


def _unwrap_description(field: Any) -> str:
    """Extract text from FieldStateDescription (supports text or html_stripped/value dicts)."""
    val = _unwrap_field_state(field)
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, dict):
        for key in ("text", "plain_text", "markdown", "html", "body", "snippet"):
            candidate = val.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate
    return ""


def _normalize_city_name(country_code: str, city: str) -> str:
    cleaned = city.strip()
    if not cleaned:
        return ""
    mapped = _CITY_CANONICAL_MAP.get(country_code, {}).get(cleaned.lower())
    return mapped or cleaned


def build_headcount_labs_location_params(country_code: str, location: str) -> dict[str, str]:
    """Map Scout's normalized location strings into Headcount Labs GET /v1/jobs filter params.

    Supports all five Scout markets (in, us, gb, ca, au) and maps Bangalore/Bengaluru cleanly.
    """
    cc = country_code.lower()
    raw = location.strip()
    if not raw:
        return {}

    low = raw.lower()
    if low in _COUNTRY_NAMES.get(cc, set()):
        return {}

    subdiv_map = _SUBDIVISION_CODES.get(cc, {})
    subdiv_codes_upper = set(subdiv_map.values())

    parts = [p.strip() for p in raw.split(",") if p.strip()]
    # Drop trailing country token like ", India" or ", US"
    if len(parts) > 1 and parts[-1].lower() in _COUNTRY_NAMES.get(cc, set()):
        parts = parts[:-1]

    if not parts:
        return {}

    if len(parts) == 1:
        token = parts[0]
        token_low = token.lower()
        # Check whether the single token is a state/province (e.g., "Texas", "TX", "Karnataka")
        if token_low in subdiv_map:
            code = subdiv_map[token_low]
            # US/CA/AU subdivision codes are standard 2-letter/3-letter codes on /v1/jobs `state`
            if cc in {"us", "ca", "au"} and len(code) == 2:
                return {"state": code}
            return {"location": token}
        if cc in {"us", "ca"} and token.upper() in subdiv_codes_upper and len(token) == 2:
            return {"state": token.upper()}
        return {"city": _normalize_city_name(cc, token)}

    # Multi-part "City, State/Region" (e.g., "Austin, Texas", "Bengaluru, Karnataka", "Toronto, Ontario")
    city_part = _normalize_city_name(cc, parts[0])
    region_part = parts[1].strip()
    region_low = region_part.lower()

    params: dict[str, str] = {}
    if city_part:
        params["city"] = city_part

    # Attach 2-letter `state` filter for US/CA subdivisions where unambiguous (e.g., Austin + TX)
    if cc in {"us", "ca"}:
        if region_low in subdiv_map and len(subdiv_map[region_low]) == 2:
            params["state"] = subdiv_map[region_low]
        elif region_part.upper() in subdiv_codes_upper and len(region_part) == 2:
            params["state"] = region_part.upper()
    return params


def extract_quota_telemetry(headers: httpx.Headers) -> dict[str, object]:
    """Parse documented Headcount Labs rate-limit and data-quota response headers safely."""
    telemetry: dict[str, object] = {}
    int_headers = {
        "RateLimit-Remaining": "rate_limit_remaining",
        "RateLimit-Reset": "rate_limit_reset_seconds",
        "X-Data-Records-Charged": "records_charged",
        "X-Data-Records-Used": "records_used",
        "X-Data-Records-Limit": "records_limit",
        "X-Data-Records-Remaining": "records_remaining",
        "X-Data-Requests-Used": "requests_used",
        "X-Data-Requests-Limit": "requests_limit",
        "X-Data-Requests-Remaining": "requests_remaining",
    }
    for hdr_name, key in int_headers.items():
        val = _parse_int(headers.get(hdr_name))
        if val is not None:
            telemetry[key] = val

    window = headers.get("X-Data-Records-Window")
    if window and window.strip():
        telemetry["records_window"] = window.strip()
    reset_at = headers.get("X-Data-Records-Reset")
    if reset_at and reset_at.strip():
        telemetry["records_reset_at_utc"] = reset_at.strip()
    retry_after = _parse_float(headers.get("Retry-After"))
    if retry_after is not None:
        telemetry["retry_after_seconds"] = retry_after
    return telemetry


def _extract_location(
    job: dict[str, Any],
    best_posting: dict[str, Any] | None,
    fallback_country: str,
) -> tuple[str | None, list[str]]:
    """Extract normalized display location and area hierarchy from FieldStateObject locations."""
    candidates: list[dict[str, Any]] = []
    if best_posting and isinstance(best_posting.get("location"), dict):
        unwrapped = _unwrap_field_state(best_posting.get("location"))
        if isinstance(unwrapped, dict):
            candidates.append(unwrapped)
    raw_locs = job.get("locations")
    if isinstance(raw_locs, list):
        for loc_entry in raw_locs:
            unwrapped = _unwrap_field_state(loc_entry)
            if isinstance(unwrapped, dict):
                candidates.append(unwrapped)

    if not candidates:
        return None, [fallback_country.upper()]

    # Prefer location matching requested country when a job lists multiple offices
    chosen = candidates[0]
    target_cc = fallback_country.upper()
    for cand in candidates:
        cand_cc = str(cand.get("country") or "").strip().upper()
        if cand_cc == target_cc:
            chosen = cand
            break

    city = str(chosen.get("city") or "").strip() or None
    region = str(chosen.get("region") or chosen.get("state") or "").strip() or None
    country = str(chosen.get("country") or "").strip() or fallback_country.upper()

    display_parts = [p for p in (city, region) if p]
    if not display_parts and country:
        display_parts = [country]
    display = ", ".join(display_parts) if display_parts else None

    area: list[str] = []
    for part in (country, region, city):
        if part and part not in area:
            area.append(part)
    return display, area


def _extract_employer_pay(
    posting: dict[str, Any] | None,
    market_currency: str,
) -> tuple[float | None, float | None, str | None, StructuredPayPeriod | None]:
    """Extract employer-published pay bounds from PublicMoney (or legacy pay), never supplemental_pay."""
    if not posting:
        return None, None, None, None

    money_list = posting.get("money")
    if isinstance(money_list, list) and money_list:
        parsed_entries: list[tuple[float | None, float | None, str | None, StructuredPayPeriod]] = []
        for entry in money_list:
            if not isinstance(entry, dict):
                continue
            status_obj = entry.get("amount_status")
            status_map = status_obj if isinstance(status_obj, dict) else {}
            kind = str(entry.get("kind") or "").strip().lower()
            curr_raw = entry.get("currency")
            curr = str(curr_raw).strip().upper() if isinstance(curr_raw, str) and curr_raw.strip() else None
            period_raw = str(entry.get("period") or "").strip().lower()
            period: StructuredPayPeriod = _PERIOD_MAP.get(period_raw, "unknown")

            lo: float | None = None
            hi: float | None = None
            if kind == "average":
                amt_cents = entry.get("amount_cents")
                amt_ok = (not status_map) or status_map.get("amount") == "ok"
                if amt_ok and isinstance(amt_cents, (int, float)) and not isinstance(amt_cents, bool):
                    val = round(float(amt_cents) / 100.0, 2)
                    lo, hi = val, val
            else:
                min_cents = entry.get("min_cents")
                max_cents = entry.get("max_cents")
                min_ok = (not status_map) or status_map.get("min") == "ok"
                max_ok = (not status_map) or status_map.get("max") == "ok"
                if min_ok and isinstance(min_cents, (int, float)) and not isinstance(min_cents, bool):
                    lo = round(float(min_cents) / 100.0, 2)
                if max_ok and isinstance(max_cents, (int, float)) and not isinstance(max_cents, bool):
                    hi = round(float(max_cents) / 100.0, 2)

            if lo is not None or hi is not None:
                parsed_entries.append((lo, hi, curr, period))

        if parsed_entries:
            # Prefer a complete two-sided entry in the market's currency when multiple exist
            for item in parsed_entries:
                if item[2] == market_currency and item[0] is not None and item[1] is not None:
                    return item
            for item in parsed_entries:
                if item[2] == market_currency:
                    return item
            return parsed_entries[0]

    # Legacy `pay` FieldStateObject fallback (still strictly employer-published, excludes supplemental_pay)
    legacy_pay = _unwrap_field_state(posting.get("pay"))
    if isinstance(legacy_pay, dict):
        lo = _parse_float(legacy_pay.get("minimum"))
        hi = _parse_float(legacy_pay.get("maximum"))
        if lo is not None or hi is not None:
            curr_raw = legacy_pay.get("currency")
            curr = str(curr_raw).strip().upper() if isinstance(curr_raw, str) and curr_raw.strip() else None
            period_raw = str(legacy_pay.get("period") or "").strip().lower()
            period = _PERIOD_MAP.get(period_raw, "unknown")
            return lo, hi, curr, period

    return None, None, None, None


def _select_best_posting(postings_raw: Any) -> dict[str, Any] | None:
    """Choose the best active posting record for provenance, dates, URL and pay."""
    if not isinstance(postings_raw, list):
        return None
    valid = [p for p in postings_raw if isinstance(p, dict)]
    if not valid:
        return None

    def _score(p: dict[str, Any]) -> tuple[int, int, int, int]:
        is_listed = 1 if p.get("posting_status") == "listed" else 0
        has_posted_at = 1 if _parse_iso_datetime(p.get("source_posted_at")) is not None else 0
        has_money = 1 if (isinstance(p.get("money"), list) and len(p.get("money", [])) > 0) else 0
        has_url = 1 if _unwrap_field_state(p.get("posting_url")) else 0
        return (is_listed, has_posted_at, has_money, has_url)

    return max(valid, key=_score)


class HeadcountLabsJobsProvider:
    """Bounded HTTPS client for Headcount Labs GET /v1/jobs search API."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self._settings = settings
        self._external_client = client
        self._breaker = circuit_breaker or CircuitBreaker()
        self._base_url = settings.scout_headcount_labs_base_url.rstrip("/")
        self._min_interval_sec = max(0.0, float(settings.scout_headcount_labs_min_interval_sec))
        self._pace_lock = asyncio.Lock()
        self._last_request_monotonic: float = 0.0

    @property
    def contract(self) -> ProviderContract:
        return HEADCOUNT_LABS_CONTRACT

    async def _pace_request(self) -> None:
        """Honor free-tier 1 req/sec and 1 concurrent search limits cleanly."""
        if self._min_interval_sec <= 0:
            return
        async with self._pace_lock:
            now = time.monotonic()
            elapsed = now - self._last_request_monotonic
            if self._last_request_monotonic > 0 and elapsed < self._min_interval_sec:
                await asyncio.sleep(self._min_interval_sec - elapsed)
            self._last_request_monotonic = time.monotonic()

    def _build_search_params(
        self,
        *,
        country_code: str,
        query: str,
        location: str,
        max_days_old: int,
        page: int,
        page_size: int,
        cursor: str | None,
        as_of: datetime | None,
    ) -> dict[str, str | int]:
        anchor = as_of.astimezone(UTC) if as_of is not None else datetime.now(UTC)
        posted_since = (anchor - timedelta(days=max_days_old)).strftime("%Y-%m-%d")

        params: dict[str, str | int] = {
            "country": country_code.upper(),
            "title": query.strip(),
            "posted_since": posted_since,
            "currentness": "current",
            "limit": page_size,
        }
        loc_params = build_headcount_labs_location_params(country_code, location)
        params.update(loc_params)
        if page > 1 and cursor:
            params["cursor"] = cursor
        return params

    def _safe_error_text(self, text: str) -> str:
        api_key = self._settings.headcount_labs_api_key.get_secret_value().strip()
        return redact_secrets(text, extra_secrets=[api_key] if api_key else None)[:300]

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
        country_code = country.lower()
        if country_code not in self.contract.supported_countries:
            raise ValueError(
                f"Country '{country}' is not supported by Headcount Labs provider contract."
            )

        api_key = self._settings.headcount_labs_api_key.get_secret_value().strip()
        if not api_key:
            raise ProviderAuthError(
                "Headcount Labs credentials (HEADCOUNT_LABS_API_KEY) are not configured."
            )

        if page > 1 and not cursor:
            # Cursor-paginated API: never reissue page 1 silently when next_cursor is absent
            return SearchPageResult(
                provider=self.contract.provider_id,
                country=country_code,
                query=query,
                location=location,
                max_days_old=max_days_old,
                page=page,
                page_size=min(max(page_size, 1), self.contract.max_results_per_page),
                total_reported_count=None,
                raw_postings=[],
                has_more_pages=False,
                next_cursor=None,
                sort_order=self.contract.default_sort_order,
            )

        self._breaker.before_call()

        clamped_size = min(max(page_size, 1), self.contract.max_results_per_page)
        url = f"{self._base_url}/v1/jobs"
        params = self._build_search_params(
            country_code=country_code,
            query=query,
            location=location,
            max_days_old=max_days_old,
            page=page,
            page_size=clamped_size,
            cursor=cursor,
            as_of=as_of,
        )
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
        }
        market_currency = _COUNTRY_CURRENCY.get(country_code, "USD")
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
                await self._pace_request()
                try:
                    response = await http_client.get(url, params=params, headers=headers)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    self._breaker.record_failure()
                    if retries_used < max_retries:
                        retries_used += 1
                        backoff = (0.5 * (2**retries_used)) + random.uniform(0.05, 0.25)  # noqa: S311
                        await asyncio.sleep(backoff)
                        continue
                    safe_url = sanitize_url_for_logs(url)
                    log.warning(
                        "headcount_labs_transport_error",
                        url=safe_url,
                        error_type=type(exc).__name__,
                        error=str(exc)[:300],
                    )
                    raise ProviderOutageError(
                        "Headcount Labs job search timed out or could not be reached. Please retry."
                    ) from exc

                quota_telemetry = extract_quota_telemetry(response.headers)

                if response.status_code in {401, 403}:
                    raise ProviderAuthError(
                        "Headcount Labs rejected the configured API key (HTTP "
                        f"{response.status_code}). Check HEADCOUNT_LABS_API_KEY."
                    )

                if response.status_code == 429:
                    err_code, err_msg = _extract_api_error(response)
                    retry_after = _parse_float(response.headers.get("Retry-After"))
                    records_rem = quota_telemetry.get("records_remaining")
                    requests_rem = quota_telemetry.get("requests_remaining")
                    is_quota_exhausted = (
                        err_code == "data_limit_exceeded"
                        or records_rem == 0
                        or requests_rem == 0
                        or (retry_after is not None and retry_after > 30.0)
                    )
                    if is_quota_exhausted:
                        # Quota exhausted (daily requests or monthly records) — fail visibly, no fallback!
                        reset_hint = ""
                        if quota_telemetry.get("records_reset_at_utc"):
                            reset_hint = f" Resets at {quota_telemetry['records_reset_at_utc']}."
                        elif retry_after is not None:
                            reset_hint = f" Retry after ~{int(retry_after)}s."
                        safe_detail = self._safe_error_text(
                            err_msg or "Headcount Labs free-tier request or record quota exhausted."
                        )
                        raise ProviderQuotaExceededError(
                            f"Headcount Labs quota exhausted (HTTP 429, {err_code or 'quota_exceeded'}): "
                            f"{safe_detail}.{reset_hint}".replace("..", "."),
                            retry_after_seconds=retry_after,
                            quota_telemetry=quota_telemetry,
                        )

                    self._breaker.record_failure()
                    if retries_used < max_retries:
                        retries_used += 1
                        wait_s = min(max(retry_after or (1.1 * retries_used), 0.2), 5.0)
                        await asyncio.sleep(wait_s + random.uniform(0.05, 0.2))  # noqa: S311
                        continue
                    raise ProviderRateLimitError(
                        "Headcount Labs rate limit reached (HTTP 429; free tier allows 1 req/sec).",
                        retry_after_seconds=retry_after,
                    )

                if response.status_code >= 500:
                    self._breaker.record_failure()
                    if retries_used < max_retries:
                        retries_used += 1
                        await asyncio.sleep(0.6 * retries_used + random.uniform(0.05, 0.2))  # noqa: S311
                        continue
                    err_code, err_msg = _extract_api_error(response)
                    detail = f" ({err_code}: {self._safe_error_text(err_msg)})" if err_msg else ""
                    raise ProviderOutageError(
                        f"Headcount Labs returned server error HTTP {response.status_code}{detail}."
                    )

                if response.status_code >= 400:
                    err_code, err_msg = _extract_api_error(response)
                    detail = f" ({err_code}: {self._safe_error_text(err_msg)})" if err_msg else ""
                    raise ProviderOutageError(
                        f"Headcount Labs rejected the search request (HTTP {response.status_code}){detail}."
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
                    market_currency=market_currency,
                    query_fingerprint=query_fingerprint,
                    http_status=response.status_code,
                    latency_ms=latency_ms,
                    retries_used=retries_used,
                    quota_telemetry=quota_telemetry,
                )
        finally:
            if owns_client:
                await http_client.aclose()

    def _parse_response_payload(
        self,
        *,
        payload: Any,
        country: str,
        query: str,
        location: str,
        max_days_old: int,
        page: int,
        page_size: int,
        market_currency: str,
        query_fingerprint: str,
        http_status: int,
        latency_ms: int,
        retries_used: int,
        quota_telemetry: dict[str, object],
    ) -> SearchPageResult:
        """Validate Headcount Labs JobListResponse, separate timestamps & normalize pay."""
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ProviderOutageError(
                "Headcount Labs response schema drift detected: missing top-level 'data' array."
            )

        raw_items: list[Any] = payload.get("data", [])
        total_raw = payload.get("total")
        total_reported = (
            int(total_raw)
            if isinstance(total_raw, (int, float)) and not isinstance(total_raw, bool)
            else None
        )
        next_cursor_raw = payload.get("next_cursor")
        next_cursor = (
            str(next_cursor_raw).strip()
            if isinstance(next_cursor_raw, str) and next_cursor_raw.strip()
            else None
        )
        watermark_raw = payload.get("snapshot_watermark")
        snapshot_watermark = (
            str(watermark_raw).strip()
            if isinstance(watermark_raw, str) and watermark_raw.strip()
            else None
        )

        parsed_rows: list[RawPosting] = []
        invalid_count = 0
        quarantined_fields: set[str] = set()

        for item in raw_items:
            if not isinstance(item, dict):
                invalid_count += 1
                continue

            extra_keys = set(item.keys()) - _EXPECTED_JOB_KEYS
            if extra_keys:
                quarantined_fields.update(sorted(extra_keys))

            job_id = str(item.get("job_id") or "").strip()
            title_val = _unwrap_field_state(item.get("title"))
            title = str(title_val).strip() if isinstance(title_val, str) else ""
            if not job_id or not title:
                invalid_count += 1
                continue

            best_posting = _select_best_posting(item.get("postings"))

            employer_val = _unwrap_field_state(item.get("employer_name"))
            employer_name = (
                str(employer_val).strip() or None if isinstance(employer_val, str) else None
            )

            loc_display, loc_area = _extract_location(item, best_posting, country)

            # Strictly separate original publication date from first-seen and update timestamps!
            source_posted_at = (
                _parse_iso_datetime(best_posting.get("source_posted_at"))
                if best_posting is not None
                else None
            )
            first_seen_at = _parse_iso_datetime(
                (best_posting.get("first_seen_at") if best_posting is not None else None)
                or item.get("job_first_seen_at")
            )
            updated_at = _parse_iso_datetime(
                item.get("job_updated_at")
                or (best_posting.get("last_completed_fetch_at") if best_posting is not None else None)
            )

            # Posting URL (posting_url preferred, application_url fallback)
            raw_url = None
            if best_posting is not None:
                raw_url = _unwrap_field_state(best_posting.get("posting_url")) or _unwrap_field_state(
                    best_posting.get("application_url")
                )
            redirect_url = validate_external_link(str(raw_url) if isinstance(raw_url, str) else None)

            # Description text (plus structured work_arrangement hint for deterministic filter)
            description = _unwrap_description(item.get("description"))
            work_arr = _unwrap_field_state(item.get("work_arrangement"))
            if isinstance(work_arr, str) and work_arr.strip():
                arr_clean = work_arr.strip().lower()
                if arr_clean in {"remote", "hybrid", "onsite", "on_site", "on-site"}:
                    arr_label = "onsite" if arr_clean == "on_site" else arr_clean
                    if arr_label not in description.lower() and arr_label not in title.lower():
                        description = f"{arr_label.title()} role. {description}".strip()

            # Employer-published pay bounds (PublicMoney cents or legacy pay; excludes supplemental_pay)
            sal_min, sal_max, pay_curr, pay_period = _extract_employer_pay(
                best_posting, market_currency
            )

            # Posting provenance & optional per-source attribution
            source_vendor = (
                str(best_posting.get("source") or "").strip() or None
                if best_posting is not None
                else None
            )
            source_posting_id = (
                str(
                    best_posting.get("source_posting_id") or best_posting.get("posting_id") or ""
                ).strip()
                or None
                if best_posting is not None
                else None
            )
            src_attr_text: str | None = None
            src_attr_url: str | None = None
            if best_posting is not None and isinstance(best_posting.get("attribution"), dict):
                attr = best_posting["attribution"]
                if attr.get("required") is True:
                    txt = str(attr.get("text") or "").strip()
                    lnk = validate_external_link(
                        str(attr.get("link") or "") if attr.get("link") else None
                    )
                    src_attr_text = txt or None
                    src_attr_url = lnk

            parsed_rows.append(
                RawPosting(
                    provider=self.contract.provider_id,
                    provider_id=job_id,
                    redirect_url=redirect_url,
                    title=title,
                    company_display_name=employer_name,
                    location_display_name=loc_display,
                    location_area=loc_area,
                    created_at=source_posted_at,
                    first_seen_at=first_seen_at,
                    updated_at=updated_at,
                    description_snippet=description,
                    salary_min=sal_min,
                    salary_max=sal_max,
                    salary_is_predicted=False,
                    currency=pay_curr or market_currency,
                    pay_period=pay_period,
                    source_posting_id=source_posting_id,
                    source_vendor=source_vendor,
                    source_attribution_text=src_attr_text,
                    source_attribution_url=src_attr_url,
                    query_fingerprint=query_fingerprint,
                    query_variant=query,
                    page_number=page,
                    sort_order=self.contract.default_sort_order,
                )
            )

        has_more = bool(next_cursor) and len(raw_items) > 0
        return SearchPageResult(
            provider=self.contract.provider_id,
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
            next_cursor=next_cursor,
            snapshot_watermark=snapshot_watermark,
            quota_telemetry=quota_telemetry,
            http_status=http_status,
            latency_ms=latency_ms,
            retries_used=retries_used,
            sort_order=self.contract.default_sort_order,
            truncated_or_capped=bool(
                (total_reported is not None and total_reported > page_size * 2) or has_more
            ),
        )


def _extract_api_error(response: httpx.Response) -> tuple[str | None, str | None]:
    try:
        body = response.json()
    except Exception:
        return None, None
    if not isinstance(body, dict):
        return None, None
    err = body.get("error")
    if isinstance(err, dict):
        code = str(err.get("code") or "").strip() or None
        msg = str(err.get("message") or "").strip() or None
        return code, msg
    return None, None
