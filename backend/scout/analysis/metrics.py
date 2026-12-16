"""Deterministic market metrics, evidence facts, confidence tags and hiring outlook engine."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from scout.analysis.compensation import (
    PayEvaluation,
    evaluate_posting_pay,
    format_currency_amount,
    format_pct_half_up,
    linear_percentile,
)
from scout.analysis.skills import verify_skill_spans
from scout.contracts.brief import (
    CompensationRecommendation,
    CompensationStats,
    ConfidenceLevel,
    ConfidenceRecord,
    DemandStats,
    EmployerSummary,
    EvidenceFact,
    EvidencePosting,
    EvidenceStore,
    HiringOutlook,
    HiringOutlookLabel,
    InsightItem,
    Recommendations,
    RunNotes,
    SkillRecommendation,
    SkillsStats,
    SkillSummaryRow,
)
from scout.contracts.graph_io import ExtractionRow, SearchPlan
from scout.contracts.provider import NormalizedPosting
from scout.providers.markets import get_market_profile


@dataclass
class ComputedMarketAnalysis:
    """All deterministic statistics, facts, insights, recommendations and outlook."""

    status: str  # completed | partial | insufficient_evidence
    demand: DemandStats
    compensation: CompensationStats
    skills: SkillsStats
    recommendations: Recommendations
    hiring_outlook: HiringOutlook
    insights: list[InsightItem]
    run_notes: RunNotes
    evidence: EvidenceStore


def _compute_confidence(
    support_count: int,
    eligible_denominator: int,
    coverage_ratio: float,
    *,
    is_snippet_derived: bool = False,
    partial_search: bool = False,
    has_unprocessed: bool = False,
    unstable: bool = False,
    severe_quality_issue: bool = False,
    instability_detail: str | None = None,
) -> ConfidenceRecord:
    """Apply Section 5 per-insight confidence rules with explicit caps & downgrades."""
    if severe_quality_issue:
        return ConfidenceRecord(
            level="Low",
            support_count=support_count,
            eligible_denominator=eligible_denominator,
            coverage_ratio=round(coverage_ratio, 4),
            reason=(
                f"{support_count} supporting postings ({coverage_ratio:.0%} coverage); "
                "downgraded due to severe data quality or fetch issue."
            ),
            capped_or_downgraded_reason="Severe quality or fetch completeness issue",
        )

    level: ConfidenceLevel
    if support_count >= 30 and coverage_ratio >= 0.70:
        level = "High"
        base_reason = (
            f"{support_count} supporting postings with {coverage_ratio:.0%} usable field coverage."
        )
    elif support_count >= 10 and coverage_ratio >= 0.40:
        level = "Medium"
        base_reason = (
            f"{support_count} supporting postings with {coverage_ratio:.0%} usable field coverage."
        )
    else:
        level = "Low"
        base_reason = (
            f"Thin evidence: {support_count} supporting postings "
            f"({coverage_ratio:.0%} usable field coverage)."
        )

    cap_reasons: list[str] = []
    if is_snippet_derived and level == "High":
        level = "Medium"
        cap_reasons.append("Capped at Medium because skills come from ad snippets (lower bound).")
    if (partial_search or has_unprocessed) and level == "High":
        level = "Medium"
        if partial_search and has_unprocessed:
            cap_reasons.append(
                "Capped at Medium because one or more search pages failed and some postings remained unprocessed."
            )
        elif partial_search:
            cap_reasons.append("Capped at Medium because one or more search pages failed.")
        else:
            cap_reasons.append(
                "Capped at Medium because one or more postings remained unprocessed."
            )
    if unstable:
        level = "Low"
        cap_reasons.append(
            instability_detail
            or "Downgraded to Low due to material divergence across query variants."
        )

    return ConfidenceRecord(
        level=level,
        support_count=support_count,
        eligible_denominator=eligible_denominator,
        coverage_ratio=round(coverage_ratio, 4),
        reason=base_reason + (f" {' '.join(cap_reasons)}" if cap_reasons else ""),
        capped_or_downgraded_reason=" ".join(cap_reasons) if cap_reasons else None,
    )


# ---------------------------------------------------------------------------
# Deterministic Hiring Outlook Band Engine (strictly trailing 30 days)
# ---------------------------------------------------------------------------
# Why a composite Demand Pressure Score (0–100) rather than a 7-day cliff:
#   Previously, Hard to fill required `n_7d >= 15` as a hard boolean gate. Because
#   short-term 7-day counts fluctuate by +/-2–4 postings within a single week of live
#   indexing, the exact same role on the same source could flip between Competitive
#   (41 ads / 37 employers / 14 in 7d) and Hard to fill (43 / 37 / 17).
#
# Score definition (deterministic pure function of trailing-30d evidence):
#   pressure_score = round(
#       40.0 * min(n_30d / 50.0, 1.0)            # Monthly hiring volume (40 pts max)
#       + 40.0 * min(emp_30d_count / 25.0, 1.0)  # Active employer breadth (40 pts max)
#       + 20.0 * min(n_7d / 20.0, 1.0),          # 7-day freshness velocity (20 pts max)
#       1,
#   )
#   Bounding 7-day velocity to 20 points means +/-3 postings of weekly crawl jitter
#   shifts the score by at most +/-3.0 points, keeping established markets stable.
#
# Band thresholds (after baseline coverage & completeness guardrails pass):
#   - Hard to fill: pressure_score >= 75.0 AND n_30d >= 25 AND emp_30d_count >= 10.
#     Requires sustained monthly volume plus broad multi-employer competition (the
#     employer floor prevents one staffing agency posting 50 ads from triggering it).
#   - Favourable:   pressure_score <= 35.0 AND n_30d >= 10 AND not truncated_retrieval.
#     Captures low-volume, few-employer markets without truncated retrieval.
#   - Competitive:  middle band (35.0 < pressure_score < 75.0) or high-volume markets
#     concentrated in fewer than 10 employers.
#
# Guardrails & partial-evidence cap:
#   - Zero relevant ads -> Low-confidence Competitive planning default (suppressed in
#     client handoff).
#   - Thin/incomplete baseline (n_30d < 10, employer_coverage < 70%, date_coverage < 70%,
#     or failed_pages > 0) -> Low-confidence Competitive planning default.
#   - Partial data (failed_pages > 0 or unprocessed_count > 0) -> High confidence is
#     capped at Medium.

OUTLOOK_HARD_TO_FILL_SCORE = 75.0
OUTLOOK_FAVOURABLE_SCORE = 35.0
OUTLOOK_HARD_TO_FILL_MIN_ADS_30D = 25
OUTLOOK_HARD_TO_FILL_MIN_EMPLOYERS_30D = 10


def compute_demand_pressure_score(n_30d: int, emp_30d_count: int, n_7d: int) -> float:
    """Compute the deterministic 0–100 trailing-30d Demand Pressure Score."""
    vol_pts = 40.0 * min(max(n_30d, 0) / 50.0, 1.0)
    breadth_pts = 40.0 * min(max(emp_30d_count, 0) / 25.0, 1.0)
    velocity_pts = 20.0 * min(max(n_7d, 0) / 20.0, 1.0)
    return round(vol_pts + breadth_pts + velocity_pts, 1)


def classify_hiring_outlook(
    *,
    n_rel: int,
    n_30d: int,
    n_7d: int,
    emp_30d_count: int,
    employer_coverage: float,
    date_coverage: float,
    demand_coverage: float,
    failed_pages: int,
    unprocessed_count: int,
    truncated_retrieval: bool,
) -> tuple[HiringOutlookLabel, ConfidenceLevel, str, bool, bool, float]:
    """Deterministically classify hiring outlook from trailing-30d evidence."""
    partial_search = failed_pages > 0
    partial_evidence = partial_search or unprocessed_count > 0
    pressure_score = compute_demand_pressure_score(n_30d, emp_30d_count, n_7d)

    outlook_label: HiringOutlookLabel
    outlook_conf: ConfidenceLevel
    outlook_reason: str
    is_planning_default = False
    suppressed_in_client_view = False

    if n_rel == 0:
        outlook_label = "Competitive"
        outlook_conf = "Low"
        is_planning_default = True
        suppressed_in_client_view = True
        outlook_reason = (
            "Planning default only (insufficient evidence): zero relevant postings were observed "
            "after bounded search expansion."
        )
    elif n_30d < 10 or employer_coverage < 0.70 or date_coverage < 0.70 or partial_search:
        outlook_label = "Competitive"
        outlook_conf = "Low"
        is_planning_default = True
        missing_parts: list[str] = []
        if n_30d < 10:
            missing_parts.append(f"only {n_30d} trailing-30d ads (<10 threshold)")
        if employer_coverage < 0.70:
            missing_parts.append(f"employer coverage {employer_coverage:.0%} (<70%)")
        if date_coverage < 0.70:
            missing_parts.append(f"date coverage {date_coverage:.0%} (<70%)")
        if partial_search:
            missing_parts.append(f"{failed_pages} search page(s) failed")
        outlook_reason = (
            "Low-confidence planning assumption: observed evidence cannot distinguish market "
            f"extremes ({'; '.join(missing_parts)})."
        )
    elif (
        pressure_score >= OUTLOOK_HARD_TO_FILL_SCORE
        and n_30d >= OUTLOOK_HARD_TO_FILL_MIN_ADS_30D
        and emp_30d_count >= OUTLOOK_HARD_TO_FILL_MIN_EMPLOYERS_30D
    ):
        outlook_label = "Hard to fill"
        outlook_conf = (
            "High"
            if (n_30d >= 30 and not truncated_retrieval and not partial_evidence)
            else "Medium"
        )
        outlook_reason = (
            f"Sustained high hiring demand (pressure score {pressure_score:.0f}/100): "
            f"{n_30d} relevant ads in the last 30 days across {emp_30d_count} actively hiring "
            f"employers ({n_7d} posted in the past 7 days), signaling tight recruiting velocity."
        )
    elif pressure_score <= OUTLOOK_FAVOURABLE_SCORE and not truncated_retrieval:
        outlook_label = "Favourable"
        outlook_conf = "Medium"
        outlook_reason = (
            f"Limited observed hiring demand (pressure score {pressure_score:.0f}/100): "
            f"{n_30d} recent ads across {emp_30d_count} known employers ({n_7d} in the past 7 days), "
            "though ad volume alone cannot measure candidate supply."
        )
    else:
        outlook_label = "Competitive"
        outlook_conf = (
            "High"
            if (n_30d >= 30 and demand_coverage >= 0.70 and not partial_evidence)
            else "Medium"
        )
        outlook_reason = (
            f"Active employer competition (pressure score {pressure_score:.0f}/100) with "
            f"{n_30d} trailing-30d ads across {emp_30d_count} known employers "
            f"({n_7d} in the past 7 days); clear pay and sharp job copy matter."
        )

    return (
        outlook_label,
        outlook_conf,
        outlook_reason,
        is_planning_default,
        suppressed_in_client_view,
        pressure_score,
    )


def _check_pay_instability(
    comparable_by_variant: dict[str, list[float]],
    pooled_median: float | None,
) -> tuple[bool, str | None]:
    """Flag instability if two disjoint query variants (>=10 obs each) differ >25% vs pooled median."""
    if pooled_median is None or pooled_median <= 0:
        return False, None
    eligible_groups = {k: sorted(v) for k, v in comparable_by_variant.items() if len(v) >= 10}
    if len(eligible_groups) < 2:
        return False, None
    names = sorted(eligible_groups.keys())
    for idx_a in range(len(names)):
        for idx_b in range(idx_a + 1, len(names)):
            med_a = linear_percentile(eligible_groups[names[idx_a]], 0.50)
            med_b = linear_percentile(eligible_groups[names[idx_b]], 0.50)
            rel_diff = abs(med_a - med_b) / pooled_median
            if rel_diff > 0.25:
                return (
                    True,
                    f"Pay median diverged by {rel_diff:.0%} between '{names[idx_a]}' and "
                    f"'{names[idx_b]}' (>25% threshold).",
                )
    return False, None


def _check_skill_instability(
    variant_totals: dict[str, int],
    skill_variant_counts: dict[str, int],
    skill_name: str,
) -> tuple[bool, str | None]:
    """Flag instability if two disjoint query variants (>=10 analyzed ads) differ >20pp in share."""
    eligible = [k for k, cnt in variant_totals.items() if cnt >= 10]
    if len(eligible) < 2:
        return False, None
    eligible.sort()
    for idx_a in range(len(eligible)):
        for idx_b in range(idx_a + 1, len(eligible)):
            ga, gb = eligible[idx_a], eligible[idx_b]
            share_a = skill_variant_counts.get(ga, 0) / variant_totals[ga]
            share_b = skill_variant_counts.get(gb, 0) / variant_totals[gb]
            if abs(share_a - share_b) > 0.20:
                return (
                    True,
                    f"Skill '{skill_name}' share shifted by {abs(share_a - share_b):.0%} "
                    f"between '{ga}' and '{gb}' (>20pp threshold).",
                )
    return False, None


def compute_market_analysis(
    *,
    postings: dict[str, NormalizedPosting],
    duplicate_records: list[NormalizedPosting],
    extractions: dict[str, ExtractionRow],
    plan: SearchPlan,
    as_of: datetime,
    raw_rows_fetched: int,
    invalid_rows_dropped: int,
    duplicate_rows_collapsed: int,
    qa_history: list[dict[str, object]],
    expansions_performed: list[str],
    pages_fetched: int,
    failed_pages: int,
    truncated_retrieval: bool,
    assumptions: list[str],
    warnings: list[str],
    method_version: str,
    analyst_overrides: dict[str, dict[str, object]] | None = None,
    analyst_notes: list[str] | None = None,
    execution_trace: list[str] | None = None,
    search_attempts: list[dict[str, object]] | None = None,
) -> ComputedMarketAnalysis:
    """Compute every statistic, evidence fact, confidence tag and hiring outlook in pure Python."""
    market = get_market_profile(plan.country_code)
    target_currency = plan.currency
    overrides = analyst_overrides or {}

    relevant_ids: list[str] = []
    excluded_ids: list[str] = []
    uncertain_ids: list[str] = []
    unprocessed_ids: list[str] = []
    exclusion_breakdown: Counter[str] = Counter()

    # Evidence postings map & per-posting metadata
    evidence_postings: dict[str, EvidencePosting] = {}
    pay_evals: dict[str, PayEvaluation] = {}
    posting_skills: dict[str, list[str]] = {}
    posting_fact_links: dict[str, set[str]] = defaultdict(set)

    sorted_posting_ids = sorted(postings.keys())
    ref_counter = 1

    # Partition every unique candidate deterministically
    for pid in sorted_posting_ids:
        post = postings[pid]
        ext = extractions.get(pid)
        ov = overrides.get(pid)
        ref_code = f"P{ref_counter:03d}"
        ref_counter += 1

        # Determine inclusion status (human override > hard filter > LLM extraction > unprocessed)
        inclusion_status: str
        inclusion_reason: str
        ext_status = ext.extraction_status if ext else "unprocessed"

        if ov and ov.get("override_inclusion"):
            inclusion_status = str(ov["override_inclusion"])
            inclusion_reason = f"Analyst correction: {ov.get('reason', 'Manual review override')}"
        elif post.hard_filter_status == "excluded":
            inclusion_status = "excluded"
            raw_reason = post.hard_filter_reason or "hard_filter"
            if raw_reason.startswith("excluded_keyword:"):
                matched_kw = raw_reason.split(":", 1)[1]
                cat = "excluded_keyword"
                inclusion_reason = (
                    f"Excluded by local keyword filter: matched excluded term '{matched_kw}'."
                )
            elif raw_reason == "missing_include_keyword":
                cat = "missing_include_keyword"
                req_kws = ", ".join(plan.include_keywords)
                inclusion_reason = (
                    f"Excluded by local keyword filter: none of the required terms ({req_kws}) "
                    "appeared in title or snippet."
                )
            else:
                cat = raw_reason
                inclusion_reason = f"Excluded by deterministic local filter ({cat})."
            exclusion_breakdown[cat] += 1
        elif ext is None or ext.extraction_status == "unprocessed":
            inclusion_status = "unprocessed"
            inclusion_reason = "Posting was not processed due to extraction error or budget stop."
            exclusion_breakdown["unprocessed"] += 1
        elif ext.relevance == "relevant":
            inclusion_status = "included"
            inclusion_reason = ext.relevance_reason
        elif ext.relevance == "uncertain":
            inclusion_status = "uncertain"
            inclusion_reason = ext.relevance_reason
        else:
            inclusion_status = "excluded"
            inclusion_reason = ext.relevance_reason
            cat = (
                ext.exclusion_category
                if ext.exclusion_category and ext.exclusion_category != "none"
                else "wrong_role"
            )
            exclusion_breakdown[cat] += 1

        if inclusion_status == "included":
            relevant_ids.append(pid)
        elif inclusion_status == "excluded":
            excluded_ids.append(pid)
        elif inclusion_status == "uncertain":
            uncertain_ids.append(pid)
        else:
            unprocessed_ids.append(pid)

        # Verify skill spans against supplied title/snippet + apply analyst skill overrides
        verified_spans = (
            verify_skill_spans(ext.skills, post.title_raw, post.snippet_sanitized) if ext else []
        )
        skill_set = {s.canonical_skill for s in verified_spans if s.canonical_skill}
        if ov:
            adds = ov.get("override_skills_add")
            if isinstance(adds, list):
                for add_s in adds:
                    skill_set.add(str(add_s))
            rems = ov.get("override_skills_remove")
            if isinstance(rems, list):
                for rem_s in rems:
                    skill_set.discard(str(rem_s))
        posting_skills[pid] = sorted(skill_set)

        # Evaluate pay (analyst override takes precedence when supplied)
        if ov and ov.get("override_pay_exclude_reason"):
            pay_eval = PayEvaluation(
                disclosed=False,
                comparable=False,
                predicted_excluded=False,
                status="excluded",
                annual_amount=None,
                currency=target_currency,
                original_display=str(ov.get("source_reference", "Analyst override")),
                normalization_method="Analyst exclusion",
                exclusion_reason=str(ov["override_pay_exclude_reason"]),
            )
        elif ov and ov.get("override_annual_pay") is not None:
            ov_curr = str(ov.get("override_pay_currency") or target_currency)
            ov_amt = float(ov["override_annual_pay"])  # type: ignore[arg-type]
            pay_eval = PayEvaluation(
                disclosed=True,
                comparable=(ov_curr == target_currency),
                predicted_excluded=False,
                status="comparable" if ov_curr == target_currency else "disclosed_non_comparable",
                annual_amount=ov_amt if ov_curr == target_currency else None,
                currency=ov_curr,
                original_display=f"{format_currency_amount(ov_amt, ov_curr)} (analyst verified)",
                normalization_method=f"Analyst verified ({ov.get('source_reference', 'manual')})",
                exclusion_reason=(
                    None
                    if ov_curr == target_currency
                    else f"Override currency {ov_curr} != {target_currency}"
                ),
            )
        elif inclusion_status == "unprocessed":
            # Do not attach a misleading "No salary disclosed" exclusion reason to postings
            # that were never processed; keep one unambiguous unprocessed state on the card.
            pay_eval = PayEvaluation(
                disclosed=False,
                comparable=False,
                predicted_excluded=False,
                status="missing",
                annual_amount=None,
                currency=None,
                original_display=None,
                normalization_method=None,
                exclusion_reason=None,
            )
        else:
            pay_eval = evaluate_posting_pay(
                posting=post,
                target_currency=target_currency,
                extracted_mention=ext.pay_mention if ext else None,
                structured_annual_verified=market.structured_salary_is_annual_verified,
            )
        pay_evals[pid] = pay_eval

        evidence_postings[pid] = EvidencePosting(
            posting_id=pid,
            ref_code=ref_code,
            provider=post.provider,
            title=post.title_raw,
            employer=post.employer_raw,
            location=post.location_raw,
            created_at_utc=post.created_at_utc,
            first_seen_at_utc=post.first_seen_at_utc,
            updated_at_utc=post.updated_at_utc,
            redirect_url=post.redirect_url,
            source_vendor=post.source_vendor,
            source_posting_id=post.source_posting_id,
            source_attribution_text=post.source_attribution_text,
            source_attribution_url=post.source_attribution_url,
            inclusion_status=inclusion_status,  # type: ignore[arg-type]
            inclusion_reason=inclusion_reason,
            query_variant=post.query_variant,
            query_round=post.query_round,
            original_pay_display=pay_eval.original_display,
            normalized_annual_pay=pay_eval.annual_amount,
            pay_currency=pay_eval.currency,
            pay_normalization_method=pay_eval.normalization_method,
            pay_status=pay_eval.status,
            pay_exclusion_reason=pay_eval.exclusion_reason,
            extracted_skills=posting_skills[pid],
            extraction_status=ext_status,
            snippet_excerpt=post.snippet_sanitized[:320] if post.snippet_sanitized else None,
            analyst_overridden=ov is not None,
            analyst_override_note=(
                f"{ov.get('reason')} (ref: {ov.get('source_reference')})" if ov else None
            ),
        )

    # Also store duplicate records in evidence_postings so reviewers can filter "duplicate" rows
    for idx, dup in enumerate(duplicate_records, start=1):
        dup_id = f"dup:{idx}:{dup.provider_id}"
        evidence_postings[dup_id] = EvidencePosting(
            posting_id=dup_id,
            ref_code=f"D{idx:03d}",
            provider=dup.provider,
            title=dup.title_raw,
            employer=dup.employer_raw,
            location=dup.location_raw,
            created_at_utc=dup.created_at_utc,
            first_seen_at_utc=dup.first_seen_at_utc,
            updated_at_utc=dup.updated_at_utc,
            redirect_url=dup.redirect_url,
            source_vendor=dup.source_vendor,
            source_posting_id=dup.source_posting_id,
            source_attribution_text=dup.source_attribution_text,
            source_attribution_url=dup.source_attribution_url,
            inclusion_status="duplicate",
            inclusion_reason=f"Collapsed as duplicate of {dup.duplicate_of}.",
            query_variant=dup.query_variant,
            query_round=dup.query_round,
            snippet_excerpt=dup.snippet_sanitized[:200] if dup.snippet_sanitized else None,
        )

    n_rel = len(relevant_ids)
    partial_search = failed_pages > 0
    has_unprocessed = len(unprocessed_ids) > 0
    facts: dict[str, EvidenceFact] = {}

    def register_fact(fact: EvidenceFact) -> None:
        facts[fact.fact_id] = fact
        for spid in fact.supporting_posting_ids:
            posting_fact_links[spid].add(fact.fact_id)

    # ------------------------------------------------------------------
    # 1. DEMAND METRICS
    # ------------------------------------------------------------------
    cutoff_7d = as_of - timedelta(days=7)
    cutoff_30d = as_of - timedelta(days=30)

    valid_date_ids: list[str] = []
    recent_7d_ids: list[str] = []
    recent_30d_ids: list[str] = []
    employer_posts: dict[str, list[str]] = defaultdict(list)
    employer_30d_names: set[str] = set()
    missing_employer_ids: list[str] = []
    original_scope_ids: list[str] = []
    expanded_scope_ids: list[str] = []
    title_counts: Counter[str] = Counter()
    title_post_ids: dict[str, list[str]] = defaultdict(list)

    for pid in relevant_ids:
        post = postings[pid]
        if post.query_round == 0:
            original_scope_ids.append(pid)
        else:
            expanded_scope_ids.append(pid)

        if post.created_at_utc is not None:
            valid_date_ids.append(pid)
            if post.created_at_utc >= cutoff_30d:
                recent_30d_ids.append(pid)
                if post.employer_raw:
                    employer_30d_names.add(post.employer_raw)
            if post.created_at_utc >= cutoff_7d:
                recent_7d_ids.append(pid)

        if post.employer_raw:
            employer_posts[post.employer_raw].append(pid)
        else:
            missing_employer_ids.append(pid)

        clean_title = post.title_raw.strip()
        title_counts[clean_title] += 1
        title_post_ids[clean_title].append(pid)

    # Top 5 employers: count desc, tie-break alphabetically
    sorted_employers = sorted(employer_posts.items(), key=lambda kv: (-len(kv[1]), kv[0].lower()))[
        :5
    ]

    top_employers: list[EmployerSummary] = []
    for idx, (emp_name, emp_pids) in enumerate(sorted_employers, start=1):
        emp_fact_id = f"demand.employer.{idx}"
        register_fact(
            EvidenceFact(
                fact_id=emp_fact_id,
                label=f"Employer postings: {emp_name}",
                dimension="demand",
                formula="Count of unique relevant postings attributed to this employer",
                value_display=f"{emp_name} ({len(emp_pids)} of {n_rel} relevant ads)",
                numeric_value=len(emp_pids),
                unit="postings",
                supporting_posting_ids=emp_pids,
                eligible_posting_ids=relevant_ids,
            )
        )
        top_employers.append(
            EmployerSummary(
                employer_name=emp_name,
                posting_count=len(emp_pids),
                share_of_relevant=round(len(emp_pids) / n_rel, 6) if n_rel else 0.0,
                evidence_key=emp_fact_id,
            )
        )

    demand_stats = DemandStats(
        relevant_count=n_rel,
        posted_last_7_days=len(recent_7d_ids),
        posted_last_30_days=len(recent_30d_ids),
        valid_date_denominator=len(valid_date_ids),
        distinct_known_employers=len(employer_posts),
        missing_employer_count=len(missing_employer_ids),
        top_employers=top_employers,
        original_scope_relevant_count=len(original_scope_ids),
        expanded_scope_relevant_count=len(expanded_scope_ids),
    )

    date_coverage = (len(valid_date_ids) / n_rel) if n_rel else 0.0
    employer_coverage = ((n_rel - len(missing_employer_ids)) / n_rel) if n_rel else 0.0
    demand_coverage = min(date_coverage, employer_coverage) if n_rel else 0.0

    register_fact(
        EvidenceFact(
            fact_id="demand.relevant_volume",
            label="Unique relevant postings",
            dimension="demand",
            formula="Count of deduplicated postings confirmed relevant to the hiring request",
            value_display=f"{n_rel} unique relevant ads ({len(recent_7d_ids)} in last 7d, "
            f"{len(recent_30d_ids)} in last 30d)",
            numeric_value=n_rel,
            unit="postings",
            supporting_posting_ids=relevant_ids,
            eligible_posting_ids=sorted_posting_ids,
            excluded_explanations={
                pid: evidence_postings[pid].inclusion_reason
                for pid in excluded_ids + uncertain_ids + unprocessed_ids
            },
        )
    )
    register_fact(
        EvidenceFact(
            fact_id="demand.recency_30d",
            label="Postings in trailing 30 days",
            dimension="demand",
            formula="Count of relevant postings with created_at_utc within 30 days of analysis date",
            value_display=f"{len(recent_30d_ids)} of {len(valid_date_ids)} dated ads",
            numeric_value=len(recent_30d_ids),
            unit="postings",
            supporting_posting_ids=recent_30d_ids,
            eligible_posting_ids=valid_date_ids,
            excluded_explanations={
                pid: "Missing creation timestamp"
                for pid in relevant_ids
                if pid not in valid_date_ids
            },
        )
    )

    # Check employer concentration warning
    computed_warnings = list(warnings)
    if n_rel >= 10 and top_employers and top_employers[0].share_of_relevant >= 0.40:
        computed_warnings.append(
            f"Employer concentration: {top_employers[0].employer_name} accounts for "
            f"{top_employers[0].posting_count}/{n_rel} ({top_employers[0].share_of_relevant:.0%}) "
            "of observed postings."
        )
    if expanded_scope_ids and original_scope_ids:
        computed_warnings.append(
            f"Scope expansion sensitivity: {len(original_scope_ids)} relevant ads came from the "
            f"initial scope and {len(expanded_scope_ids)} from broadened searches."
        )

    # ------------------------------------------------------------------
    # 2. COMPENSATION METRICS
    # ------------------------------------------------------------------
    disclosed_ids: list[str] = []
    comparable_ids: list[str] = []
    comparable_values: list[float] = []
    comparable_by_variant: dict[str, list[float]] = defaultdict(list)
    predicted_excluded_ids: list[str] = []
    other_excluded_pay_ids: list[str] = []
    pay_exclusion_explanations: dict[str, str] = {}
    annualization_notes: set[str] = set()

    for pid in relevant_ids:
        ev = pay_evals[pid]
        if ev.disclosed:
            disclosed_ids.append(pid)
        if ev.comparable and ev.annual_amount is not None:
            comparable_ids.append(pid)
            comparable_values.append(ev.annual_amount)
            variant_key = postings[pid].query_variant or "primary"
            comparable_by_variant[variant_key].append(ev.annual_amount)
            if ev.annualization_assumption:
                annualization_notes.add(ev.annualization_assumption)
        else:
            if ev.predicted_excluded:
                predicted_excluded_ids.append(pid)
            else:
                other_excluded_pay_ids.append(pid)
            pay_exclusion_explanations[pid] = ev.exclusion_reason or "No comparable pay disclosed."

    n_disc = len(disclosed_ids)
    n_comp = len(comparable_ids)
    disclosure_rate = (n_disc / n_rel) if n_rel else 0.0
    comparable_coverage = (n_comp / n_rel) if n_rel else 0.0

    sorted_vals = sorted(comparable_values)
    min_val = sorted_vals[0] if n_comp > 0 else None
    p25_val = linear_percentile(sorted_vals, 0.25) if n_comp > 0 else None
    med_val = linear_percentile(sorted_vals, 0.50) if n_comp > 0 else None
    p75_val = linear_percentile(sorted_vals, 0.75) if n_comp > 0 else None
    max_val = sorted_vals[-1] if n_comp > 0 else None
    descriptive_only = 1 <= n_comp <= 4
    unavailable_reason = (
        "No comparable pay disclosed across observed relevant postings." if n_comp == 0 else None
    )

    comp_stats = CompensationStats(
        currency=target_currency,
        period="annual",
        relevant_count=n_rel,
        disclosed_count=n_disc,
        disclosure_rate=round(disclosure_rate, 6),
        comparable_count=n_comp,
        comparable_coverage=round(comparable_coverage, 6),
        predicted_excluded_count=len(predicted_excluded_ids),
        other_excluded_count=len(other_excluded_pay_ids),
        min_value=min_val,
        p25=p25_val,
        median=med_val,
        p75=p75_val,
        max_value=max_val,
        descriptive_only=descriptive_only,
        unavailable_reason=unavailable_reason,
        annualization_notes=sorted(annualization_notes),
    )

    pay_unstable, pay_instability_reason = _check_pay_instability(comparable_by_variant, med_val)

    register_fact(
        EvidenceFact(
            fact_id="compensation.disclosure_rate",
            label="Pay disclosure rate",
            dimension="compensation",
            formula="D / N where D = relevant ads with explicit employer-disclosed pay (excluding provider-predicted pay)",
            value_display=(
                f"{n_disc}/{n_rel} ({format_pct_half_up(disclosure_rate)})"
                if n_rel
                else "0/0 (unavailable)"
            ),
            numeric_value=round(disclosure_rate, 4),
            unit="ratio",
            supporting_posting_ids=disclosed_ids,
            eligible_posting_ids=relevant_ids,
            excluded_explanations={
                pid: pay_exclusion_explanations[pid]
                for pid in relevant_ids
                if pid not in disclosed_ids
            },
        )
    )
    register_fact(
        EvidenceFact(
            fact_id="compensation.median_and_band",
            label="Comparable annual pay median and middle 50%",
            dimension="compensation",
            formula="Linear interpolation at rank (P - 1) * q for q in {0.25, 0.50, 0.75} over P annual comparable values",
            value_display=(
                f"Median {format_currency_amount(med_val, target_currency)} "
                f"(P25–P75: {format_currency_amount(p25_val, target_currency)} – "
                f"{format_currency_amount(p75_val, target_currency)})"
                if n_comp > 0
                else "No comparable pay disclosed"
            ),
            numeric_value=round(med_val, 2) if med_val is not None else None,
            unit=f"{target_currency}/year",
            supporting_posting_ids=comparable_ids,
            eligible_posting_ids=relevant_ids,
            excluded_explanations=pay_exclusion_explanations,
            normalization_notes=sorted(annualization_notes),
        )
    )

    # ------------------------------------------------------------------
    # 3. SKILLS METRICS
    # ------------------------------------------------------------------
    analyzed_with_text_ids = [
        pid
        for pid in relevant_ids
        if (postings[pid].title_raw.strip() or postings[pid].snippet_sanitized.strip())
        and (
            extractions.get(pid) is None
            or extractions[pid].extraction_status in {"ok", "repaired"}
            or pid in overrides
        )
    ]
    n_text = len(analyzed_with_text_ids)
    text_coverage = (n_text / n_rel) if n_rel else 0.0

    skill_post_ids: dict[str, list[str]] = defaultdict(list)
    variant_text_totals: Counter[str] = Counter()
    skill_variant_counts: dict[str, Counter[str]] = defaultdict(Counter)

    for pid in analyzed_with_text_ids:
        vkey = postings[pid].query_variant or "primary"
        variant_text_totals[vkey] += 1
        for canonical_skill in set(posting_skills.get(pid, [])):
            skill_post_ids[canonical_skill].append(pid)
            skill_variant_counts[canonical_skill][vkey] += 1

    sorted_skills = sorted(skill_post_ids.items(), key=lambda kv: (-len(kv[1]), kv[0].lower()))

    ranked_skills: list[SkillSummaryRow] = []
    for idx, (skill_name, spids) in enumerate(sorted_skills[:12], start=1):
        share = len(spids) / n_text if n_text else 0.0
        s_unstable, s_instab_reason = _check_skill_instability(
            dict(variant_text_totals), dict(skill_variant_counts[skill_name]), skill_name
        )
        s_conf = _compute_confidence(
            support_count=len(spids),
            eligible_denominator=n_text,
            coverage_ratio=text_coverage,
            is_snippet_derived=True,
            partial_search=partial_search,
            has_unprocessed=has_unprocessed,
            unstable=s_unstable,
            instability_detail=s_instab_reason,
        )
        sfid = f"skills.rank.{idx}"
        register_fact(
            EvidenceFact(
                fact_id=sfid,
                label=f"Skill mention: {skill_name}",
                dimension="skills",
                formula="Unique relevant postings with a source-verified span matching canonical skill / analyzed postings with text",
                value_display=f"{len(spids)}/{n_text} ({share:.0%})",
                numeric_value=len(spids),
                unit="postings",
                supporting_posting_ids=spids,
                eligible_posting_ids=analyzed_with_text_ids,
                normalization_notes=[
                    "Canonicalized via versioned skill taxonomy; snippet-derived lower bound."
                ],
            )
        )
        ranked_skills.append(
            SkillSummaryRow(
                canonical_skill=skill_name,
                posting_count=len(spids),
                eligible_denominator=n_text,
                share=round(share, 6),
                confidence=s_conf.level,
                evidence_key=sfid,
            )
        )

    top_skill_ids = ranked_skills[0].evidence_key if ranked_skills else "skills.overview"
    register_fact(
        EvidenceFact(
            fact_id="skills.overview",
            label="Top evidenced skills coverage",
            dimension="skills",
            formula="Canonical skills verified against title/snippet spans across analyzed relevant postings",
            value_display=(
                ", ".join(
                    f"{r.canonical_skill} ({r.posting_count}/{r.eligible_denominator})"
                    for r in ranked_skills[:5]
                )
                if ranked_skills
                else "No verified skills extracted"
            ),
            numeric_value=len(ranked_skills),
            unit="skills",
            supporting_posting_ids=analyzed_with_text_ids,
            eligible_posting_ids=relevant_ids,
        )
    )

    skills_stats = SkillsStats(
        relevant_count=n_rel,
        analyzed_with_text_count=n_text,
        text_coverage=round(text_coverage, 6),
        snippet_lower_bound_note=(
            "Skill counts are extracted from job titles and search snippets only, so they "
            "represent a conservative lower bound on full job description requirements."
        ),
        ranked_skills=ranked_skills,
    )

    # ------------------------------------------------------------------
    # 4. HIRING OUTLOOK (strictly trailing 30d window!)
    # ------------------------------------------------------------------
    n_30d = len(recent_30d_ids)
    n_7d = len(recent_7d_ids)
    emp_30d_count = len(employer_30d_names)
    (
        outlook_label,
        outlook_conf,
        outlook_reason,
        is_planning_default,
        suppressed_in_client_view,
        pressure_score,
    ) = classify_hiring_outlook(
        n_rel=n_rel,
        n_30d=n_30d,
        n_7d=n_7d,
        emp_30d_count=emp_30d_count,
        employer_coverage=employer_coverage,
        date_coverage=date_coverage,
        demand_coverage=demand_coverage,
        failed_pages=failed_pages,
        unprocessed_count=len(unprocessed_ids),
        truncated_retrieval=truncated_retrieval,
    )

    register_fact(
        EvidenceFact(
            fact_id="outlook.activity_basis",
            label="Trailing 30-day hiring demand & competition basis",
            dimension="outlook",
            formula=(
                "Composite Demand Pressure Score = 40*min(n_30d/50,1) + "
                "40*min(employers_30d/25,1) + 20*min(n_7d/20,1); "
                "<=35 Favourable, 35–75 Competitive, >=75 (n_30d>=25, employers>=10) Hard to fill"
            ),
            value_display=(
                f"{outlook_label} (score {pressure_score:.0f}/100 · {n_30d} ads in 30d, "
                f"{emp_30d_count} employers, {n_7d} in 7d)"
            ),
            numeric_value=n_30d,
            unit="postings_30d",
            supporting_posting_ids=recent_30d_ids,
            eligible_posting_ids=relevant_ids,
        )
    )

    hiring_outlook = HiringOutlook(
        label=outlook_label,
        reason=outlook_reason,
        confidence=outlook_conf,
        is_planning_default=is_planning_default,
        suppressed_in_client_view=suppressed_in_client_view,
        supporting_fact_ids=[
            "outlook.activity_basis",
            "demand.relevant_volume",
            "demand.recency_30d",
        ],
    )

    # ------------------------------------------------------------------
    # 5. INSIGHTS (Demand, Compensation Disclosure/Band, Skills)
    # ------------------------------------------------------------------
    demand_conf = _compute_confidence(
        support_count=n_rel,
        eligible_denominator=n_rel,
        coverage_ratio=demand_coverage,
        partial_search=partial_search,
        has_unprocessed=has_unprocessed,
    )
    comp_conf = _compute_confidence(
        support_count=n_comp,
        eligible_denominator=n_rel,
        coverage_ratio=comparable_coverage,
        partial_search=partial_search,
        has_unprocessed=has_unprocessed,
        unstable=pay_unstable,
        instability_detail=pay_instability_reason,
    )
    disc_conf = _compute_confidence(
        support_count=n_rel,
        eligible_denominator=n_rel,
        coverage_ratio=1.0 if n_rel > 0 else 0.0,
        partial_search=partial_search,
        has_unprocessed=has_unprocessed,
    )
    top_skill_support = ranked_skills[0].posting_count if ranked_skills else 0
    skills_conf = _compute_confidence(
        support_count=top_skill_support,
        eligible_denominator=n_text,
        coverage_ratio=text_coverage,
        is_snippet_derived=True,
        partial_search=partial_search,
        has_unprocessed=has_unprocessed,
    )

    top_emp_text = (
        ", ".join(f"{e.employer_name} ({e.posting_count})" for e in top_employers[:3])
        if top_employers
        else "no named employers"
    )
    demand_finding = (
        f"Observed {n_rel} unique relevant postings in {plan.location_display} "
        f"({len(recent_7d_ids)} in the last 7 days, {len(recent_30d_ids)} in the last 30 days "
        f"across {len(employer_posts)} known employers; top: {top_emp_text})."
        if n_rel > 0
        else f"Zero unique relevant postings were observed for {plan.primary_query} in {plan.location_display} after bounded search expansion."
    )

    if n_comp >= 5:
        pay_finding = (
            f"{n_comp} of {n_rel} relevant postings ({format_pct_half_up(comparable_coverage)}) reported comparable "
            f"annual {target_currency} pay. The median was {format_currency_amount(med_val, target_currency)}, "
            f"with the middle 50% spanning {format_currency_amount(p25_val, target_currency)}–"
            f"{format_currency_amount(p75_val, target_currency)} "
            f"({n_disc}/{n_rel} or {format_pct_half_up(disclosure_rate)} disclosed any explicit pay)."
        )
    elif n_comp >= 1:
        pay_finding = (
            f"Only {n_comp} of {n_rel} postings reported comparable annual {target_currency} pay "
            f"(descriptive median {format_currency_amount(med_val, target_currency)}; middle 50% "
            f"{format_currency_amount(p25_val, target_currency)}–{format_currency_amount(p75_val, target_currency)}). "
            "Sample is below the 5-posting threshold, so no salary recommendation is issued."
        )
    else:
        pay_finding = (
            f"No comparable annual {target_currency} pay was disclosed across {n_rel} observed "
            f"postings ({n_disc}/{n_rel} disclosed non-comparable pay; "
            f"{len(predicted_excluded_ids)} provider-predicted values were excluded)."
        )

    if ranked_skills:
        top_sk = ranked_skills[0]
        top5_text = ", ".join(
            f"{s.canonical_skill} ({s.posting_count}/{s.eligible_denominator}, {s.share:.0%})"
            for s in ranked_skills[:5]
        )
        skills_finding = (
            f"Top evidenced skill is {top_sk.canonical_skill} in "
            f"{top_sk.posting_count}/{top_sk.eligible_denominator} analyzed postings with usable text "
            f"({top_sk.share:.0%}; text coverage {n_text}/{n_rel}). "
            f"Top 5 in ad snippets: {top5_text}."
        )
        skills_support_label = f"top skill ({top_sk.canonical_skill}) postings"
    else:
        skills_finding = (
            f"No canonical skills were verified in titles or snippets across "
            f"{n_text}/{n_rel} analyzed relevant postings."
        )
        skills_support_label = "verified skill postings"

    insights = [
        InsightItem(
            insight_id="insight.demand",
            dimension="demand",
            title="Observed hiring volume & employer activity",
            finding=demand_finding,
            confidence=demand_conf.level,
            confidence_detail=demand_conf,
            support_count=n_rel,
            denominator=n_rel,
            support_label="relevant postings",
            evidence_key="demand.relevant_volume",
            caveat=(
                "Sample reflects observed job ads within the configured paging cap, not total market openings."
            ),
        ),
        InsightItem(
            insight_id="insight.compensation_band",
            dimension="compensation",
            title=f"Comparable annual compensation ({target_currency})",
            finding=pay_finding,
            confidence=comp_conf.level,
            confidence_detail=comp_conf,
            support_count=n_comp,
            denominator=n_rel,
            support_label="comparable pay postings",
            evidence_key="compensation.median_and_band",
            caveat=(
                f"{len(predicted_excluded_ids)} provider-predicted salaries excluded from both "
                "disclosure and comparable pay."
                if predicted_excluded_ids
                else (
                    "Low comparable coverage; validate against client budget."
                    if comparable_coverage < 0.40
                    else None
                )
            ),
        ),
        InsightItem(
            insight_id="insight.compensation_disclosure",
            dimension="compensation",
            title="Explicit pay transparency",
            finding=(
                f"{n_disc} of {n_rel} relevant postings ({format_pct_half_up(disclosure_rate)}) disclosed explicit pay "
                f"({n_comp} comparable annual, {n_disc - n_comp} non-comparable period/bounds)."
                if n_rel > 0
                else "Pay disclosure cannot be measured with zero relevant postings."
            ),
            confidence=disc_conf.level,
            confidence_detail=disc_conf,
            support_count=n_rel,
            denominator=n_rel,
            support_label="relevant postings inspected",
            evidence_key="compensation.disclosure_rate",
            caveat=(
                "Provider-predicted estimates are excluded so transparency reflects employer behavior."
            ),
        ),
        InsightItem(
            insight_id="insight.skills",
            dimension="skills",
            title="Most-requested canonical skills",
            finding=skills_finding,
            confidence=skills_conf.level,
            confidence_detail=skills_conf,
            support_count=top_skill_support,
            denominator=n_text,
            support_label=skills_support_label,
            top_skill_support_count=top_skill_support,
            analyzed_with_text_count=n_text,
            evidence_key=top_skill_ids if ranked_skills else "skills.overview",
            caveat=skills_stats.snippet_lower_bound_note,
        ),
    ]

    # ------------------------------------------------------------------
    # 6. RECOMMENDATIONS
    # ------------------------------------------------------------------
    recommended_title: str | None = None
    title_evidence_key: str | None = None
    title_rationale: str

    if title_counts:
        # Prefer most frequent in-scope normalized title preserving requested seniority
        candidates = sorted(title_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
        chosen_title = candidates[0][0]
        if plan.seniority != "any":
            for t_name, _cnt in candidates:
                if plan.seniority in t_name.lower():
                    chosen_title = t_name
                    break
        recommended_title = chosen_title
        title_evidence_key = "recommendation.title"
        register_fact(
            EvidenceFact(
                fact_id=title_evidence_key,
                label="Recommended job title frequency",
                dimension="recommendation",
                formula="Most frequent in-scope observed title preserving requested seniority",
                value_display=f"{chosen_title} ({title_counts[chosen_title]} of {n_rel} relevant ads)",
                numeric_value=title_counts[chosen_title],
                unit="postings",
                supporting_posting_ids=title_post_ids[chosen_title],
                eligible_posting_ids=relevant_ids,
            )
        )
        title_rationale = f"Most frequent in-scope title observed ({title_counts[chosen_title]} of {n_rel} relevant postings)."
    else:
        title_rationale = (
            "No title recommendation available because zero relevant postings were observed; "
            "verify role phrasing and widen geography with the client."
        )

    if n_comp >= 5 and p25_val is not None and med_val is not None and p75_val is not None:
        salary_rec = CompensationRecommendation(
            available=True,
            currency=target_currency,
            period="annual",
            p25=p25_val,
            median=med_val,
            p75=p75_val,
            comparable_count=n_comp,
            directional_only=(comp_conf.level == "Low"),
            evidence_key="compensation.median_and_band",
            explanation=(
                f"Observed middle 50% ({format_currency_amount(p25_val, target_currency)}–"
                f"{format_currency_amount(p75_val, target_currency)}, median "
                f"{format_currency_amount(med_val, target_currency)}) across {n_comp} comparable postings."
                + (
                    " Flagged directional due to Low confidence; validate against internal bands."
                    if comp_conf.level == "Low"
                    else ""
                )
            ),
        )
    else:
        salary_rec = CompensationRecommendation(
            available=False,
            currency=target_currency,
            period="annual",
            comparable_count=n_comp,
            directional_only=True,
            evidence_key="compensation.median_and_band",
            explanation=(
                f"Withheld recommended salary range because only {n_comp} comparable annual "
                f"{target_currency} postings were observed (minimum 5 required). "
                "Align directly with the client's approved budget or benchmark adjacent metros."
            ),
        )

    top_skill_recs = [
        SkillRecommendation(
            canonical_skill=row.canonical_skill,
            posting_count=row.posting_count,
            eligible_denominator=row.eligible_denominator,
            share=row.share,
            confidence=row.confidence,
            evidence_key=row.evidence_key,
        )
        for row in ranked_skills[:5]
    ]

    next_steps: list[str] = []
    if not salary_rec.available:
        next_steps.append(
            "Confirm the client's approved pay band before launch and include explicit pay on the ad to stand out."
        )
    elif comp_conf.level == "Low":
        next_steps.append(
            "Treat the observed pay range as a directional starting point and check it against client budget."
        )
    if disclosure_rate < 0.50 and n_rel > 0:
        next_steps.append(
            f"Only {disclosure_rate:.0%} of competing ads disclose pay; publishing a clear salary band can boost qualified apply rate."
        )
    if top_skill_recs:
        lead_names = ", ".join(s.canonical_skill for s in top_skill_recs[:3])
        next_steps.append(f"Lead the job summary and screening questions with {lead_names}.")
    if n_rel == 0:
        next_steps.append(
            "Broaden location to the state/metro or validate alternative job titles with the hiring manager."
        )

    recommendations = Recommendations(
        recommended_title=recommended_title,
        title_rationale=title_rationale,
        title_evidence_key=title_evidence_key,
        salary_band=salary_rec,
        top_skills=top_skill_recs,
        skills_gap_explanation=(
            None
            if top_skill_recs
            else "No verified skill spans were found; review full job descriptions with the client."
        ),
        next_steps=next_steps,
    )

    # Link supported_fact_ids onto every EvidencePosting
    for pid, fids in posting_fact_links.items():
        if pid in evidence_postings:
            evidence_postings[pid] = evidence_postings[pid].model_copy(
                update={"supported_fact_ids": sorted(fids)}
            )

    # Strict reconciliation ledger
    unique_candidates = len(sorted_posting_ids)
    # Ensure reconciliation identity even when direct synthetic calls pass raw_rows_fetched
    reconciled_raw = max(
        raw_rows_fetched, invalid_rows_dropped + duplicate_rows_collapsed + unique_candidates
    )
    effective_invalid = reconciled_raw - duplicate_rows_collapsed - unique_candidates

    # Capture the latest provider quota telemetry snapshot if reported by search attempts
    latest_quota: dict[str, object] | None = None
    for attempt in reversed(list(search_attempts or [])):
        qt = attempt.get("quota_telemetry")
        if isinstance(qt, dict) and qt:
            latest_quota = dict(qt)
            break

    run_notes = RunNotes(
        qa_history=list(qa_history),
        approved_plan_edits=list(plan.user_edits_applied),
        raw_rows_fetched=reconciled_raw,
        invalid_rows_dropped=effective_invalid,
        duplicate_rows_collapsed=duplicate_rows_collapsed,
        unique_candidates=unique_candidates,
        relevant_count=len(relevant_ids),
        excluded_count=len(excluded_ids),
        uncertain_count=len(uncertain_ids),
        unprocessed_count=len(unprocessed_ids),
        exclusion_breakdown=dict(sorted(exclusion_breakdown.items())),
        expansions_performed=list(expansions_performed),
        expansion_count=min(len(expansions_performed), 2),
        pages_fetched=pages_fetched,
        failed_pages=failed_pages,
        partial_search=partial_search,
        assumptions=list(assumptions),
        warnings=computed_warnings,
        method_version=method_version,
        analyst_notes=list(analyst_notes or []),
        execution_trace=list(execution_trace or []),
        search_attempts=list(search_attempts or []),
        provider_quota_telemetry=latest_quota,
    )

    brief_status: str
    if n_rel == 0:
        brief_status = "insufficient_evidence"
    elif partial_search or len(unprocessed_ids) > 0:
        brief_status = "partial"
    else:
        brief_status = "completed"

    return ComputedMarketAnalysis(
        status=brief_status,
        demand=demand_stats,
        compensation=comp_stats,
        skills=skills_stats,
        recommendations=recommendations,
        hiring_outlook=hiring_outlook,
        insights=insights,
        run_notes=run_notes,
        evidence=EvidenceStore(facts=facts, postings=evidence_postings),
    )
