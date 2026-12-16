"""Deterministic posting normalization, deduplication, hard filtering and reconciliation."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

from scout.analysis.compensation import normalize_predicted_flag
from scout.contracts.graph_io import SearchPlan
from scout.contracts.provider import NormalizedPosting, RawPosting
from scout.security import sanitize_untrusted_ad_text, validate_external_link

_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\s]")


def _norm_text(value: str | None) -> str:
    if not value:
        return ""
    return _WS_RE.sub(" ", _PUNCT_RE.sub(" ", value.lower())).strip()


def _snippet_fingerprint(snippet: str) -> str:
    cleaned = _norm_text(snippet)
    if len(cleaned) < 20:
        return ""
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:24]


def _detect_work_mode(title: str, snippet: str) -> str:
    combined = f"{title} {snippet}".lower()
    if re.search(r"\b(?:remote|work\s+from\s+home|wfh)\b", combined):
        if re.search(r"\bhybrid\b", combined):
            return "hybrid"
        return "remote"
    if re.search(r"\bhybrid\b", combined):
        return "hybrid"
    if re.search(r"\b(?:on[\s-]?site|in[\s-]?office|work\s+from\s+office|wfo)\b", combined):
        return "onsite"
    return "unspecified"


def _detect_seniority(title: str) -> str | None:
    lower = title.lower()
    if re.search(r"\b(?:intern|internship|trainee)\b", lower):
        return "intern"
    if re.search(r"\b(?:staff|principal|distinguished)\b", lower):
        return "staff"
    if re.search(r"\b(?:manager|director|vp|head\s+of)\b", lower):
        return "manager"
    if re.search(r"\b(?:lead|tech\s+lead|team\s+lead)\b", lower):
        return "lead"
    if re.search(r"\b(?:senior|sr\.?)\b", lower):
        return "senior"
    if re.search(r"\b(?:junior|jr\.?|entry[\s-]?level|associate|fresher)\b", lower):
        return "junior"
    return None


def _keyword_matches(keyword: str, haystack: str) -> bool:
    """Case-insensitive phrase/token match avoiding partial word false hits."""
    kw = keyword.strip()
    if not kw:
        return False
    escaped = re.escape(kw)
    prefix = r"\b" if kw[0].isalnum() else ""
    suffix = r"\b" if kw[-1].isalnum() else ""
    return bool(re.search(f"{prefix}{escaped}{suffix}", haystack, flags=re.IGNORECASE))


def _check_hard_filters(
    posting: NormalizedPosting,
    plan: SearchPlan,
    as_of: datetime,
    effective_lookback_days: int,
) -> tuple[str, str | None]:
    """Reject explicit date, work-mode, seniority, or keyword conflicts deterministically."""
    # Date window check (only when created_at_utc is present).
    # Use the exact same cutoff as BriefScope.window_start_utc and trailing-window metrics
    # so postings slightly older than the lookback window (e.g. 30.03d on a 30d search) are
    # excluded up front instead of creating split totals (e.g. 45 relevant vs 44 in last 30d).
    if posting.created_at_utc is not None:
        cutoff = as_of - timedelta(days=effective_lookback_days)
        if posting.created_at_utc < cutoff:
            return "excluded", "stale_date"

    # Explicit work mode conflict
    if plan.work_mode != "any" and posting.work_mode_detected != "unspecified":
        if plan.work_mode == "remote" and posting.work_mode_detected == "onsite":
            return "excluded", "wrong_work_mode"
        if plan.work_mode == "onsite" and posting.work_mode_detected == "remote":
            return "excluded", "wrong_work_mode"

    # Explicit seniority conflict (only reject clear mismatches like intern for senior request)
    if plan.seniority != "any" and posting.seniority_detected is not None:
        incompatible: dict[str, set[str]] = {
            "senior": {"intern", "junior"},
            "staff": {"intern", "junior"},
            "lead": {"intern", "junior"},
            "manager": {"intern", "junior"},
            "junior": {"staff", "manager"},
            "intern": {"senior", "staff", "lead", "manager"},
        }
        if posting.seniority_detected in incompatible.get(plan.seniority, set()):
            return "excluded", "wrong_seniority"

    # Local keyword filters evaluated transparently over posting title + sanitized snippet
    if plan.exclude_keywords or plan.include_keywords:
        haystack = f"{posting.title_raw} {posting.snippet_sanitized or ''}"
        for kw in plan.exclude_keywords:
            if _keyword_matches(kw, haystack):
                return "excluded", f"excluded_keyword:{kw}"
        if plan.include_keywords and not any(
            _keyword_matches(kw, haystack) for kw in plan.include_keywords
        ):
            return "excluded", "missing_include_keyword"

    return "candidate", None


def normalize_and_deduplicate(
    raw_postings: list[RawPosting],
    existing_postings: dict[str, NormalizedPosting],
    plan: SearchPlan,
    as_of: datetime,
    effective_lookback_days: int,
    query_round: int,
) -> tuple[dict[str, NormalizedPosting], list[str], int, int, list[NormalizedPosting]]:
    """Normalize new raw rows, deduplicate against existing state and return updates.

    Returns:
      (merged_postings, newly_added_candidate_ids, invalid_count, duplicate_count, duplicate_records)
    """
    merged = dict(existing_postings)
    # Build lookup indexes from existing records
    by_provider_key: dict[tuple[str, str], str] = {}
    by_content_key: dict[tuple[str, str, str, str], str] = {}

    for pid, post in merged.items():
        by_provider_key[(post.provider, post.provider_id)] = pid
        for extra_pid in post.source_provider_ids:
            by_provider_key[(post.provider, extra_pid)] = pid
        if (
            post.employer_normalized
            and post.title_normalized
            and post.location_normalized
            and post.snippet_fingerprint
        ):
            by_content_key[
                (
                    post.employer_normalized,
                    post.title_normalized,
                    post.location_normalized,
                    post.snippet_fingerprint,
                )
            ] = pid

    new_candidate_ids: list[str] = []
    invalid_count = 0
    duplicate_count = 0
    duplicate_records: list[NormalizedPosting] = []

    for raw in raw_postings:
        title_clean = raw.title.strip()
        if not raw.provider_id.strip() or not title_clean:
            invalid_count += 1
            continue

        snippet_clean = sanitize_untrusted_ad_text(raw.description_snippet, max_chars=1200)
        snippet_fp = _snippet_fingerprint(snippet_clean)
        title_norm = _norm_text(title_clean)
        emp_raw = raw.company_display_name.strip() if raw.company_display_name else None
        emp_norm = _norm_text(emp_raw) if emp_raw else None
        loc_raw = raw.location_display_name.strip() if raw.location_display_name else None
        loc_norm = _norm_text(loc_raw) if loc_raw else None

        posting_id = f"{raw.provider}:{raw.provider_id}"
        content_hash = hashlib.sha256(
            f"{title_norm}|{emp_norm or ''}|{loc_norm or ''}|{snippet_fp}".encode()
        ).hexdigest()[:24]

        candidate = NormalizedPosting(
            posting_id=posting_id,
            provider=raw.provider,
            provider_id=raw.provider_id,
            source_provider_ids=[raw.provider_id],
            redirect_url=validate_external_link(raw.redirect_url),
            title_raw=title_clean,
            title_normalized=title_norm,
            employer_raw=emp_raw,
            employer_normalized=emp_norm,
            location_raw=loc_raw,
            location_normalized=loc_norm,
            location_area=list(raw.location_area),
            country_code=plan.country_code,
            created_at_utc=raw.created_at,
            first_seen_at_utc=raw.first_seen_at,
            updated_at_utc=raw.updated_at,
            snippet_raw=raw.description_snippet,
            snippet_sanitized=snippet_clean,
            snippet_fingerprint=snippet_fp,
            salary_min=raw.salary_min,
            salary_max=raw.salary_max,
            salary_is_predicted=normalize_predicted_flag(raw.salary_is_predicted),
            currency=raw.currency or plan.currency,
            pay_period=raw.pay_period,
            source_posting_id=raw.source_posting_id,
            source_vendor=raw.source_vendor,
            source_attribution_text=raw.source_attribution_text,
            source_attribution_url=validate_external_link(raw.source_attribution_url),
            work_mode_detected=_detect_work_mode(title_clean, snippet_clean),  # type: ignore[arg-type]
            seniority_detected=_detect_seniority(title_clean),
            query_fingerprint=raw.query_fingerprint,
            query_variant=raw.query_variant,
            query_round=query_round,
            page_number=raw.page_number,
            content_hash=content_hash,
        )

        # 1. Exact provider ID duplicate
        prov_key = (candidate.provider, candidate.provider_id)
        if prov_key in by_provider_key:
            rep_id = by_provider_key[prov_key]
            duplicate_count += 1
            duplicate_records.append(candidate.model_copy(update={"duplicate_of": rep_id}))
            continue

        # 2. High-confidence cross-ID repeat: matching employer + title + location + nonempty snippet
        content_key: tuple[str, str, str, str] | None = None
        if emp_norm and title_norm and loc_norm and snippet_fp:
            content_key = (emp_norm, title_norm, loc_norm, snippet_fp)
            if content_key in by_content_key:
                rep_id = by_content_key[content_key]
                rep = merged[rep_id]
                sources = list(rep.source_provider_ids)
                if candidate.provider_id not in sources:
                    sources.append(candidate.provider_id)
                # Retain newest representative metadata while keeping stable posting_id & sources
                use_newer = candidate.created_at_utc is not None and (
                    rep.created_at_utc is None or candidate.created_at_utc > rep.created_at_utc
                )
                updated_rep = rep.model_copy(
                    update={
                        "source_provider_ids": sources,
                        "created_at_utc": (
                            candidate.created_at_utc if use_newer else rep.created_at_utc
                        ),
                    }
                )
                merged[rep_id] = updated_rep
                by_provider_key[prov_key] = rep_id
                duplicate_count += 1
                duplicate_records.append(candidate.model_copy(update={"duplicate_of": rep_id}))
                continue

        # Apply deterministic hard filters
        hf_status, hf_reason = _check_hard_filters(candidate, plan, as_of, effective_lookback_days)
        candidate = candidate.model_copy(
            update={
                "hard_filter_status": hf_status,
                "hard_filter_reason": hf_reason,
            }
        )

        merged[posting_id] = candidate
        by_provider_key[prov_key] = posting_id
        if content_key is not None:
            by_content_key[content_key] = posting_id
        if hf_status == "candidate":
            new_candidate_ids.append(posting_id)

    return merged, new_candidate_ids, invalid_count, duplicate_count, duplicate_records
