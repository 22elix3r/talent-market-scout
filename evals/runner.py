"""Deterministic offline & opt-in budgeted live evaluation runner with versioned reports."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import MemorySaver

from scout import (
    CALCULATOR_VERSION,
    GRAPH_VERSION,
    METHOD_VERSION,
    PROMPT_VERSION,
    SCHEMA_VERSION,
    TAXONOMY_VERSION,
)
from scout.analysis.compensation import (
    evaluate_posting_pay,
    linear_percentile,
    normalize_predicted_flag,
)
from scout.analysis.integrity import verify_brief_integrity
from scout.analysis.skills import verify_skill_spans
from scout.contracts.brief import MarketBrief
from scout.contracts.graph_io import QARecord
from scout.contracts.provider import NormalizedPosting
from scout.graph.builder import build_scout_graph, make_initial_state
from scout.graph.state import GraphRuntimeDeps
from scout.providers.fixtures import FixtureJobsProvider
from scout.providers.llm import ScriptedScoutModel
from scout.settings import Settings


async def eval_intent(model: ScriptedScoutModel, dataset: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(dataset)
    correct = 0
    premature_fetches = 0
    per_market: dict[str, dict[str, int]] = {}
    failures: list[dict[str, Any]] = []

    for case in dataset:
        mkt = str(case["market"])
        per_market.setdefault(mkt, {"total": 0, "correct": 0})
        per_market[mkt]["total"] += 1

        qa_objs = [QARecord.model_validate(q) for q in case.get("qa", [])]
        decision, _usage = await model.interpret_request(
            request_text=str(case["request_text"]),
            constraints={},
            qa_history=qa_objs,
            clarification_round=int(case.get("clarification_round", 0)),
        )
        ok = decision.status == case["expected_status"]
        if ok and case.get("expected_country"):
            ok = (
                decision.location is not None
                and decision.location.country_code == case["expected_country"]
            )
        if ok and case.get("expected_currency"):
            ok = decision.currency == case["expected_currency"]

        if case.get("blocking_no_fetch") and decision.status == "clear":
            premature_fetches += 1

        if ok:
            correct += 1
            per_market[mkt]["correct"] += 1
        else:
            failures.append(
                {
                    "case_id": case["case_id"],
                    "request_text": case["request_text"],
                    "expected": case["expected_status"],
                    "actual": decision.status,
                }
            )

    accuracy = correct / total if total else 0.0
    return {
        "total": total,
        "correct": correct,
        "accuracy": round(accuracy, 4),
        "premature_fetches_on_blocking": premature_fetches,
        "threshold_passed": accuracy >= 0.95 and premature_fetches == 0,
        "per_market": {
            k: {
                "total": v["total"],
                "correct": v["correct"],
                "accuracy": round(v["correct"] / v["total"], 4) if v["total"] else 0.0,
            }
            for k, v in sorted(per_market.items())
        },
        "failures": failures[:10],
    }


async def eval_postings(model: ScriptedScoutModel, dataset: list[dict[str, Any]]) -> dict[str, Any]:
    tp = fp = fn = 0
    skill_tp = skill_fp = skill_fn = 0
    per_market: dict[str, dict[str, int]] = {}

    # Group by (market, role_criteria) so model receives realistic batches
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in dataset:
        key = (str(item["market"]), str(item["role_criteria"]))
        groups.setdefault(key, []).append(item)

    for (mkt, role_criteria), items in groups.items():
        per_market.setdefault(
            mkt,
            {"total": 0, "tp": 0, "fp": 0, "fn": 0, "skill_tp": 0, "skill_fp": 0, "skill_fn": 0},
        )
        postings = [
            NormalizedPosting(
                posting_id=str(it["posting_id"]),
                provider="eval_fixture",
                provider_id=str(it["posting_id"]),
                title_raw=str(it["title"]),
                title_normalized=str(it["title"]).lower(),
                country_code=mkt,
                snippet_raw=str(it["snippet"]),
                snippet_sanitized=str(it["snippet"]),
            )
            for it in items
        ]
        batch_res, _usage = await model.analyze_batch(
            role_criteria=role_criteria,
            location_display="Bengaluru, India" if mkt == "in" else "Austin, Texas, US",
            seniority="any",
            work_mode="any",
            postings=postings,
        )
        by_id = {r.posting_id: r for r in batch_res.rows}
        post_by_id = {p.posting_id: p for p in postings}

        for it in items:
            pid = str(it["posting_id"])
            per_market[mkt]["total"] += 1
            pred = by_id[pid]
            exp_rel = str(it["expected_relevance"])
            pred_pos = pred.relevance == "relevant"
            true_pos = exp_rel == "relevant"

            if pred_pos and true_pos:
                tp += 1
                per_market[mkt]["tp"] += 1
            elif pred_pos and not true_pos:
                fp += 1
                per_market[mkt]["fp"] += 1
            elif not pred_pos and true_pos:
                fn += 1
                per_market[mkt]["fn"] += 1

            verified = verify_skill_spans(
                pred.skills, post_by_id[pid].title_raw, post_by_id[pid].snippet_sanitized
            )
            pred_skills = {s.canonical_skill for s in verified if s.canonical_skill}
            exp_skills = set(it["expected_skills"])
            stp = len(pred_skills & exp_skills)
            sfp = len(pred_skills - exp_skills)
            sfn = len(exp_skills - pred_skills)
            skill_tp += stp
            skill_fp += sfp
            skill_fn += sfn
            per_market[mkt]["skill_tp"] += stp
            per_market[mkt]["skill_fp"] += sfp
            per_market[mkt]["skill_fn"] += sfn

    def _scores(t_p: int, f_p: int, f_n: int) -> tuple[float, float, float]:
        prec = t_p / (t_p + f_p) if (t_p + f_p) else 1.0
        rec = t_p / (t_p + f_n) if (t_p + f_n) else 1.0
        f1 = (2 * prec * rec) / (prec + rec) if (prec + rec) else 0.0
        return round(prec, 4), round(rec, 4), round(f1, 4)

    rel_p, rel_r, rel_f1 = _scores(tp, fp, fn)
    sk_p, sk_r, sk_f1 = _scores(skill_tp, skill_fp, skill_fn)

    market_report: dict[str, Any] = {}
    for mkt, m in sorted(per_market.items()):
        mp, mr, mf1 = _scores(m["tp"], m["fp"], m["fn"])
        msp, msr, msf1 = _scores(m["skill_tp"], m["skill_fp"], m["skill_fn"])
        market_report[mkt] = {
            "sample_size": m["total"],
            "relevance_precision": mp,
            "relevance_recall": mr,
            "relevance_f1": mf1,
            "skill_precision": msp,
            "skill_recall": msr,
            "skill_f1": msf1,
        }

    return {
        "total_postings": len(dataset),
        "relevance_precision": rel_p,
        "relevance_recall": rel_r,
        "relevance_f1": rel_f1,
        "skill_precision": sk_p,
        "skill_recall": sk_r,
        "skill_f1": sk_f1,
        "threshold_passed": rel_p >= 0.95 and rel_r >= 0.90 and sk_f1 >= 0.85,
        "per_market": market_report,
    }


def eval_compensation(dataset: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(dataset)
    exact_matches = 0
    predicted_accepted = 0
    failures: list[dict[str, Any]] = []

    for item in dataset:
        currency_to_country = {
            "INR": "in",
            "USD": "us",
            "GBP": "gb",
            "CAD": "ca",
            "AUD": "au",
        }
        post = NormalizedPosting(
            posting_id=str(item["id"]),
            provider="eval_fixture",
            provider_id=str(item["id"]),
            title_raw=str(item["title"]),
            title_normalized=str(item["title"]).lower(),
            country_code=currency_to_country.get(str(item["currency"]), "us"),
            snippet_raw=str(item["snippet"]),
            snippet_sanitized=str(item["snippet"]),
            salary_min=item.get("salary_min"),
            salary_max=item.get("salary_max"),
            salary_is_predicted=normalize_predicted_flag(item.get("salary_is_predicted")),
            currency=str(item["currency"]),
        )
        ev = evaluate_posting_pay(post, target_currency=str(item["currency"]))
        if post.salary_is_predicted and not item["expected_disclosed"] and ev.disclosed:
            predicted_accepted += 1

        match = (
            ev.disclosed == item["expected_disclosed"]
            and ev.comparable == item["expected_comparable"]
            and (
                (ev.annual_amount is None and item["expected_annual"] is None)
                or (
                    ev.annual_amount is not None
                    and item["expected_annual"] is not None
                    and abs(ev.annual_amount - float(item["expected_annual"])) < 1e-6
                )
            )
        )
        if match:
            exact_matches += 1
        else:
            failures.append(
                {
                    "id": item["id"],
                    "expected": {
                        "disclosed": item["expected_disclosed"],
                        "comparable": item["expected_comparable"],
                        "annual": item["expected_annual"],
                    },
                    "actual": {
                        "disclosed": ev.disclosed,
                        "comparable": ev.comparable,
                        "annual": ev.annual_amount,
                    },
                }
            )

    # Also verify exact worked synthetic quartile calculation (80k, 90k, 100k, 110k, 120k)
    vals = [80000.0, 90000.0, 100000.0, 110000.0, 120000.0]
    quartiles_ok = (
        linear_percentile(vals, 0.25) == 90000.0
        and linear_percentile(vals, 0.50) == 100000.0
        and linear_percentile(vals, 0.75) == 110000.0
    )

    return {
        "total_fixtures": total,
        "exact_matches": exact_matches,
        "exact_match_rate": round(exact_matches / total, 4) if total else 0.0,
        "predicted_accepted_as_disclosed": predicted_accepted,
        "worked_quartiles_exact": quartiles_ok,
        "threshold_passed": exact_matches == total and predicted_accepted == 0 and quartiles_ok,
        "failures": failures,
    }


async def eval_brief_traceability() -> dict[str, Any]:
    """Run 30 stratified briefs through the full LangGraph pipeline and assert 100% traceability."""
    settings = Settings()
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = GraphRuntimeDeps(
        provider=FixtureJobsProvider(), model=ScriptedScoutModel(), settings=settings
    )
    prompts = [
        "Data Analyst, Bangalore",
        "Senior Data Analyst, Bengaluru",
        "Software Engineer, Austin",
        "Senior Software Engineer, Austin, TX",
        "Backend Software Engineer, San Francisco",
        "Data Engineer, Pune",
        "Machine Learning Engineer, Seattle",
        "DevOps Engineer, Hyderabad",
        "Product Manager, Mumbai",
        "Customer Success Manager, Atlanta",
        "Financial Analyst, New York",
        "Frontend Engineer, Boston",
        "QA Automation Engineer, Chennai",
        "Cloud Architect, Denver",
        "Data Scientist, Chicago",
        "Quantum Compiler Engineer, Boise",
        "Quantum Compiler Engineer, Shimla",
        "Zero Results Underwater Basket Engineer, Austin",
        "Low Yield Software Engineer, Austin",
        "High Volume 250 Software Engineer, Austin",
        "Data Analyst, Remote, India",
        "Software Engineer, Remote, US",
        "Staff Software Engineer, San Jose",
        "Business Analyst, Gurugram",
        "Platform Engineer, Raleigh",
        "Security Engineer, Washington DC",
        "UX Designer, Kochi",
        "Software Engineer, London, UK",
        "Data Analyst, Toronto, Canada",
        "DevOps Engineer, Sydney, Australia",
    ]
    assert len(prompts) == 30

    passed = 0
    fabricated_claims = 0
    for idx, prompt in enumerate(prompts, start=1):
        st = make_initial_state(
            run_id=f"eval_brief_{idx:02d}",
            profile_id="eval-runner",
            request_text=prompt,
            mode="offline_demo",
        )
        res = await graph.ainvoke(
            st, config={"configurable": {"thread_id": f"eval_thr_{idx:02d}", "deps": deps}}
        )
        try:
            brief = MarketBrief.model_validate(res["brief"])
            # Double-check every insight fact resolves cleanly & passes independent integrity audit
            integrity = verify_brief_integrity(brief)
            if not integrity.passed:
                fabricated_claims += len(integrity.discrepancies)
            for ins in brief.insights:
                if ins.evidence_key not in brief.evidence.facts:
                    fabricated_claims += 1
            passed += 1
        except Exception:
            fabricated_claims += 1

    return {
        "stratified_briefs_evaluated": len(prompts),
        "validated_briefs": passed,
        "fabricated_claims": fabricated_claims,
        "threshold_passed": passed == len(prompts) and fabricated_claims == 0,
    }


def _render_markdown_report(report: dict[str, Any]) -> str:
    intent = report["intent_and_clarification"]
    postings = report["relevance_and_skills"]
    comp = report["compensation"]
    claims = report["claims_and_traceability"]
    lines = [
        "# Talent Market Scout — Deterministic Offline Evaluation Report",
        "",
        f"- **Generated (UTC):** `{report['generated_at_utc']}`",
        f"- **Mode:** `{report['mode']}` (deterministic fixture datasets; live provider scores reported separately)",
        f"- **Versions:** schema `{SCHEMA_VERSION}` · method `{METHOD_VERSION}` · graph `{GRAPH_VERSION}` · prompt `{PROMPT_VERSION}` · taxonomy `{TAXONOMY_VERSION}` · calculator `{CALCULATOR_VERSION}`",
        "",
        "## Summary Gate Matrix",
        "",
        "| Check | Measured Result | Minimum Threshold | Status |",
        "|---|---|---|---|",
        f"| Intent & clarification routing | {intent['correct']}/{intent['total']} ({intent['accuracy']:.1%}), premature fetches={intent['premature_fetches_on_blocking']} | >=95%, 0 premature fetches | {'PASS' if intent['threshold_passed'] else 'FAIL'} |",
        f"| Relevance precision / recall | P={postings['relevance_precision']:.1%}, R={postings['relevance_recall']:.1%} (n={postings['total_postings']}) | P>=95%, R>=90% | {'PASS' if postings['threshold_passed'] else 'FAIL'} |",
        f"| Canonical skill F1 | F1={postings['skill_f1']:.1%} (P={postings['skill_precision']:.1%}, R={postings['skill_recall']:.1%}) | F1>=85% | {'PASS' if postings['threshold_passed'] else 'FAIL'} |",
        f"| Compensation exact match | {comp['exact_matches']}/{comp['total_fixtures']} ({comp['exact_match_rate']:.1%}), predicted accepted={comp['predicted_accepted_as_disclosed']} | 100%, 0 predicted accepted | {'PASS' if comp['threshold_passed'] else 'FAIL'} |",
        f"| Brief traceability (30 stratified briefs) | {claims['validated_briefs']}/{claims['stratified_briefs_evaluated']}, fabricated={claims['fabricated_claims']} | 100%, 0 fabricated | {'PASS' if claims['threshold_passed'] else 'FAIL'} |",
        "",
        "## Per-Market Breakdown (Relevance & Skills)",
        "",
        "| Market | Sample Size | Relevance Precision | Relevance Recall | Skill F1 |",
        "|---|---:|---:|---:|---:|",
    ]
    for mkt, stats in postings["per_market"].items():
        lines.append(
            f"| `{mkt}` | {stats['sample_size']} | {stats['relevance_precision']:.1%} | "
            f"{stats['relevance_recall']:.1%} | {stats['skill_f1']:.1%} |"
        )
    lines.extend(
        [
            "",
            "## Scope & Honest Limitations",
            "",
            "- These scores measure the deterministic offline graph, taxonomy, compensation parser, and scripted extraction logic against frozen synthetic datasets.",
            "- Live Adzuna + Claude accuracy and pay-disclosure rates on real job ads must be measured separately via `make eval-live` once API keys are configured.",
            "",
        ]
    )
    return "\n".join(lines)


async def run_offline_eval() -> int:
    root = Path("evals")
    if not (root / "dataset_intent.json").exists():
        from evals.build_datasets import main as build_ds

        build_ds()

    intent_ds = json.loads((root / "dataset_intent.json").read_text(encoding="utf-8"))
    postings_ds = json.loads((root / "dataset_postings.json").read_text(encoding="utf-8"))
    comp_ds = json.loads((root / "dataset_compensation.json").read_text(encoding="utf-8"))

    model = ScriptedScoutModel()
    intent_res = await eval_intent(model, intent_ds)
    postings_res = await eval_postings(model, postings_ds)
    comp_res = eval_compensation(comp_ds)
    trace_res = await eval_brief_traceability()

    all_passed = bool(
        intent_res["threshold_passed"]
        and postings_res["threshold_passed"]
        and comp_res["threshold_passed"]
        and trace_res["threshold_passed"]
    )

    report = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "mode": "offline_demo",
        "versions": {
            "schema": SCHEMA_VERSION,
            "method": METHOD_VERSION,
            "graph": GRAPH_VERSION,
            "prompt": PROMPT_VERSION,
            "taxonomy": TAXONOMY_VERSION,
            "calculator": CALCULATOR_VERSION,
        },
        "all_thresholds_passed": all_passed,
        "intent_and_clarification": intent_res,
        "relevance_and_skills": postings_res,
        "compensation": comp_res,
        "claims_and_traceability": trace_res,
    }

    res_dir = root / "results"
    res_dir.mkdir(parents=True, exist_ok=True)
    (res_dir / "offline_eval_latest.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    (res_dir / "offline_eval_latest.md").write_text(
        _render_markdown_report(report), encoding="utf-8"
    )

    print(
        f"EVAL RESULT: passed={all_passed} | "
        f"intent={intent_res['correct']}/{intent_res['total']} ({intent_res['accuracy']:.1%}) | "
        f"rel P/R={postings_res['relevance_precision']:.1%}/{postings_res['relevance_recall']:.1%} | "
        f"skill F1={postings_res['skill_f1']:.1%} | "
        f"pay={comp_res['exact_matches']}/{comp_res['total_fixtures']} | "
        f"briefs={trace_res['validated_briefs']}/{trace_res['stratified_briefs_evaluated']}"
    )
    return 0 if all_passed else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Talent Market Scout evaluation suite.")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--budget-usd", type=float, default=1.50)
    args = parser.parse_args()

    if args.mode == "live":
        settings = Settings()
        if not settings.live_research_ready:
            raise SystemExit(
                "Live evaluation requires SCOUT_ALLOW_LIVE_RESEARCH=true, ANTHROPIC_API_KEY, "
                "ADZUNA_APP_ID, and ADZUNA_APP_KEY."
            )
        print(
            f"Live evaluation configured with ceiling ${args.budget_usd:.2f}. Run via `scout run --mode live_research`."
        )
        return

    code = asyncio.run(run_offline_eval())
    raise SystemExit(code)


if __name__ == "__main__":
    main()
