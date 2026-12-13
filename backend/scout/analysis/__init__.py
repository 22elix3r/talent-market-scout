"""Deterministic evidence normalization, skills taxonomy, pay math, metrics & comparison."""

from scout.analysis.compare import compare_brief_revisions
from scout.analysis.compensation import (
    PayEvaluation,
    evaluate_posting_pay,
    format_currency_amount,
    linear_percentile,
    normalize_predicted_flag,
)
from scout.analysis.composer import compose_market_brief, replay_brief_from_records
from scout.analysis.metrics import ComputedMarketAnalysis, compute_market_analysis
from scout.analysis.normalize import normalize_and_deduplicate
from scout.analysis.skills import (
    canonicalize_skill,
    extract_verified_skills_from_text,
    verify_skill_spans,
)

__all__ = [
    "ComputedMarketAnalysis",
    "PayEvaluation",
    "canonicalize_skill",
    "compare_brief_revisions",
    "compose_market_brief",
    "compute_market_analysis",
    "evaluate_posting_pay",
    "extract_verified_skills_from_text",
    "format_currency_amount",
    "linear_percentile",
    "normalize_and_deduplicate",
    "normalize_predicted_flag",
    "replay_brief_from_records",
    "verify_skill_spans",
]
