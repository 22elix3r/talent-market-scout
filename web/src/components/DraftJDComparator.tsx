"use client";

import {
  AlertTriangle,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  Copy,
  FileText,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { DraftJDComparisonResponse, MarketBrief } from "@/lib/api-types";

interface DraftJDComparatorProps {
  sectionId?: string;
  runId: string;
  revisionNumber: number;
  brief: MarketBrief;
  sampleId?: string | null;
  openSignal?: number;
  onInspectFact: (factId: string, triggerEl?: HTMLElement | null) => void;
}

interface SkillRow {
  canonical_skill: string;
  posting_count: number;
  eligible_denominator: number;
  market_share: number;
  evidence_key: string;
}

interface ScopedBenchmarkResult {
  runId: string;
  revisionNumber: number;
  data: DraftJDComparisonResponse;
}

function payPositionMeta(position: string): { label: string; textClass: string } {
  switch (position) {
    case "competitive_band":
      return {
        label: "Competitive (Inside P25–P75)",
        textClass: "text-[var(--positive-ink)]",
      };
    case "above_p75":
      return {
        label: "Leading market (Above P75)",
        textClass: "text-[var(--accent)]",
      };
    case "below_p25":
      return {
        label: "Below market P25",
        textClass: "text-[var(--danger-ink)]",
      };
    case "not_disclosed":
      return {
        label: "Pay undisclosed in draft",
        textClass: "text-[var(--warn-ink)]",
      };
    case "currency_mismatch":
      return {
        label: "Currency mismatch",
        textClass: "text-[var(--warn-ink)]",
      };
    default:
      return {
        label: "Insufficient market benchmark (<5)",
        textClass: "text-[var(--ink-muted)]",
      };
  }
}

function titleAlignmentMeta(alignment: string): { label: string; textClass: string } {
  switch (alignment) {
    case "exact_match":
      return {
        label: "Exact market title match",
        textClass: "text-[var(--positive-ink)]",
      };
    case "strong_match":
      return {
        label: "Strong title alignment",
        textClass: "text-[var(--positive-ink)]",
      };
    case "partial_match":
      return {
        label: "Partial alignment",
        textClass: "text-[var(--warn-ink)]",
      };
    case "mismatch":
      return {
        label: "Diverges from market title",
        textClass: "text-[var(--danger-ink)]",
      };
    default:
      return {
        label: "No benchmark",
        textClass: "text-[var(--ink-muted)]",
      };
  }
}

export function DraftJDComparator({
  sectionId,
  runId,
  revisionNumber,
  brief,
  sampleId = null,
  openSignal = 0,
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
  const [benchmarkState, setBenchmarkState] = useState<ScopedBenchmarkResult | null>(null);
  const [staleNotice, setStaleNotice] = useState<string | null>(null);
  const [copiedChecklist, setCopiedChecklist] = useState(false);

  const requestSeqRef = useRef(0);
  const scopeRef = useRef({ runId, revisionNumber });
  const panelRef = useRef<HTMLDivElement | null>(null);

  // Open immediately when jumped to from the "Draft JD" section link or hash navigation
  useEffect(() => {
    if (openSignal > 0) {
      setExpanded(true);
    }
  }, [openSignal]);

  useEffect(() => {
    if (!sectionId) return;
    function onHashChange() {
      if (window.location.hash === `#${sectionId}`) {
        setExpanded(true);
      }
    }
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, [sectionId]);

  // Keep user's entered draft across revision switches, but invalidate benchmark results and in-flight calls
  useEffect(() => {
    const prevScope = scopeRef.current;
    const scopeChanged =
      prevScope.runId !== runId || prevScope.revisionNumber !== revisionNumber;
    scopeRef.current = { runId, revisionNumber };

    if (!scopeChanged) return;

    requestSeqRef.current += 1;
    setSubmitting(false);
    setError(null);
    setCopiedChecklist(false);
    setCurrency(brief.compensation.currency);
    setBenchmarkState((prev) => {
      if (prev && (prev.runId !== runId || prev.revisionNumber !== revisionNumber)) {
        setStaleNotice(
          `Revision changed to v${revisionNumber}. Your draft was kept — run Benchmark draft JD again to evaluate against v${revisionNumber}.`
        );
        return null;
      }
      return prev;
    });
  }, [runId, revisionNumber, brief.compensation.currency]);

  function handleToggleComparator() {
    setExpanded((prev) => {
      const next = !prev;
      if (next) {
        requestAnimationFrame(() => {
          panelRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
      }
      return next;
    });
  }

  // Only display results produced for the exact current run and revision
  const result =
    benchmarkState &&
    benchmarkState.runId === runId &&
    benchmarkState.revisionNumber === revisionNumber
      ? benchmarkState.data
      : null;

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
    const reqSeq = ++requestSeqRef.current;
    const reqRunId = runId;
    const reqRev = revisionNumber;

    setSubmitting(true);
    setError(null);
    setStaleNotice(null);
    try {
      const payload = {
        draft_title: draftTitle.trim(),
        draft_text: draftText.trim(),
        offered_pay_min: payMin ? Number(payMin) : null,
        offered_pay_max: payMax ? Number(payMax) : null,
        offered_currency: payMin || payMax ? currency : null,
        offered_period: period,
      };
      const res = sampleId
        ? await scoutApi.compareLiveSampleDraftJd(sampleId, payload)
        : await scoutApi.compareDraftJd(reqRunId, reqRev, payload);
      if (
        reqSeq !== requestSeqRef.current ||
        scopeRef.current.runId !== reqRunId ||
        scopeRef.current.revisionNumber !== reqRev
      ) {
        return;
      }
      setBenchmarkState({ runId: reqRunId, revisionNumber: reqRev, data: res });
    } catch (err) {
      if (
        reqSeq !== requestSeqRef.current ||
        scopeRef.current.runId !== reqRunId ||
        scopeRef.current.revisionNumber !== reqRev
      ) {
        return;
      }
      setError(err instanceof ScoutApiError ? err.message : "Failed to benchmark draft job ad");
    } finally {
      if (reqSeq === requestSeqRef.current) {
        setSubmitting(false);
      }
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
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopiedChecklist(true);
      setTimeout(() => setCopiedChecklist(false), 2000);
    } catch {
      // Ignore clipboard permission errors
    }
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
      id={sectionId}
      tabIndex={sectionId ? -1 : undefined}
      aria-labelledby="jd-compare-heading"
      className="brief-section-target no-print pt-6 border-t border-[var(--hairline)] space-y-4 focus:outline-none"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="prose-measure">
          <h2 id="jd-compare-heading" className="text-base font-semibold text-[var(--ink)]">
            Compare a draft job ad against this market
          </h2>
          <p className="text-sm text-[var(--ink-secondary)] mt-1 leading-6">
            Paste a draft title, pay range, and copy to check title alignment, pay competitiveness
            against P25–P75, and missing top market skills locally with zero extra API calls.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={loadSampleDraft}
            className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] px-3.5 text-sm font-medium text-[var(--ink)] transition-colors duration-150 cursor-pointer"
          >
            <FileText className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Load sample draft JD</span>
          </button>
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls="draft-jd-comparator-panel"
            onClick={handleToggleComparator}
            className="inline-flex items-center gap-1.5 h-9 rounded-lg px-3 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
          >
            <span>{expanded ? "Hide comparator" : "Open comparator"}</span>
            {expanded ? (
              <ChevronUp className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            ) : (
              <ChevronDown className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            )}
          </button>
        </div>
      </div>

      {expanded && (
        <div id="draft-jd-comparator-panel" ref={panelRef} className="space-y-5">
          <form onSubmit={handleCompare} className="space-y-4 rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-5">
            <div>
              <label
                htmlFor="jd-draft-title"
                className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
              >
                Draft job title
              </label>
              <input
                id="jd-draft-title"
                type="text"
                required
                value={draftTitle}
                onChange={(e) => setDraftTitle(e.target.value)}
                placeholder={brief.recommendations.recommended_title || brief.scope.effective_role}
                className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-12 gap-3.5">
              <div className="md:col-span-4">
                <label
                  htmlFor="jd-pay-min"
                  className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                >
                  Pay min (optional)
                </label>
                <input
                  id="jd-pay-min"
                  type="number"
                  min={1}
                  value={payMin}
                  onChange={(e) => setPayMin(e.target.value)}
                  placeholder="900000"
                  className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm font-mono-code tabular-nums text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
                />
              </div>
              <div className="md:col-span-4">
                <label
                  htmlFor="jd-pay-max"
                  className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                >
                  Pay max (optional)
                </label>
                <input
                  id="jd-pay-max"
                  type="number"
                  min={1}
                  value={payMax}
                  onChange={(e) => setPayMax(e.target.value)}
                  placeholder="1200000"
                  className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm font-mono-code tabular-nums text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
                />
              </div>
              <div className="md:col-span-2">
                <label
                  htmlFor="jd-currency"
                  className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                >
                  Currency
                </label>
                <select
                  id="jd-currency"
                  value={currency}
                  onChange={(e) =>
                    setCurrency(e.target.value as "INR" | "USD" | "GBP" | "CAD" | "AUD")
                  }
                  className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
                >
                  <option value="INR">INR</option>
                  <option value="USD">USD</option>
                  <option value="GBP">GBP</option>
                  <option value="CAD">CAD</option>
                  <option value="AUD">AUD</option>
                </select>
              </div>
              <div className="md:col-span-2">
                <label
                  htmlFor="jd-period"
                  className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                >
                  Period
                </label>
                <select
                  id="jd-period"
                  value={period}
                  onChange={(e) => setPeriod(e.target.value as "annual" | "monthly" | "hourly")}
                  className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
                >
                  <option value="annual">Annual</option>
                  <option value="monthly">Monthly</option>
                  <option value="hourly">Hourly</option>
                </select>
              </div>
            </div>

            <div>
              <label
                htmlFor="jd-draft-text"
                className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
              >
                Draft job description text
              </label>
              <textarea
                id="jd-draft-text"
                rows={4}
                required
                value={draftText}
                onChange={(e) => setDraftText(e.target.value)}
                placeholder="Paste draft responsibilities, requirements, and any salary text"
                className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 py-2.5 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
              />
            </div>

            {staleNotice && !result && (
              <div
                role="status"
                className="rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] p-3 text-sm text-[var(--accent)]"
              >
                {staleNotice}
              </div>
            )}

            {error && (
              <div
                role="alert"
                className="rounded-lg border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3 text-sm text-[var(--danger-ink)]"
              >
                {error}
              </div>
            )}

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={submitting || draftTitle.trim().length < 2 || draftText.trim().length < 10}
                className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 px-4 text-sm font-medium text-white active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
              >
                <ClipboardCheck className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                <span>{submitting ? "Benchmarking draft..." : "Benchmark draft JD"}</span>
              </button>
            </div>
          </form>

          {result && titleEval && payEval && skillsEval && (
            <div className="space-y-6">
              {/* Title & Pay Evaluation Split */}
              <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-[var(--hairline)] border-t border-b border-[var(--hairline)]">
                <div className="py-4 md:pr-6 space-y-2">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-[13px] font-medium text-[var(--ink-muted)]">
                      Title alignment
                    </span>
                    <span
                      className={`text-sm font-medium ${
                        titleAlignmentMeta(titleEval.alignment || "").textClass
                      }`}
                    >
                      {titleAlignmentMeta(titleEval.alignment || "").label}
                    </span>
                  </div>
                  <p className="text-sm text-[var(--ink-secondary)] leading-6">
                    {titleEval.summary}
                  </p>
                  {titleEval.jargon_detected && titleEval.jargon_detected.length > 0 && (
                    <p className="text-[13px] font-medium text-[var(--warn-ink)] flex items-center gap-1.5">
                      <AlertTriangle className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                      <span>
                        Jargon or grade code detected: {titleEval.jargon_detected.join(", ")}
                      </span>
                    </p>
                  )}
                  {titleEval.evidence_key && (
                    <button
                      type="button"
                      onClick={(e) => onInspectFact(titleEval.evidence_key!, e.currentTarget)}
                      className="inline-flex items-center gap-1 text-sm font-medium text-[var(--accent)] hover:text-[var(--accent-hover)] transition-colors duration-150 cursor-pointer"
                    >
                      <span>Inspect observed titles</span>
                      <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                    </button>
                  )}
                </div>

                <div className="py-4 md:pl-6 space-y-2">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-[13px] font-medium text-[var(--ink-muted)]">
                      Pay competitiveness
                    </span>
                    <span
                      className={`text-sm font-medium ${
                        payPositionMeta(payEval.position || "").textClass
                      }`}
                    >
                      {payPositionMeta(payEval.position || "").label}
                    </span>
                  </div>
                  <p className="text-sm text-[var(--ink-secondary)] leading-6">{payEval.summary}</p>
                  {payEval.evidence_key && (
                    <button
                      type="button"
                      onClick={(e) => onInspectFact(payEval.evidence_key!, e.currentTarget)}
                      className="inline-flex items-center gap-1 text-sm font-medium text-[var(--accent)] hover:text-[var(--accent-hover)] transition-colors duration-150 cursor-pointer"
                    >
                      <span>Inspect market pay distribution</span>
                      <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                    </button>
                  )}
                </div>
              </div>

              {/* Canonical Skill Coverage */}
              <div className="space-y-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h3 className="text-sm font-semibold text-[var(--ink)]">
                    Canonical skill coverage
                  </h3>
                  <span className="text-[13px] font-mono-code font-medium text-[var(--ink)] tabular-nums">
                    Top-5 market skills covered{" "}
                    {Math.round((skillsEval.top5_coverage_ratio || 0) * 100)}%
                  </span>
                </div>
                <p className="text-sm text-[var(--ink-secondary)] prose-measure">
                  {skillsEval.summary}
                </p>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <p className="text-[13px] font-semibold text-[var(--positive-ink)]">
                      Covered in draft ({skillsEval.matched_skills?.length || 0})
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {skillsEval.matched_skills && skillsEval.matched_skills.length > 0 ? (
                        skillsEval.matched_skills.map((sk) => (
                          <button
                            key={sk.canonical_skill}
                            type="button"
                            onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                            className="inline-flex items-center gap-1.5 rounded-md bg-[var(--positive-bg)] hover:opacity-85 px-2.5 py-1 text-[13px] text-[var(--positive-ink)] tabular-nums transition-opacity duration-150 cursor-pointer"
                          >
                            <Check className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                            <span>
                              {sk.canonical_skill} ({sk.posting_count}/{sk.eligible_denominator})
                            </span>
                          </button>
                        ))
                      ) : (
                        <span className="text-[13px] text-[var(--ink-muted)]">
                          None of top market skills detected
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="space-y-2">
                    <p className="text-[13px] font-semibold text-[var(--warn-ink)]">
                      Missing high-frequency skills ({skillsEval.missing_skills?.length || 0})
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {skillsEval.missing_skills && skillsEval.missing_skills.length > 0 ? (
                        skillsEval.missing_skills.map((sk) => (
                          <button
                            key={sk.canonical_skill}
                            type="button"
                            onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                            className="rounded-md bg-[var(--warn-bg)] hover:opacity-85 px-2.5 py-1 text-[13px] text-[var(--warn-ink)] tabular-nums transition-opacity duration-150 cursor-pointer"
                          >
                            + {sk.canonical_skill} ({sk.posting_count}/{sk.eligible_denominator})
                          </button>
                        ))
                      ) : (
                        <span className="text-[13px] text-[var(--positive-ink)]">
                          All top market skills covered
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              </div>

              {/* Actionable Rewrite Checklist */}
              <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-[var(--ink)]">
                    Evidence-backed rewrite checklist
                  </h3>
                  <button
                    type="button"
                    onClick={() => void copyRewriteChecklist()}
                    className="inline-flex items-center gap-1.5 h-9 rounded-lg px-3 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                  >
                    {copiedChecklist ? (
                      <Check
                        className="w-4 h-4 text-[var(--positive-ink)]"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                    ) : (
                      <Copy
                        className="w-4 h-4 text-[var(--ink-muted)]"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                    )}
                    <span>{copiedChecklist ? "Copied" : "Copy checklist"}</span>
                  </button>
                </div>
                <ol className="list-decimal pl-5 space-y-1.5 text-sm text-[var(--ink-secondary)] leading-6 prose-measure">
                  {result.rewrite_checklist.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ol>
                <p className="text-[13px] text-[var(--ink-muted)]">{result.caveat}</p>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
