"""Deterministic Client Draft Job Ad Comparator against an observed MarketBrief."""

from __future__ import annotations

import re

from scout.analysis.compensation import (
    HOURLY_TO_ANNUAL_HOURS,
    MONTHLY_TO_ANNUAL_MONTHS,
    format_currency_amount,
    parse_pay_mention_from_text,
)
from scout.analysis.skills import extract_verified_skills_from_text
from scout.contracts.api import DraftJDCompareRequest, DraftJDComparisonResponse
from scout.contracts.brief import MarketBrief

_JARGON_TITLE_RE = re.compile(
    r"\b(?:ninja|rockstar|rock\s+star|guru|wizard|superhero|unicorn|evangelist|level\s+[ivx\d]+|l[3-8]|band\s+\d+)\b",
    re.IGNORECASE,
)
_STOPWORDS = {"a", "an", "the", "of", "and", "or", "for", "in", "at", "with", "to", "-", "/", "|"}


def _title_tokens(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9+#]+", title.lower())
    return {w for w in words if w not in _STOPWORDS and len(w) > 1}


def _annualize_offered_pay(
    pay_min: float | None,
    pay_max: float | None,
    period: str,
) -> tuple[float | None, str]:
    """Convert optional offered pay bounds to an annual midpoint with clear provenance note."""
    if pay_min is None and pay_max is None:
        return None, "Not specified"
    lo = pay_min if pay_min is not None else pay_max
    hi = pay_max if pay_max is not None else pay_min
    assert lo is not None and hi is not None
    if lo > hi:
        lo, hi = hi, lo
    midpoint = (lo + hi) / 2.0
    if period == "monthly":
        return midpoint * MONTHLY_TO_ANNUAL_MONTHS, "Annualized from client monthly pay (x12)"
    if period == "hourly":
        return midpoint * HOURLY_TO_ANNUAL_HOURS, "Annualized from client hourly rate (x2,080)"
    return midpoint, "Client annual pay midpoint"


def compare_draft_jd_to_brief(
    brief: MarketBrief,
    req: DraftJDCompareRequest,
) -> DraftJDComparisonResponse:
    """Compare a client's draft JD title, pay, and required skills against observed market data."""
    evidence_fact_ids: list[str] = ["demand.relevant_volume"]
    checklist: list[str] = []

    # ------------------------------------------------------------------
    # 1. Title alignment assessment
    # ------------------------------------------------------------------
    rec_title = brief.recommendations.recommended_title
    target_title = rec_title or brief.scope.effective_role
    title_fact_key = brief.recommendations.title_evidence_key or "demand.relevant_volume"
    if title_fact_key not in evidence_fact_ids:
        evidence_fact_ids.append(title_fact_key)

    draft_title_clean = req.draft_title.strip()
    jargon_matches = _JARGON_TITLE_RE.findall(draft_title_clean)
    too_long = len(draft_title_clean) > 70

    if not rec_title:
        title_alignment = "no_market_benchmark"
        title_summary = (
            "No observed market title benchmark is available because zero relevant postings were "
            "collected; validate searchable phrasing directly with the hiring manager."
        )
    else:
        dt_norm = draft_title_clean.lower()
        rt_norm = target_title.lower()
        dt_tokens = _title_tokens(draft_title_clean)
        rt_tokens = _title_tokens(target_title)
        overlap = len(dt_tokens & rt_tokens)
        union = len(dt_tokens | rt_tokens) or 1
        jaccard = overlap / union

        if dt_norm == rt_norm:
            title_alignment = "exact_match"
            title_summary = (
                f"Draft title '{draft_title_clean}' matches the most frequent observed market "
                f"title ('{rec_title}')."
            )
        elif jaccard >= 0.55 or (rt_tokens and rt_tokens.issubset(dt_tokens)):
            title_alignment = "strong_match"
            title_summary = (
                f"Draft title '{draft_title_clean}' aligns closely with the top observed market "
                f"title ('{rec_title}')."
            )
        elif overlap >= 1:
            title_alignment = "partial_match"
            title_summary = (
                f"Draft title '{draft_title_clean}' partially overlaps with the leading market "
                f"title ('{rec_title}'); aligning closer to standard search terms can widen reach."
            )
            checklist.append(
                f"Consider updating the posting title from '{draft_title_clean}' toward "
                f"'{rec_title}' to match how candidates search in {brief.scope.normalized_location}."
            )
        else:
            title_alignment = "mismatch"
            title_summary = (
                f"Draft title '{draft_title_clean}' diverges from the observed market benchmark "
                f"('{rec_title}'), which may reduce search impression volume."
            )
            checklist.append(
                f"Replace non-standard title '{draft_title_clean}' with a candidate-searchable "
                f"title anchored on '{rec_title}'."
            )

    if jargon_matches:
        unique_jargon = sorted({m.strip() for m in jargon_matches})
        checklist.append(
            f"Remove internal grade or buzzword phrasing ({', '.join(unique_jargon)}) from the "
            "job title so job-board matching algorithms rank the ad accurately."
        )
    if too_long:
        checklist.append(
            f"Shorten the job title ({len(draft_title_clean)} chars) to <=60 characters so it "
            "does not truncate on mobile search results."
        )

    title_assessment: dict[str, object] = {
        "draft_title": draft_title_clean,
        "recommended_title": rec_title,
        "alignment": title_alignment,
        "jargon_detected": sorted({m.strip() for m in jargon_matches}),
        "summary": title_summary,
        "evidence_key": title_fact_key,
    }

    # ------------------------------------------------------------------
    # 2. Compensation competitiveness assessment
    # ------------------------------------------------------------------
    comp = brief.compensation
    pay_fact_key = "compensation.median_and_band"
    evidence_fact_ids.append(pay_fact_key)

    client_curr = req.offered_currency or comp.currency
    client_annual: float | None = None
    pay_source_note = "Not disclosed in draft"

    if req.offered_pay_min is not None or req.offered_pay_max is not None:
        client_annual, pay_source_note = _annualize_offered_pay(
            req.offered_pay_min, req.offered_pay_max, req.offered_period
        )
    else:
        parsed_mention = parse_pay_mention_from_text(f"{req.draft_title} {req.draft_text}")
        if (
            parsed_mention is not None
            and parsed_mention.amount_min is not None
            and parsed_mention.amount_max is not None
            and parsed_mention.period in {"annual", "monthly", "hourly"}
        ):
            if parsed_mention.currency in {"INR", "USD", "GBP", "CAD", "AUD"}:
                client_curr = parsed_mention.currency
            client_annual, pay_source_note = _annualize_offered_pay(
                parsed_mention.amount_min, parsed_mention.amount_max, parsed_mention.period
            )
            pay_source_note = f"Parsed from draft text ({parsed_mention.quoted_span})"

    p25_disp = format_currency_amount(comp.p25, comp.currency) if comp.p25 is not None else None
    med_disp = (
        format_currency_amount(comp.median, comp.currency) if comp.median is not None else None
    )
    p75_disp = format_currency_amount(comp.p75, comp.currency) if comp.p75 is not None else None

    delta_vs_median_pct: float | None = None
    pay_position: str
    pay_summary: str

    if client_annual is None:
        pay_position = "not_disclosed"
        pay_summary = (
            f"No pay band was supplied or detected in the draft JD. In this market, "
            f"{comp.disclosed_count}/{comp.relevant_count} ({comp.disclosure_rate:.0%}) of "
            "observed postings disclose explicit pay."
        )
        if comp.comparable_count >= 5 and p25_disp and p75_disp:
            checklist.append(
                f"Add an explicit salary range to the job ad (observed market middle 50%: "
                f"{p25_disp}–{p75_disp}/year, median {med_disp}) to improve qualified apply conversion."
            )
        else:
            checklist.append(
                "Confirm the client's approved pay range and include explicit pay on the listing "
                "to stand out from non-transparent competitors."
            )
    elif comp.comparable_count < 5 or comp.p25 is None or comp.median is None or comp.p75 is None:
        pay_position = "no_market_benchmark"
        pay_summary = (
            f"Client draft indicates {format_currency_amount(client_annual, client_curr)}/year "
            f"({pay_source_note}), but only {comp.comparable_count} comparable market postings "
            "were observed (<5 threshold), so pay positioning cannot be reliably benchmarked."
        )
    elif client_curr != comp.currency:
        pay_position = "currency_mismatch"
        pay_summary = (
            f"Draft pay is in {client_curr} while the market brief is denominated in "
            f"{comp.currency}; direct comparison is suppressed without verified FX assumptions."
        )
        checklist.append(
            f"Align pay disclosure currency ({client_curr}) to the local candidate market "
            f"currency ({comp.currency})."
        )
    else:
        delta_vs_median_pct = round(((client_annual - comp.median) / comp.median) * 100.0, 1)
        client_disp = format_currency_amount(client_annual, client_curr)
        if client_annual < comp.p25:
            pay_position = "below_p25"
            pay_summary = (
                f"Offered midpoint ({client_disp}/year) sits below the observed market 25th "
                f"percentile ({p25_disp}, {delta_vs_median_pct:+.1f}% vs median {med_disp}). "
                "Expect slower applicant flow or higher offer decline risk."
            )
            checklist.append(
                f"Flag compensation gap with the client: draft midpoint ({client_disp}) trails "
                f"market P25 ({p25_disp}); recommend adjusting toward {p25_disp}–{med_disp} or "
                "re-scoping seniority requirements."
            )
        elif client_annual <= comp.p75:
            pay_position = "competitive_band"
            half = (
                "upper half (Median–P75)"
                if client_annual >= comp.median
                else "lower half (P25–Median)"
            )
            pay_summary = (
                f"Offered midpoint ({client_disp}/year) is competitive inside the observed "
                f"middle 50% ({p25_disp}–{p75_disp}), landing in the {half} "
                f"({delta_vs_median_pct:+.1f}% vs median {med_disp})."
            )
        else:
            pay_position = "above_p75"
            pay_summary = (
                f"Offered midpoint ({client_disp}/year) exceeds the observed 75th percentile "
                f"({p75_disp}, {delta_vs_median_pct:+.1f}% vs median {med_disp}) — strong "
                "differentiator to highlight prominently at the top of the ad."
            )
            checklist.append(
                f"Highlight the above-market compensation ({client_disp}/year, above P75 {p75_disp}) "
                "in the opening paragraph to maximize qualified click-through."
            )

    pay_assessment: dict[str, object] = {
        "position": pay_position,
        "client_currency": client_curr,
        "client_annual_midpoint": round(client_annual, 2) if client_annual is not None else None,
        "client_annual_display": (
            format_currency_amount(client_annual, client_curr)
            if client_annual is not None
            else None
        ),
        "pay_source_note": pay_source_note,
        "market_currency": comp.currency,
        "market_p25_display": p25_disp,
        "market_median_display": med_disp,
        "market_p75_display": p75_disp,
        "comparable_sample_size": comp.comparable_count,
        "delta_vs_median_pct": delta_vs_median_pct,
        "summary": pay_summary,
        "evidence_key": pay_fact_key,
    }

    # ------------------------------------------------------------------
    # 3. Canonical skill coverage assessment
    # ------------------------------------------------------------------
    draft_spans = extract_verified_skills_from_text(req.draft_title, req.draft_text)
    draft_skills_set = {s.canonical_skill for s in draft_spans if s.canonical_skill}

    benchmark_skills = brief.skills.ranked_skills[:8]
    matched_skills: list[dict[str, object]] = []
    missing_skills: list[dict[str, object]] = []

    for sk in benchmark_skills:
        item = {
            "canonical_skill": sk.canonical_skill,
            "posting_count": sk.posting_count,
            "eligible_denominator": sk.eligible_denominator,
            "market_share": sk.share,
            "evidence_key": sk.evidence_key,
        }
        if sk.canonical_skill in draft_skills_set:
            matched_skills.append(item)
        else:
            missing_skills.append(item)
        if sk.evidence_key not in evidence_fact_ids:
            evidence_fact_ids.append(sk.evidence_key)

    benchmark_names = {s.canonical_skill for s in benchmark_skills}
    extra_draft_skills = sorted(draft_skills_set - benchmark_names)

    top5_names = [s.canonical_skill for s in brief.skills.ranked_skills[:5]]
    top5_hit = sum(1 for name in top5_names if name in draft_skills_set)
    top5_coverage_ratio = round(top5_hit / len(top5_names), 4) if top5_names else 0.0

    if not benchmark_skills:
        skills_summary = (
            "No canonical market skills were verified in this brief to benchmark against."
        )
    else:
        skills_summary = (
            f"Draft covers {top5_hit}/{len(top5_names)} of the top 5 observed market skills "
            f"({len(matched_skills)}/{len(benchmark_skills)} top-8 skills matched)."
        )
        if missing_skills:
            top_missing = missing_skills[:3]
            missing_desc = ", ".join(
                f"{m['canonical_skill']} ({m['posting_count']}/{m['eligible_denominator']})"
                for m in top_missing
            )
            checklist.append(
                f"Verify with the hiring manager whether high-frequency market skills should be "
                f"explicitly listed or positioned as nice-to-have: {missing_desc}."
            )

    if brief.hiring_outlook.label == "Hard to fill":
        checklist.append(
            "Market outlook is Hard to fill: trim non-essential requirements from the draft JD "
            "and highlight fast interview turnaround + role growth."
        )

    if not checklist:
        checklist.append(
            "Draft job ad is well aligned with observed market title, pay band, and core skills; "
            "ready for launch monitoring."
        )

    skills_assessment: dict[str, object] = {
        "draft_verified_skills": sorted(draft_skills_set),
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "extra_draft_skills": extra_draft_skills,
        "top5_coverage_ratio": top5_coverage_ratio,
        "summary": skills_summary,
        "evidence_key": "skills.overview",
    }
    if "skills.overview" not in evidence_fact_ids:
        evidence_fact_ids.append("skills.overview")

    return DraftJDComparisonResponse(
        run_id=brief.metadata.run_id,
        revision_number=brief.metadata.revision_number,
        market_role=brief.scope.effective_role,
        market_location=brief.scope.normalized_location,
        title_assessment=title_assessment,
        pay_assessment=pay_assessment,
        skills_assessment=skills_assessment,
        rewrite_checklist=checklist,
        evidence_fact_ids=evidence_fact_ids,
        caveat=(
            "Comparison is computed deterministically against observed market ad snippets "
            f"(N={brief.demand.relevant_count} relevant ads, P={comp.comparable_count} comparable pay). "
            "Snippet skill counts are a conservative lower bound on full job descriptions."
        ),
    )
