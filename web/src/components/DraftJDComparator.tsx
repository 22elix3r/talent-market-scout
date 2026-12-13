"use client";

import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  Copy,
  FileSearch,
  Sparkles,
} from "lucide-react";
import { useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { DraftJDComparisonResponse, MarketBrief } from "@/lib/api-types";

interface DraftJDComparatorProps {
  runId: string;
  revisionNumber: number;
  brief: MarketBrief;
  onInspectFact: (factId: string, triggerEl?: HTMLElement | null) => void;
}

interface SkillRow {
  canonical_skill: string;
  posting_count: number;
  eligible_denominator: number;
  market_share: number;
  evidence_key: string;
}

function badgeForPayPosition(position: string): { label: string; classes: string } {
  switch (position) {
    case "competitive_band":
      return {
        label: "Competitive (Inside P25–P75)",
        classes: "bg-emerald-50 text-emerald-900 border-emerald-300",
      };
    case "above_p75":
      return {
        label: "Leading Market (Above P75)",
        classes: "bg-indigo-50 text-indigo-950 border-indigo-300",
      };
    case "below_p25":
      return {
        label: "Below Market P25",
        classes: "bg-rose-50 text-rose-900 border-rose-300",
      };
    case "not_disclosed":
      return {
        label: "Pay Undisclosed in Draft",
        classes: "bg-amber-50 text-amber-900 border-amber-300",
      };
    case "currency_mismatch":
      return {
        label: "Currency Mismatch",
        classes: "bg-amber-50 text-amber-900 border-amber-300",
      };
    default:
      return {
        label: "Insufficient Market Benchmark (<5)",
        classes: "bg-slate-100 text-slate-800 border-slate-300",
      };
  }
}

function badgeForTitleAlignment(alignment: string): { label: string; classes: string } {
  switch (alignment) {
    case "exact_match":
      return {
        label: "Exact Market Title Match",
        classes: "bg-emerald-50 text-emerald-900 border-emerald-300",
      };
    case "strong_match":
      return {
        label: "Strong Title Alignment",
        classes: "bg-emerald-50 text-emerald-900 border-emerald-300",
      };
    case "partial_match":
      return {
        label: "Partial Alignment",
        classes: "bg-amber-50 text-amber-900 border-amber-300",
      };
    case "mismatch":
      return {
        label: "Diverges from Market Title",
        classes: "bg-rose-50 text-rose-900 border-rose-300",
      };
    default:
      return {
        label: "No Benchmark",
        classes: "bg-slate-100 text-slate-800 border-slate-300",
      };
  }
}

export function DraftJDComparator({
  runId,
  revisionNumber,
  brief,
  onInspectFact,
}: DraftJDComparatorProps) {
  const [expanded, setExpanded] = useState(false);
  const [draftTitle, setDraftTitle] = useState("");
  const [draftText, setDraftText] = useState("");
  const [payMin, setPayMin] = useState("");
  const [payMax, setPayMax] = useState("");
  const [currency, setCurrency] = useState<"INR" | "USD" | "GBP" | "CAD" | "AUD">(
    brief.compensation.currency
  );
  const [period, setPeriod] = useState<"annual" | "monthly" | "hourly">("annual");

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<DraftJDComparisonResponse | null>(null);
  const [copiedChecklist, setCopiedChecklist] = useState(false);

  function loadSampleDraft() {
    const role = brief.scope.effective_role;
    const topTwo = (brief.skills.ranked_skills || []).slice(0, 2).map((s) => s.canonical_skill);
    const skillText = topTwo.length > 0 ? topTwo.join(" and ") : "SQL and Excel";
    setDraftTitle(`${role} Specialist Level IV`);
    setDraftText(
      `We are looking for a motivated ${role} to join our team in ${brief.scope.normalized_location}. ` +
        `You will partner with stakeholders, prepare weekly reports using ${skillText}, ` +
        `and support cross-functional business initiatives.`
    );
    if (brief.compensation.p25) {
      setPayMin(String(Math.round(brief.compensation.p25 * 0.8)));
      setPayMax(String(Math.round(brief.compensation.p25 * 0.95)));
    } else {
      setPayMin("");
      setPayMax("");
    }
    setCurrency(brief.compensation.currency);
    setPeriod("annual");
    setExpanded(true);
  }

  async function handleCompare(e: React.FormEvent) {
    e.preventDefault();
    if (!draftTitle.trim() || !draftText.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await scoutApi.compareDraftJd(runId, revisionNumber, {
        draft_title: draftTitle.trim(),
        draft_text: draftText.trim(),
        offered_pay_min: payMin ? Number(payMin) : null,
        offered_pay_max: payMax ? Number(payMax) : null,
        offered_currency: payMin || payMax ? currency : null,
        offered_period: period,
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to benchmark draft job ad.");
    } finally {
      setSubmitting(false);
    }
  }

  async function copyRewriteChecklist() {
    if (!result) return;
    const lines = [
      `Client Draft Job Ad Review (${result.market_role} — ${result.market_location}, Rev v${result.revision_number})`,
      "",
      ...result.rewrite_checklist.map((item, i) => `${i + 1}. ${item}`),
      "",
      `Note: ${result.caveat}`,
    ];
    await navigator.clipboard.writeText(lines.join("\n"));
    setCopiedChecklist(true);
    setTimeout(() => setCopiedChecklist(false), 2000);
  }

  const titleEval = result?.title_assessment as
    | {
        alignment?: string;
        summary?: string;
        recommended_title?: string | null;
        jargon_detected?: string[];
        evidence_key?: string;
      }
    | undefined;
  const payEval = result?.pay_assessment as
    | {
        position?: string;
        summary?: string;
        client_annual_display?: string | null;
        market_p25_display?: string | null;
        market_median_display?: string | null;
        market_p75_display?: string | null;
        delta_vs_median_pct?: number | null;
        evidence_key?: string;
      }
    | undefined;
  const skillsEval = result?.skills_assessment as
    | {
        matched_skills?: SkillRow[];
        missing_skills?: SkillRow[];
        extra_draft_skills?: string[];
        top5_coverage_ratio?: number;
        summary?: string;
      }
    | undefined;

  return (
    <section
      aria-labelledby="jd-compare-heading"
      className="no-print rounded-xl border border-indigo-200 bg-indigo-50/30 p-5 space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <FileSearch className="w-5 h-5 text-[#3730A3] shrink-0 mt-0.5" aria-hidden="true" />
          <div>
            <h2 id="jd-compare-heading" className="text-base font-bold text-[#0F1D3A]">
              Compare client&rsquo;s draft job ad against this market
            </h2>
            <p className="text-xs text-slate-600 mt-0.5">
              Paste a client&rsquo;s draft title, budget, and copy to audit title searchability,
              pay positioning vs P25–P75, and missing top market skills — deterministically with
              zero extra LLM calls.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadSampleDraft}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-white hover:bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-[#3730A3] cursor-pointer"
          >
            <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Load sample draft JD</span>
          </button>
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 px-3 py-1.5 text-xs font-semibold text-[#0F1D3A] cursor-pointer"
          >
            <span>{expanded ? "Hide comparator" : "Open comparator"}</span>
            {expanded ? (
              <ChevronUp className="w-3.5 h-3.5" aria-hidden="true" />
            ) : (
              <ChevronDown className="w-3.5 h-3.5" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="space-y-5 pt-2 border-t border-indigo-200/70">
          <form onSubmit={handleCompare} className="space-y-4 bg-white rounded-lg border border-slate-200 p-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label htmlFor="jd-draft-title" className="block text-xs font-semibold text-[#0F1D3A] mb-1">
                  Client draft job title
                </label>
                <input
                  id="jd-draft-title"
                  type="text"
                  required
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                  placeholder={`e.g. ${brief.recommendations.recommended_title || brief.scope.effective_role}`}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
                />
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div>
                  <label htmlFor="jd-pay-min" className="block text-xs font-semibold text-slate-700 mb-1">
                    Pay min (opt.)
                  </label>
                  <input
                    id="jd-pay-min"
                    type="number"
                    min={1}
                    value={payMin}
                    onChange={(e) => setPayMin(e.target.value)}
                    placeholder="e.g. 90000"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums text-[#0F1D3A]"
                  />
                </div>
                <div>
                  <label htmlFor="jd-pay-max" className="block text-xs font-semibold text-slate-700 mb-1">
                    Pay max (opt.)
                  </label>
                  <input
                    id="jd-pay-max"
                    type="number"
                    min={1}
                    value={payMax}
                    onChange={(e) => setPayMax(e.target.value)}
                    placeholder="e.g. 120000"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums text-[#0F1D3A]"
                  />
                </div>
                <div>
                  <label htmlFor="jd-currency" className="block text-xs font-semibold text-slate-700 mb-1">
                    Currency
                  </label>
                  <select
                    id="jd-currency"
                    value={currency}
                    onChange={(e) =>
                      setCurrency(e.target.value as "INR" | "USD" | "GBP" | "CAD" | "AUD")
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs text-[#0F1D3A]"
                  >
                    <option value="INR">INR</option>
                    <option value="USD">USD</option>
                    <option value="GBP">GBP</option>
                    <option value="CAD">CAD</option>
                    <option value="AUD">AUD</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="jd-period" className="block text-xs font-semibold text-slate-700 mb-1">
                    Period
                  </label>
                  <select
                    id="jd-period"
                    value={period}
                    onChange={(e) => setPeriod(e.target.value as "annual" | "monthly" | "hourly")}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs text-[#0F1D3A]"
                  >
                    <option value="annual">Annual</option>
                    <option value="monthly">Monthly</option>
                    <option value="hourly">Hourly</option>
                  </select>
                </div>
              </div>
            </div>

            <div>
              <label htmlFor="jd-draft-text" className="block text-xs font-semibold text-[#0F1D3A] mb-1">
                Client draft job description text
              </label>
              <textarea
                id="jd-draft-text"
                rows={4}
                required
                value={draftText}
                onChange={(e) => setDraftText(e.target.value)}
                placeholder="Paste the client's draft responsibilities, requirements, and any salary text..."
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
              />
            </div>

            {error && (
              <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 p-3 text-xs text-rose-900">
                {error}
              </div>
            )}

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={submitting || draftTitle.trim().length < 2 || draftText.trim().length < 10}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-50 px-4 py-2 text-xs font-semibold text-white cursor-pointer"
              >
                <ClipboardCheck className="w-4 h-4" aria-hidden="true" />
                <span>{submitting ? "Benchmarking draft..." : "Benchmark draft JD"}</span>
              </button>
            </div>
          </form>

          {result && titleEval && payEval && skillsEval && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {/* Title Assessment Card */}
                <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      Title alignment
                    </span>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                        badgeForTitleAlignment(titleEval.alignment || "").classes
                      }`}
                    >
                      {badgeForTitleAlignment(titleEval.alignment || "").label}
                    </span>
                  </div>
                  <p className="text-xs text-slate-800 leading-relaxed">{titleEval.summary}</p>
                  {titleEval.jargon_detected && titleEval.jargon_detected.length > 0 && (
                    <p className="text-xs font-medium text-amber-900 flex items-center gap-1">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                      <span>Jargon / grade code detected: {titleEval.jargon_detected.join(", ")}</span>
                    </p>
                  )}
                  {titleEval.evidence_key && (
                    <button
                      type="button"
                      onClick={(e) => onInspectFact(titleEval.evidence_key!, e.currentTarget)}
                      className="text-xs font-semibold text-[#3730A3] hover:underline cursor-pointer"
                    >
                      Inspect observed titles
                    </button>
                  )}
                </div>

                {/* Pay Assessment Card */}
                <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      Pay competitiveness
                    </span>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                        badgeForPayPosition(payEval.position || "").classes
                      }`}
                    >
                      {badgeForPayPosition(payEval.position || "").label}
                    </span>
                  </div>
                  <p className="text-xs text-slate-800 leading-relaxed">{payEval.summary}</p>
                  {payEval.evidence_key && (
                    <button
                      type="button"
                      onClick={(e) => onInspectFact(payEval.evidence_key!, e.currentTarget)}
                      className="text-xs font-semibold text-[#3730A3] hover:underline cursor-pointer"
                    >
                      Inspect market pay distribution
                    </button>
                  )}
                </div>
              </div>

              {/* Skills Gap Card */}
              <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Canonical skill coverage
                  </h3>
                  <span className="text-xs font-semibold text-[#0F1D3A] tabular-nums">
                    Top-5 market skills covered:{" "}
                    {Math.round((skillsEval.top5_coverage_ratio || 0) * 100)}%
                  </span>
                </div>
                <p className="text-xs text-slate-700">{skillsEval.summary}</p>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <p className="text-[11px] font-semibold text-emerald-900 mb-1.5">
                      Covered in client draft ({skillsEval.matched_skills?.length || 0})
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {skillsEval.matched_skills && skillsEval.matched_skills.length > 0 ? (
                        skillsEval.matched_skills.map((sk) => (
                          <button
                            key={sk.canonical_skill}
                            type="button"
                            onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                            className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 px-2.5 py-0.5 text-xs font-medium text-emerald-950 cursor-pointer"
                          >
                            <CheckCircle2 className="w-3 h-3" aria-hidden="true" />
                            <span>
                              {sk.canonical_skill} ({sk.posting_count}/{sk.eligible_denominator})
                            </span>
                          </button>
                        ))
                      ) : (
                        <span className="text-xs text-slate-500">None of top market skills detected.</span>
                      )}
                    </div>
                  </div>

                  <div>
                    <p className="text-[11px] font-semibold text-amber-900 mb-1.5">
                      Missing high-frequency market skills ({skillsEval.missing_skills?.length || 0})
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {skillsEval.missing_skills && skillsEval.missing_skills.length > 0 ? (
                        skillsEval.missing_skills.map((sk) => (
                          <button
                            key={sk.canonical_skill}
                            type="button"
                            onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                            className="rounded-full border border-amber-300 bg-amber-50 hover:bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-950 cursor-pointer"
                          >
                            + {sk.canonical_skill} ({sk.posting_count}/{sk.eligible_denominator})
                          </button>
                        ))
                      ) : (
                        <span className="text-xs text-emerald-800">All top market skills covered!</span>
                      )}
                    </div>
                  </div>
                </div>
              </div>

              {/* Actionable Rewrite Checklist */}
              <div className="rounded-lg border border-indigo-200 bg-white p-4 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-[#3730A3]">
                    Evidence-backed rewrite checklist for client call
                  </h3>
                  <button
                    type="button"
                    onClick={() => void copyRewriteChecklist()}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-[#0F1D3A] hover:bg-slate-50 cursor-pointer"
                  >
                    {copiedChecklist ? (
                      <Check className="w-3.5 h-3.5 text-emerald-700" aria-hidden="true" />
                    ) : (
                      <Copy className="w-3.5 h-3.5" aria-hidden="true" />
                    )}
                    <span>{copiedChecklist ? "Copied" : "Copy checklist"}</span>
                  </button>
                </div>
                <ol className="list-decimal pl-5 space-y-1.5 text-xs text-slate-800">
                  {result.rewrite_checklist.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ol>
                <p className="text-[11px] text-slate-500 italic">{result.caveat}</p>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
