"""Side-by-side comparison of two saved brief revisions with strict comparability guardrails."""

from __future__ import annotations

from scout.analysis.compensation import format_currency_amount
from scout.contracts.api import BriefComparisonResponse, CompareMetricDelta
from scout.contracts.brief import MarketBrief


def compare_brief_revisions(left: MarketBrief, right: MarketBrief) -> BriefComparisonResponse:
    """Compare two saved briefs across demand, disclosure, comparable pay and skills.

    Suppresses numeric deltas whenever method versions, currencies, lookback windows,
    execution modes, or minimum comparable sample sizes are incompatible.
    """
    warnings: list[str] = []
    same_method = left.metadata.method_version == right.metadata.method_version
    same_currency = left.compensation.currency == right.compensation.currency
    same_window = left.scope.lookback_days_effective == right.scope.lookback_days_effective
    same_mode = left.metadata.mode == right.metadata.mode
    same_source = left.scope.source_name == right.scope.source_name and (
        left.metadata.provider_id is None
        or right.metadata.provider_id is None
        or left.metadata.provider_id == right.metadata.provider_id
    )

    if not same_method:
        warnings.append(
            f"Incompatible method versions ({left.metadata.method_version} vs "
            f"{right.metadata.method_version}); all numeric deltas suppressed."
        )
    if not same_mode:
        warnings.append(
            f"Mixed execution modes ({left.metadata.mode} vs {right.metadata.mode}); "
            "fixture and live samples are not directly comparable."
        )
    if not same_source:
        warnings.append(
            f"Different job sources ({left.scope.source_name} vs {right.scope.source_name})."
        )
    if not same_currency:
        warnings.append(
            f"Different currencies ({left.compensation.currency} vs {right.compensation.currency}); "
            "pay deltas suppressed."
        )
    left_days = left.scope.lookback_days_effective
    right_days = right.scope.lookback_days_effective
    both_cover_30d = left_days >= 30 and right_days >= 30

    if not same_window:
        if both_cover_30d:
            warnings.append(
                f"Different effective date windows ({left_days}d vs "
                f"{right_days}d); total volume delta suppressed."
            )
        else:
            warnings.append(
                f"Different effective date windows ({left_days}d vs "
                f"{right_days}d); volume deltas suppressed."
            )
    elif not both_cover_30d:
        warnings.append(
            f"Effective date windows ({left_days}d) cover fewer than 30 days; "
            "trailing 30-day delta suppressed."
        )

    base_compatible = same_method and same_mode and same_source
    metrics: list[CompareMetricDelta] = []

    # 1. Relevant Volume
    vol_ok = base_compatible and same_window
    vol_diff = right.demand.relevant_count - left.demand.relevant_count
    metrics.append(
        CompareMetricDelta(
            metric_name="Observed relevant postings",
            left_display=str(left.demand.relevant_count),
            right_display=str(right.demand.relevant_count),
            delta_display=(f"{vol_diff:+d} ads" if vol_ok else None),
            comparable=vol_ok,
            suppression_reason=(
                None
                if vol_ok
                else "Suppressed due to incompatible method, mode, source, or lookback window."
            ),
        )
    )

    # 2. Trailing 30-day postings (requires both samples to cover at least 30 days)
    rec30_ok = base_compatible and both_cover_30d
    rec30_diff = right.demand.posted_last_30_days - left.demand.posted_last_30_days
    left_rec30_display = f"{left.demand.posted_last_30_days}/{left.demand.valid_date_denominator}"
    if left_days < 30:
        left_rec30_display = f"{left_rec30_display} ({left_days}d window)"
    right_rec30_display = f"{right.demand.posted_last_30_days}/{right.demand.valid_date_denominator}"
    if right_days < 30:
        right_rec30_display = f"{right_rec30_display} ({right_days}d window)"

    if rec30_ok:
        rec30_reason: str | None = None
    elif not base_compatible:
        rec30_reason = "Incompatible source/method/mode."
    else:
        rec30_reason = f"Effective lookback covers fewer than 30 days ({left_days}d vs {right_days}d)."

    metrics.append(
        CompareMetricDelta(
            metric_name="Trailing 30-day ads",
            left_display=left_rec30_display,
            right_display=right_rec30_display,
            delta_display=(f"{rec30_diff:+d} ads" if rec30_ok else None),
            comparable=rec30_ok,
            suppression_reason=rec30_reason,
        )
    )

    # 3. Pay Disclosure Rate
    disc_ok = base_compatible and left.demand.relevant_count > 0 and right.demand.relevant_count > 0
    disc_pp = (right.compensation.disclosure_rate - left.compensation.disclosure_rate) * 100.0
    metrics.append(
        CompareMetricDelta(
            metric_name="Explicit pay disclosure rate",
            left_display=(
                f"{left.compensation.disclosed_count}/{left.compensation.relevant_count} "
                f"({left.compensation.disclosure_rate:.1%})"
            ),
            right_display=(
                f"{right.compensation.disclosed_count}/{right.compensation.relevant_count} "
                f"({right.compensation.disclosure_rate:.1%})"
            ),
            delta_display=(f"{disc_pp:+.1f} pp" if disc_ok else None),
            comparable=disc_ok,
            suppression_reason=None if disc_ok else "Incompatible baseline or empty sample.",
        )
    )

    # 4. Comparable Pay Median (requires same currency + >=5 comparable observations on both sides)
    pay_ok = (
        base_compatible
        and same_currency
        and left.compensation.comparable_count >= 5
        and right.compensation.comparable_count >= 5
        and left.compensation.median is not None
        and right.compensation.median is not None
    )
    pay_delta: str | None = None
    pay_reason: str | None = None
    if pay_ok and left.compensation.median and right.compensation.median:
        diff_amt = right.compensation.median - left.compensation.median
        pct = (diff_amt / left.compensation.median) * 100.0
        sign = "+" if diff_amt >= 0 else "-"
        pay_delta = (
            f"{sign}{format_currency_amount(abs(diff_amt), left.compensation.currency)} "
            f"({pct:+.1f}%)"
        )
    else:
        if not same_currency:
            pay_reason = "Incompatible currencies."
        elif left.compensation.comparable_count < 5 or right.compensation.comparable_count < 5:
            pay_reason = "Insufficient comparable pay coverage (minimum 5 postings per brief)."
        else:
            pay_reason = "Incompatible method, mode, or source."

    metrics.append(
        CompareMetricDelta(
            metric_name="Comparable annual pay median",
            left_display=(
                f"{format_currency_amount(left.compensation.median, left.compensation.currency)} "
                f"(P={left.compensation.comparable_count})"
                if left.compensation.median is not None
                else "No comparable pay disclosed"
            ),
            right_display=(
                f"{format_currency_amount(right.compensation.median, right.compensation.currency)} "
                f"(P={right.compensation.comparable_count})"
                if right.compensation.median is not None
                else "No comparable pay disclosed"
            ),
            delta_display=pay_delta,
            comparable=pay_ok,
            suppression_reason=pay_reason,
        )
    )

    # 5. Shared top skills comparison
    left_skills = {s.canonical_skill: s for s in left.skills.ranked_skills}
    right_skills = {s.canonical_skill: s for s in right.skills.ranked_skills}
    all_skill_names = sorted(
        set(left_skills.keys()) | set(right_skills.keys()),
        key=lambda k: (
            -(
                (left_skills[k].share if k in left_skills else 0.0)
                + (right_skills[k].share if k in right_skills else 0.0)
            )
        ),
    )[:10]

    shared_skills: list[dict[str, object]] = []
    skills_ok = (
        base_compatible
        and left.skills.analyzed_with_text_count >= 5
        and right.skills.analyzed_with_text_count >= 5
    )
    for sk in all_skill_names:
        ls = left_skills.get(sk)
        rs = right_skills.get(sk)
        l_share = ls.share if ls else 0.0
        r_share = rs.share if rs else 0.0
        shared_skills.append(
            {
                "skill": sk,
                "left_count": ls.posting_count if ls else 0,
                "left_denominator": left.skills.analyzed_with_text_count,
                "left_share": round(l_share, 4),
                "right_count": rs.posting_count if rs else 0,
                "right_denominator": right.skills.analyzed_with_text_count,
                "right_share": round(r_share, 4),
                "delta_pp": round((r_share - l_share) * 100.0, 1) if skills_ok else None,
                "comparable": skills_ok,
            }
        )

    return BriefComparisonResponse(
        left_run_id=left.metadata.run_id,
        left_revision=left.metadata.revision_number,
        right_run_id=right.metadata.run_id,
        right_revision=right.metadata.revision_number,
        left_summary={
            "role": left.scope.effective_role,
            "location": left.scope.normalized_location,
            "mode": left.metadata.mode,
            "source": left.scope.source_name,
            "provider_id": left.metadata.provider_id,
            "window_days": left.scope.lookback_days_effective,
            "relevant_count": left.demand.relevant_count,
            "currency": left.compensation.currency,
            "outlook": left.hiring_outlook.label,
            "collected_at_utc": left.scope.collected_at_utc.isoformat(),
        },
        right_summary={
            "role": right.scope.effective_role,
            "location": right.scope.normalized_location,
            "mode": right.metadata.mode,
            "source": right.scope.source_name,
            "provider_id": right.metadata.provider_id,
            "window_days": right.scope.lookback_days_effective,
            "relevant_count": right.demand.relevant_count,
            "currency": right.compensation.currency,
            "outlook": right.hiring_outlook.label,
            "collected_at_utc": right.scope.collected_at_utc.isoformat(),
        },
        compatibility_warnings=warnings,
        metrics=metrics,
        shared_skills=shared_skills,
        caveat=(
            "Comparisons describe differences between the two observed posting samples only "
            "and do not represent market-wide time-series trends."
        ),
    )
