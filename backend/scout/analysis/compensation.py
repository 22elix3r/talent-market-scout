"""Deterministic compensation parsing, normalization, exclusions and quartile interpolation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from scout.contracts.graph_io import PayMention
from scout.contracts.provider import NormalizedPosting

HOURLY_TO_ANNUAL_HOURS = 2080.0
MONTHLY_TO_ANNUAL_MONTHS = 12.0

_ONE_SIDED_RE = re.compile(
    r"\b(?:up\s+to|starting\s+(?:at|from)|from\s+[₹$]?\d|minimum|at\s+least)\b|\+",
    re.IGNORECASE,
)
_PART_TIME_RE = re.compile(
    r"\b(?:part[\s-]?time|variable\s+hours|as\s+needed|prn)\b", re.IGNORECASE
)
_TOTAL_COMP_RE = re.compile(
    r"\b(?:ote|total\s+comp(?:ensation)?|ctc|with\s+bonus|equity\s+included)\b", re.IGNORECASE
)
_BASE_COMP_RE = re.compile(r"\b(?:base\s+salary|base\s+pay|annual\s+base)\b", re.IGNORECASE)

# Strict numeric, currency, range and unit fragments:
# - _NUM requires at least one leading digit so punctuation like "," never matches
# - Currency prefixes and unit suffixes enforce word boundaries so prose like
#   "doctors, patients" ("rs, pa") or "5 credits" ("5 cr") cannot trigger false matches.
_NUM = r"\d+(?:,\d+)*(?:\.\d+)?"
_RANGE_SEP = r"(?:[-–—]|\bto\b)"
_INR_PREFIX = r"(?:₹|\brs\.?|\binr\b)"
_ANNUAL_UNIT = r"(?:/\s*(?:yr|year)\b|\bper\s+(?:year|annum)\b|\bannual(?:ly)?\b|\bp\.a\.(?!\w)|\bp\.?a\b)"
_MONTHLY_UNIT = r"(?:/\s*mo(?:nth)?\b|\bper\s+month\b|\bmonthly\b|\bp\.m\.(?!\w)|\bp\.?m\b)"
_HOURLY_UNIT = r"(?:/\s*(?:hr|hour)\b|\bper\s+hour\b|\bhourly\b)"

# Explicit INR LPA / Lakhs / Crore / Monthly patterns
_INR_LPA_RANGE_RE = re.compile(
    rf"(?:{_INR_PREFIX}\s*)?(\d+(?:\.\d+)?)\s*{_RANGE_SEP}\s*(?:{_INR_PREFIX}\s*)?(\d+(?:\.\d+)?)\s*(?:\blpa\b|\blakhs?\b(?:\s*(?:per\s+annum\b|p\.a\.(?!\w)|p\.?a\b|annual\b))?)",
    re.IGNORECASE,
)
_INR_LPA_SINGLE_RE = re.compile(
    rf"(?:{_INR_PREFIX}\s*)?(\d+(?:\.\d+)?)\s*(?:\blpa\b|\blakhs?\s*(?:per\s+annum\b|p\.a\.(?!\w)|p\.?a\b|annual\b))",
    re.IGNORECASE,
)
_INR_CRORE_RE = re.compile(
    rf"(?:{_INR_PREFIX}\s*)?(\d+(?:\.\d+)?)(?:\s*{_RANGE_SEP}\s*(?:{_INR_PREFIX}\s*)?(\d+(?:\.\d+)?))?\s*\b(?:cr|crores?)\b(?:\s*(?:per\s+annum\b|p\.a\.(?!\w)|p\.?a\b|annual\b))?",
    re.IGNORECASE,
)
_INR_MONTHLY_RE = re.compile(
    rf"{_INR_PREFIX}\s*({_NUM})(?:\s*{_RANGE_SEP}\s*(?:{_INR_PREFIX}\s*)?({_NUM}))?\s*{_MONTHLY_UNIT}",
    re.IGNORECASE,
)
_INR_ANNUAL_NUM_RE = re.compile(
    rf"{_INR_PREFIX}\s*({_NUM})(?:\s*{_RANGE_SEP}\s*(?:{_INR_PREFIX}\s*)?({_NUM}))?\s*{_ANNUAL_UNIT}",
    re.IGNORECASE,
)

# Explicit USD Annual / Monthly / Hourly patterns
_USD_ANNUAL_RANGE_RE = re.compile(
    rf"\$\s*({_NUM})\s*(k\b)?\s*{_RANGE_SEP}\s*\$?\s*({_NUM})\s*(k\b)?\s*{_ANNUAL_UNIT}",
    re.IGNORECASE,
)
_USD_ANNUAL_SINGLE_RE = re.compile(
    rf"\$\s*({_NUM})\s*(k\b)?\s*{_ANNUAL_UNIT}",
    re.IGNORECASE,
)
_USD_HOURLY_RE = re.compile(
    rf"\$\s*({_NUM})(?:\s*{_RANGE_SEP}\s*\$?\s*({_NUM}))?\s*{_HOURLY_UNIT}",
    re.IGNORECASE,
)
_USD_MONTHLY_RE = re.compile(
    rf"\$\s*({_NUM})(?:\s*{_RANGE_SEP}\s*\$?\s*({_NUM}))?\s*{_MONTHLY_UNIT}",
    re.IGNORECASE,
)
# Explicit GBP / CAD / AUD annual & hourly patterns
_GBP_ANNUAL_RANGE_RE = re.compile(
    rf"£\s*({_NUM})\s*(k\b)?\s*{_RANGE_SEP}\s*£?\s*({_NUM})\s*(k\b)?(?:\s*{_ANNUAL_UNIT})?",
    re.IGNORECASE,
)
_GBP_ANNUAL_SINGLE_RE = re.compile(
    rf"£\s*({_NUM})\s*(k\b)?\s*{_ANNUAL_UNIT}",
    re.IGNORECASE,
)
_CAD_AUD_ANNUAL_RANGE_RE = re.compile(
    rf"(C\$|\bCAD\b\s*\$?|A\$|\bAUD\b\s*\$?)\s*({_NUM})\s*(k\b)?\s*{_RANGE_SEP}\s*(?:C\$|A\$|\$)?\s*({_NUM})\s*(k\b)?\s*{_ANNUAL_UNIT}",
    re.IGNORECASE,
)
_FOREIGN_CURRENCY_RE = re.compile(
    rf"(?:€|\bEUR\b|\bJPY\b|\bCHF\b|\bAED\b|\bSGD\b)\s*{_NUM}", re.IGNORECASE
)
_ANY_EXPLICIT_MONEY_RE = re.compile(
    rf"(?:{_INR_PREFIX}|\$)\s*{_NUM}(?:\s*(?:k\b|lpa\b|lakhs?\b|cr\b|crores?\b))?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PayEvaluation:
    """Deterministic compensation classification for one job posting."""

    disclosed: bool
    comparable: bool
    predicted_excluded: bool
    status: Literal[
        "comparable",
        "disclosed_non_comparable",
        "predicted_excluded",
        "missing",
        "excluded",
    ]
    annual_amount: float | None
    currency: str | None
    original_display: str | None
    normalization_method: str | None
    exclusion_reason: str | None
    annualization_assumption: str | None = None
    compensation_type: Literal["base", "total_comp", "unspecified"] = "unspecified"


def normalize_predicted_flag(raw_flag: bool | int | str | None) -> bool:
    """Normalize Adzuna string/numeric/boolean salary_is_predicted flags safely."""
    if raw_flag is None:
        return False
    if isinstance(raw_flag, bool):
        return raw_flag
    if isinstance(raw_flag, (int, float)):
        return int(raw_flag) != 0
    return str(raw_flag).strip().lower() in {"1", "true", "yes", "y"}


def _to_number(text: str, is_k: bool = False) -> float:
    cleaned = text.replace(",", "").strip()
    if not cleaned:
        raise ValueError(f"Empty numeric token in compensation span: {text!r}")
    val = float(cleaned)
    return val * 1000.0 if is_k else val


def parse_pay_mention_from_text(text: str) -> PayMention | None:
    """Deterministically parse an explicit compensation mention from a title or snippet."""
    if not text:
        return None
    comp_type: Literal["base", "total_comp", "unspecified"] = (
        "total_comp"
        if _TOTAL_COMP_RE.search(text)
        else ("base" if _BASE_COMP_RE.search(text) else "unspecified")
    )
    is_part_time = bool(_PART_TIME_RE.search(text))

    # Foreign currency check first
    f_match = _FOREIGN_CURRENCY_RE.search(text)
    if f_match and not _USD_ANNUAL_RANGE_RE.search(text) and not _INR_LPA_RANGE_RE.search(text):
        return PayMention(
            quoted_span=f_match.group(0),
            currency="OTHER",
            period="unknown",
            compensation_type=comp_type,
        )

    # GBP Annual range / single
    m = _GBP_ANNUAL_RANGE_RE.search(text)
    if m and not _ONE_SIDED_RE.search(text[max(0, m.start() - 14) : m.end() + 8]):
        lo = _to_number(m.group(1), bool(m.group(2)))
        hi = _to_number(m.group(3), bool(m.group(4)))
        if (
            lo >= 10_000
            or m.group(2)
            or "year" in m.group(0).lower()
            or "annum" in m.group(0).lower()
        ):
            return PayMention(
                quoted_span=m.group(0).strip(),
                currency="GBP",
                period="annual",
                amount_min=lo,
                amount_max=hi,
                compensation_type=comp_type,
            )

    m = _GBP_ANNUAL_SINGLE_RE.search(text)
    if m:
        amt = _to_number(m.group(1), bool(m.group(2)))
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="GBP",
            period="annual",
            amount_min=amt,
            amount_max=amt,
            compensation_type=comp_type,
        )

    # CAD / AUD Annual range
    m = _CAD_AUD_ANNUAL_RANGE_RE.search(text)
    if m:
        prefix = m.group(1).upper()
        curr_ca: Literal["CAD", "AUD"] = "CAD" if prefix.startswith("C") else "AUD"
        lo = _to_number(m.group(2), bool(m.group(3)))
        hi = _to_number(m.group(4), bool(m.group(5)))
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency=curr_ca,
            period="annual",
            amount_min=lo,
            amount_max=hi,
            compensation_type=comp_type,
        )

    # Check one-sided qualifiers attached to a money span
    if _ONE_SIDED_RE.search(text):
        money_m = _ANY_EXPLICIT_MONEY_RE.search(text)
        if money_m:
            span_start = max(0, money_m.start() - 18)
            span_end = min(len(text), money_m.end() + 18)
            snippet_span = text[span_start:span_end].strip()
            if _ONE_SIDED_RE.search(snippet_span):
                curr: Literal["INR", "USD", "OTHER", "UNKNOWN"] = (
                    "INR"
                    if any(tok in snippet_span.lower() for tok in ("₹", "lpa", "lakh", "inr", "rs"))
                    else ("USD" if "$" in snippet_span else "UNKNOWN")
                )
                return PayMention(
                    quoted_span=snippet_span[:120],
                    currency=curr,
                    period="unknown",
                    amount_min=None,
                    amount_max=None,
                    compensation_type=comp_type,
                )

    # INR LPA range
    m = _INR_LPA_RANGE_RE.search(text)
    if m:
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="INR",
            period="annual",
            amount_min=float(m.group(1)) * 100_000.0,
            amount_max=float(m.group(2)) * 100_000.0,
            compensation_type=comp_type,
        )

    # INR LPA single
    m = _INR_LPA_SINGLE_RE.search(text)
    if m:
        amt = float(m.group(1)) * 100_000.0
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="INR",
            period="annual",
            amount_min=amt,
            amount_max=amt,
            compensation_type=comp_type,
        )

    # INR Crore
    m = _INR_CRORE_RE.search(text)
    if m:
        lo = float(m.group(1)) * 10_000_000.0
        hi = float(m.group(2)) * 10_000_000.0 if m.group(2) else lo
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="INR",
            period="annual",
            amount_min=lo,
            amount_max=hi,
            compensation_type=comp_type,
        )

    # INR Monthly
    m = _INR_MONTHLY_RE.search(text)
    if m:
        lo = _to_number(m.group(1))
        hi = _to_number(m.group(2)) if m.group(2) else lo
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="INR",
            period="monthly",
            amount_min=lo,
            amount_max=hi,
            compensation_type=comp_type,
        )

    # INR explicit annual numeric
    m = _INR_ANNUAL_NUM_RE.search(text)
    if m:
        lo = _to_number(m.group(1))
        hi = _to_number(m.group(2)) if m.group(2) else lo
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="INR",
            period="annual",
            amount_min=lo,
            amount_max=hi,
            compensation_type=comp_type,
        )

    # USD Annual range
    m = _USD_ANNUAL_RANGE_RE.search(text)
    if m:
        lo = _to_number(m.group(1), bool(m.group(2)))
        hi = _to_number(m.group(3), bool(m.group(4)))
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="USD",
            period="annual",
            amount_min=lo,
            amount_max=hi,
            compensation_type=comp_type,
        )

    # USD Annual single
    m = _USD_ANNUAL_SINGLE_RE.search(text)
    if m:
        amt = _to_number(m.group(1), bool(m.group(2)))
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="USD",
            period="annual",
            amount_min=amt,
            amount_max=amt,
            compensation_type=comp_type,
        )

    # USD Hourly
    m = _USD_HOURLY_RE.search(text)
    if m:
        lo = _to_number(m.group(1))
        hi = _to_number(m.group(2)) if m.group(2) else lo
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="USD",
            period="hourly",
            amount_min=lo,
            amount_max=hi,
            compensation_type=comp_type,
            is_part_time_ambiguous=is_part_time,
        )

    # USD Monthly
    m = _USD_MONTHLY_RE.search(text)
    if m:
        lo = _to_number(m.group(1))
        hi = _to_number(m.group(2)) if m.group(2) else lo
        return PayMention(
            quoted_span=m.group(0).strip(),
            currency="USD",
            period="monthly",
            amount_min=lo,
            amount_max=hi,
            compensation_type=comp_type,
        )

    # Disclosed money mention with unresolved period (NEVER infer period from salary size!)
    m = _ANY_EXPLICIT_MONEY_RE.search(text)
    if m:
        span = m.group(0).strip()
        curr_u: Literal["INR", "USD", "OTHER", "UNKNOWN"] = (
            "INR" if any(t in span.lower() for t in ("₹", "inr", "rs")) else "USD"
        )
        return PayMention(
            quoted_span=span,
            currency=curr_u,
            period="unknown",
            amount_min=None,
            amount_max=None,
            compensation_type=comp_type,
        )

    return None


def _evaluate_pay_mention(
    mention: PayMention,
    target_currency: str,
) -> PayEvaluation:
    """Convert an explicit snippet PayMention into a PayEvaluation without double conversion."""
    span = mention.quoted_span
    if mention.currency == "OTHER" or (mention.currency not in {"UNKNOWN", target_currency}):
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=mention.currency,
            original_display=span,
            normalization_method=None,
            exclusion_reason=(
                f"Incompatible currency ({mention.currency}) for {target_currency} brief."
            ),
            compensation_type=mention.compensation_type,
        )

    if _ONE_SIDED_RE.search(span):
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=target_currency,
            original_display=span,
            normalization_method=None,
            exclusion_reason="One-sided salary bound (missing min or max endpoint).",
            compensation_type=mention.compensation_type,
        )

    if mention.period in {"unknown", "daily", "weekly"}:
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=target_currency,
            original_display=span,
            normalization_method=None,
            exclusion_reason=(
                f"Unresolved or non-standard pay period ('{mention.period}'); "
                "never inferred from salary size."
            ),
            compensation_type=mention.compensation_type,
        )

    lo = mention.amount_min
    hi = mention.amount_max
    if lo is None and hi is None:
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=target_currency,
            original_display=span,
            normalization_method=None,
            exclusion_reason="Disclosed pay mention lacks complete numeric bounds.",
            compensation_type=mention.compensation_type,
        )
    if lo is None or hi is None:
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=target_currency,
            original_display=span,
            normalization_method=None,
            exclusion_reason="One-sided salary bound excluded from comparable distribution.",
            compensation_type=mention.compensation_type,
        )
    if lo <= 0 or hi <= 0:
        return PayEvaluation(
            disclosed=False,
            comparable=False,
            predicted_excluded=False,
            status="excluded",
            annual_amount=None,
            currency=target_currency,
            original_display=span,
            normalization_method=None,
            exclusion_reason="Nonpositive salary value rejected.",
        )
    if lo > hi:
        return PayEvaluation(
            disclosed=False,
            comparable=False,
            predicted_excluded=False,
            status="excluded",
            annual_amount=None,
            currency=target_currency,
            original_display=span,
            normalization_method=None,
            exclusion_reason="Inverted salary range (min > max) rejected.",
        )

    midpoint = (lo + hi) / 2.0
    if mention.period == "annual":
        method = "Explicit annual fixed pay" if lo == hi else "Midpoint of explicit annual range"
        return PayEvaluation(
            disclosed=True,
            comparable=True,
            predicted_excluded=False,
            status="comparable",
            annual_amount=midpoint,
            currency=target_currency,
            original_display=span,
            normalization_method=method,
            exclusion_reason=None,
            compensation_type=mention.compensation_type,
        )

    if mention.period == "monthly":
        return PayEvaluation(
            disclosed=True,
            comparable=True,
            predicted_excluded=False,
            status="comparable",
            annual_amount=midpoint * MONTHLY_TO_ANNUAL_MONTHS,
            currency=target_currency,
            original_display=span,
            normalization_method="Annualized explicit monthly rate (x12 months)",
            exclusion_reason=None,
            annualization_assumption="Explicit monthly pay annualized at 12 months/year.",
            compensation_type=mention.compensation_type,
        )

    if mention.period == "hourly":
        if mention.is_part_time_ambiguous:
            return PayEvaluation(
                disclosed=True,
                comparable=False,
                predicted_excluded=False,
                status="disclosed_non_comparable",
                annual_amount=None,
                currency=target_currency,
                original_display=span,
                normalization_method=None,
                exclusion_reason="Ambiguous part-time hourly schedule excluded from annual comparable pay.",
                compensation_type=mention.compensation_type,
            )
        return PayEvaluation(
            disclosed=True,
            comparable=True,
            predicted_excluded=False,
            status="comparable",
            annual_amount=midpoint * HOURLY_TO_ANNUAL_HOURS,
            currency=target_currency,
            original_display=span,
            normalization_method="Annualized full-time hourly rate (x2,080 hours: 40h/wk x 52w)",
            exclusion_reason=None,
            annualization_assumption=(
                "Full-time hourly rates annualized using 2,080 hours (40 hours/week x 52 weeks)."
            ),
            compensation_type=mention.compensation_type,
        )

    return PayEvaluation(
        disclosed=False,
        comparable=False,
        predicted_excluded=False,
        status="missing",
        annual_amount=None,
        currency=None,
        original_display=None,
        normalization_method=None,
        exclusion_reason="No valid pay period.",
    )


def _evaluate_structured_pay_with_period(
    posting: NormalizedPosting,
    target_currency: str,
) -> PayEvaluation:
    """Evaluate employer-published structured pay carrying an explicit currency and pay period."""
    assert posting.pay_period is not None
    post_curr = (posting.currency or target_currency).upper()
    period_suffix = {
        "annual": "/yr",
        "monthly": "/mo",
        "hourly": "/hr",
        "daily": "/day",
        "weekly": "/wk",
        "unknown": "",
    }[posting.pay_period]
    disp = f"{_format_raw_bounds(posting.salary_min, posting.salary_max, post_curr)}{period_suffix}"

    if post_curr != target_currency:
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason=f"Currency mismatch ({post_curr} vs requested {target_currency}).",
        )

    if posting.pay_period in {"unknown", "daily", "weekly"}:
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason=(
                f"Unresolved or non-standard employer pay period ('{posting.pay_period}'); "
                "never inferred from salary size."
            ),
        )

    lo = posting.salary_min
    hi = posting.salary_max
    if lo is None or hi is None:
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason="One-sided structured salary bound excluded from comparable pay.",
        )
    if lo <= 0 or hi <= 0:
        return PayEvaluation(
            disclosed=False,
            comparable=False,
            predicted_excluded=False,
            status="excluded",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason="Nonpositive structured salary rejected.",
        )
    if lo > hi:
        return PayEvaluation(
            disclosed=False,
            comparable=False,
            predicted_excluded=False,
            status="excluded",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason="Inverted structured salary range (min > max) rejected.",
        )

    midpoint = (lo + hi) / 2.0
    if posting.pay_period == "annual":
        method = (
            "Employer-published structured annual fixed pay"
            if lo == hi
            else "Midpoint of employer-published structured annual pay range"
        )
        return PayEvaluation(
            disclosed=True,
            comparable=True,
            predicted_excluded=False,
            status="comparable",
            annual_amount=midpoint,
            currency=post_curr,
            original_display=disp,
            normalization_method=method,
            exclusion_reason=None,
        )

    if posting.pay_period == "monthly":
        return PayEvaluation(
            disclosed=True,
            comparable=True,
            predicted_excluded=False,
            status="comparable",
            annual_amount=midpoint * MONTHLY_TO_ANNUAL_MONTHS,
            currency=post_curr,
            original_display=disp,
            normalization_method="Annualized employer-published monthly pay (x12 months)",
            exclusion_reason=None,
            annualization_assumption="Explicit monthly pay annualized at 12 months/year.",
        )

    # hourly
    combined_text = f"{posting.title_raw} {posting.snippet_sanitized}"
    if _PART_TIME_RE.search(combined_text):
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason=(
                "Ambiguous part-time hourly schedule excluded from annual comparable pay."
            ),
        )
    return PayEvaluation(
        disclosed=True,
        comparable=True,
        predicted_excluded=False,
        status="comparable",
        annual_amount=midpoint * HOURLY_TO_ANNUAL_HOURS,
        currency=post_curr,
        original_display=disp,
        normalization_method="Annualized employer-published hourly rate (x2,080 hours: 40h/wk x 52w)",
        exclusion_reason=None,
        annualization_assumption=(
            "Full-time hourly rates annualized using 2,080 hours (40 hours/week x 52 weeks)."
        ),
    )


def evaluate_posting_pay(
    posting: NormalizedPosting,
    target_currency: str,
    extracted_mention: PayMention | None = None,
    structured_annual_verified: bool = True,
) -> PayEvaluation:
    """Evaluate a posting's compensation strictly separating predicted, disclosed and comparable.

    Precedence:
    1. Employer-published structured pay with explicit period (e.g. Headcount Labs PublicMoney)
       when non-predicted and bounds are present.
    2. Explicit snippet pay mention (extracted or deterministically parsed) when present so
       explicit units (hourly/monthly/LPA/one-sided) are never double-converted or overwritten
       by provider predictions.
    3. Otherwise, non-predicted structured provider salary_min/salary_max when market convention
       is verified annual and currency matches.
    4. Predicted provider salary with no independent explicit snippet pay is excluded from BOTH
       disclosure (D) and comparable (P).
    """
    has_structured = posting.salary_min is not None or posting.salary_max is not None
    if has_structured and posting.pay_period is not None and not posting.salary_is_predicted:
        return _evaluate_structured_pay_with_period(posting, target_currency)

    snippet_mention = extracted_mention or parse_pay_mention_from_text(
        f"{posting.title_raw} {posting.snippet_sanitized}"
    )
    if snippet_mention is not None:
        return _evaluate_pay_mention(snippet_mention, target_currency)

    # No explicit pay text in snippet; inspect structured provider fields
    if not has_structured:
        return PayEvaluation(
            disclosed=False,
            comparable=False,
            predicted_excluded=False,
            status="missing",
            annual_amount=None,
            currency=None,
            original_display=None,
            normalization_method=None,
            exclusion_reason="No salary disclosed in posting.",
        )

    if posting.salary_is_predicted:
        disp = _format_raw_bounds(posting.salary_min, posting.salary_max, posting.currency)
        return PayEvaluation(
            disclosed=False,
            comparable=False,
            predicted_excluded=True,
            status="predicted_excluded",
            annual_amount=None,
            currency=posting.currency,
            original_display=f"{disp} (provider-predicted)",
            normalization_method=None,
            exclusion_reason="Excluded provider-predicted salary (not employer-disclosed).",
        )

    if not structured_annual_verified:
        disp = _format_raw_bounds(posting.salary_min, posting.salary_max, posting.currency)
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=posting.currency,
            original_display=disp,
            normalization_method=None,
            exclusion_reason="Structured provider pay lacks verified pay period for this market.",
        )

    post_curr = (posting.currency or target_currency).upper()
    disp = _format_raw_bounds(posting.salary_min, posting.salary_max, post_curr)
    if post_curr != target_currency:
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason=f"Currency mismatch ({post_curr} vs requested {target_currency}).",
        )

    lo = posting.salary_min
    hi = posting.salary_max
    if lo is None or hi is None:
        return PayEvaluation(
            disclosed=True,
            comparable=False,
            predicted_excluded=False,
            status="disclosed_non_comparable",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason="One-sided structured salary bound excluded from comparable pay.",
        )
    if lo <= 0 or hi <= 0:
        return PayEvaluation(
            disclosed=False,
            comparable=False,
            predicted_excluded=False,
            status="excluded",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason="Nonpositive structured salary rejected.",
        )
    if lo > hi:
        return PayEvaluation(
            disclosed=False,
            comparable=False,
            predicted_excluded=False,
            status="excluded",
            annual_amount=None,
            currency=post_curr,
            original_display=disp,
            normalization_method=None,
            exclusion_reason="Inverted structured salary range (min > max) rejected.",
        )

    midpoint = (lo + hi) / 2.0
    method = (
        "Verified structured annual fixed salary"
        if lo == hi
        else "Midpoint of verified structured annual salary range"
    )
    return PayEvaluation(
        disclosed=True,
        comparable=True,
        predicted_excluded=False,
        status="comparable",
        annual_amount=midpoint,
        currency=post_curr,
        original_display=disp,
        normalization_method=method,
        exclusion_reason=None,
    )


def _currency_symbol(currency: str | None) -> str:
    return {
        "INR": "₹",
        "USD": "$",
        "GBP": "£",
        "CAD": "C$",
        "AUD": "A$",
    }.get((currency or "USD").upper(), "$")


def round_half_up(amount: float) -> int:
    """Round a currency display value half-up so Python and JS Intl/Math.round always agree."""
    return int(Decimal(str(amount)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _format_decimal_half_up(amount: float, places: int) -> str:
    """Format a decimal value with deterministic half-up rounding matching JS toFixed."""
    quant = Decimal("1") if places <= 0 else Decimal(f"1.{'0' * places}")
    return str(Decimal(str(amount)).quantize(quant, rounding=ROUND_HALF_UP))


def _format_raw_bounds(lo: float | None, hi: float | None, currency: str | None) -> str:
    sym = _currency_symbol(currency)
    if lo is not None and hi is not None:
        lo_r = round_half_up(lo)
        hi_r = round_half_up(hi)
        if lo_r == hi_r:
            return f"{sym}{lo_r:,}"
        return f"{sym}{lo_r:,}–{sym}{hi_r:,}"
    if lo is not None:
        return f"{sym}{round_half_up(lo):,}+"
    if hi is not None:
        return f"Up to {sym}{round_half_up(hi):,}"
    return "Unspecified"


def linear_percentile(sorted_values: list[float], q: float) -> float:
    """Exact linear interpolation at rank (P - 1) * q without intermediate rounding."""
    n = len(sorted_values)
    if n == 0:
        raise ValueError("Cannot compute percentile of an empty list.")
    if n == 1:
        return float(sorted_values[0])
    rank = (n - 1) * q
    lo_idx = int(rank)
    hi_idx = min(lo_idx + 1, n - 1)
    frac = rank - lo_idx
    return float(sorted_values[lo_idx] + (sorted_values[hi_idx] - sorted_values[lo_idx]) * frac)


def format_pct_half_up(ratio: float, places: int = 1) -> str:
    """Format a [0, 1] ratio as a percentage with half-up rounding matching JS toFixed."""
    return f"{_format_decimal_half_up(ratio * 100.0, places)}%"


def format_currency_amount(amount: float | None, currency: str) -> str:
    """Format an annual currency value cleanly for display using half-up rounding."""
    if amount is None:
        return "Unavailable"
    rounded = round_half_up(amount)
    code = currency.upper()
    if code == "INR":
        if rounded >= 10_000_000:
            return f"₹{_format_decimal_half_up(rounded / 10_000_000, 2)} Cr (₹{rounded:,})"
        if rounded >= 100_000:
            return f"₹{_format_decimal_half_up(rounded / 100_000, 1)} LPA (₹{rounded:,})"
        return f"₹{rounded:,}"
    sym = _currency_symbol(code)
    return f"{sym}{rounded:,}"
