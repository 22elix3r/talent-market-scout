"use client";

import { AlertTriangle, ArrowLeftRight, GitCompare, Plus } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type {
  BriefComparisonResponse,
  LiveSampleSummary,
  RunSummaryResponse,
} from "@/lib/api-types";
import { formatShortDate } from "@/lib/format";

interface CompareBriefsProps {
  onStartNewSearch?: () => void;
}

interface ScopedComparison {
  leftId: string;
  leftRev: number;
  rightId: string;
  rightRev: number;
  data: BriefComparisonResponse;
}

function formatModeLabel(rawMode: unknown): string {
  return String(rawMode) === "live_research" ? "Live Research" : "Offline Demo";
}

function isSampleId(id: string): boolean {
  return id.startsWith("sample:");
}

export function CompareBriefs({ onStartNewSearch }: CompareBriefsProps) {
  const [runs, setRuns] = useState<RunSummaryResponse[]>([]);
  const [samples, setSamples] = useState<LiveSampleSummary[]>([]);
  const [initializing, setInitializing] = useState(true);

  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  const [leftRev, setLeftRev] = useState(1);
  const [rightRev, setRightRev] = useState(1);
  const [comparisonState, setComparisonState] = useState<ScopedComparison | null>(null);
  const [selectionChangedNotice, setSelectionChangedNotice] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const requestSeqRef = useRef(0);
  const selectionRef = useRef({ leftId, leftRev, rightId, rightRev });

  useEffect(() => {
    selectionRef.current = { leftId, leftRev, rightId, rightRev };
  }, [leftId, leftRev, rightId, rightRev]);

  const executeCompare = useCallback(
    async (reqLeftId: string, reqLeftRev: number, reqRightId: string, reqRightRev: number) => {
      const reqSeq = ++requestSeqRef.current;
      setLoading(true);
      setError(null);
      setSelectionChangedNotice(false);
      try {
        const comp = await scoutApi.compareBriefs(reqLeftId, reqLeftRev, reqRightId, reqRightRev);
        if (reqSeq !== requestSeqRef.current) return;
        setComparisonState({
          leftId: reqLeftId,
          leftRev: reqLeftRev,
          rightId: reqRightId,
          rightRev: reqRightRev,
          data: comp,
        });
      } catch (err) {
        if (reqSeq !== requestSeqRef.current) return;
        setError(err instanceof ScoutApiError ? err.message : "Comparison failed");
      } finally {
        if (reqSeq === requestSeqRef.current) {
          setLoading(false);
        }
      }
    },
    []
  );

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      scoutApi.listRuns({ limit: 50 }).catch(() => ({ items: [] as RunSummaryResponse[] })),
      scoutApi.listLiveSamples().catch(() => [] as LiveSampleSummary[]),
    ])
      .then(([runsRes, samplesRes]) => {
        if (cancelled) return;
        const eligibleRuns = runsRes.items.filter((r) => r.latest_revision_number);
        setRuns(eligibleRuns);
        setSamples(samplesRes);

        let initialLeft = "";
        let initialLeftRev = 1;
        let initialRight = "";
        let initialRightRev = 1;

        if (eligibleRuns.length >= 2) {
          initialLeft = eligibleRuns[0].run_id;
          initialLeftRev = eligibleRuns[0].latest_revision_number || 1;
          initialRight = eligibleRuns[1].run_id;
          initialRightRev = eligibleRuns[1].latest_revision_number || 1;
        } else if (eligibleRuns.length === 1 && samplesRes.length >= 1) {
          initialLeft = eligibleRuns[0].run_id;
          initialLeftRev = eligibleRuns[0].latest_revision_number || 1;
          initialRight = `sample:${samplesRes[0].sample_id}`;
          initialRightRev = 1;
        } else if (samplesRes.length >= 2) {
          initialLeft = `sample:${samplesRes[0].sample_id}`;
          initialLeftRev = 1;
          initialRight = `sample:${samplesRes[1].sample_id}`;
          initialRightRev = 1;
        }

        if (initialLeft && initialRight) {
          setLeftId(initialLeft);
          setLeftRev(initialLeftRev);
          setRightId(initialRight);
          setRightRev(initialRightRev);
          // Auto-populate when comparing supplied samples or initial pair so Compare is immediately useful
          if (eligibleRuns.length < 2) {
            void executeCompare(initialLeft, initialLeftRev, initialRight, initialRightRev);
          }
        }
      })
      .finally(() => {
        if (!cancelled) setInitializing(false);
      });
    return () => {
      cancelled = true;
    };
  }, [executeCompare]);

  function invalidateComparison() {
    requestSeqRef.current += 1;
    setLoading(false);
    setError(null);
    setComparisonState((prev) => {
      if (prev) {
        setSelectionChangedNotice(true);
      }
      return null;
    });
  }

  function resolveRevForSelection(nextId: string): number {
    if (isSampleId(nextId)) return 1;
    const found = runs.find((r) => r.run_id === nextId);
    return found?.latest_revision_number || 1;
  }

  function handleLeftChange(nextId: string) {
    setLeftId(nextId);
    setLeftRev(resolveRevForSelection(nextId));
    invalidateComparison();
  }

  function handleRightChange(nextId: string) {
    setRightId(nextId);
    setRightRev(resolveRevForSelection(nextId));
    invalidateComparison();
  }

  function handleSwap() {
    if (!leftId && !rightId) return;
    const prevLeft = leftId;
    const prevLeftRev = leftRev;
    setLeftId(rightId);
    setLeftRev(rightRev);
    setRightId(prevLeft);
    setRightRev(prevLeftRev);
    invalidateComparison();
  }

  async function handleCompare(e: React.FormEvent) {
    e.preventDefault();
    if (!leftId || !rightId) return;
    await executeCompare(leftId, leftRev, rightId, rightRev);
  }

  const totalSelectable = runs.length + samples.length;

  // Only show results produced for the exact currently selected pair
  const result =
    comparisonState &&
    comparisonState.leftId === leftId &&
    comparisonState.leftRev === leftRev &&
    comparisonState.rightId === rightId &&
    comparisonState.rightRev === rightRev
      ? comparisonState.data
      : null;

  return (
    <section
      aria-labelledby="compare-heading"
      className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-5 sm:p-7 lg:p-8 space-y-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="prose-measure">
          <h1
            id="compare-heading"
            className="text-2xl font-semibold text-[var(--ink)] tracking-[-0.02em]"
          >
            Compare briefs
          </h1>
          <p className="text-[15px] text-[var(--ink-secondary)] mt-1 leading-6">
            Compare any two completed briefs — including your saved runs and the supplied live
            reference briefs. Numeric deltas are suppressed automatically when currencies, date
            windows, methods, or pay coverage are incompatible.
          </p>
        </div>

        {onStartNewSearch && (
          <button
            type="button"
            onClick={onStartNewSearch}
            className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] px-3.5 text-sm font-medium text-[var(--ink)] transition-colors duration-150 cursor-pointer shrink-0"
          >
            <Plus className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>New search</span>
          </button>
        )}
      </div>

      {!initializing && totalSelectable < 2 ? (
        <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-6 text-center space-y-3">
          <p className="text-base font-medium text-[var(--ink)]">
            Two completed briefs are required for side-by-side comparison
          </p>
          <p className="text-sm text-[var(--ink-secondary)] max-w-lg mx-auto">
            Run two searches across the roles or cities you want to benchmark, then return here to
            compare demand, pay bands, disclosure rates, and shared skills.
          </p>
          {onStartNewSearch && (
            <div className="pt-1">
              <button
                type="button"
                onClick={onStartNewSearch}
                className="inline-flex items-center gap-1.5 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white text-sm font-medium px-4 cursor-pointer"
              >
                <Plus className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                <span>Start a search</span>
              </button>
            </div>
          )}
        </div>
      ) : (
        <form
          onSubmit={handleCompare}
          className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-end"
        >
          <div className="lg:col-span-5">
            <label
              htmlFor="cmp-left"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Baseline brief (Left)
            </label>
            <select
              id="cmp-left"
              value={leftId}
              onChange={(e) => handleLeftChange(e.target.value)}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            >
              <option value="">Select brief…</option>
              {runs.length > 0 && (
                <optgroup label="Your completed runs">
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.title} (v{r.latest_revision_number}) · {formatShortDate(r.created_at_utc)}
                    </option>
                  ))}
                </optgroup>
              )}
              {samples.length > 0 && (
                <optgroup label="Supplied live sample briefs (read-only)">
                  {samples.map((s) => (
                    <option key={`sample:${s.sample_id}`} value={`sample:${s.sample_id}`}>
                      [Sample] {s.effective_role} — {s.normalized_location} (
                      {s.source_name.replace(" Jobs API", "")})
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </div>

          <div className="lg:col-span-5">
            <label
              htmlFor="cmp-right"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Comparison brief (Right)
            </label>
            <select
              id="cmp-right"
              value={rightId}
              onChange={(e) => handleRightChange(e.target.value)}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            >
              <option value="">Select brief…</option>
              {runs.length > 0 && (
                <optgroup label="Your completed runs">
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.title} (v{r.latest_revision_number}) · {formatShortDate(r.created_at_utc)}
                    </option>
                  ))}
                </optgroup>
              )}
              {samples.length > 0 && (
                <optgroup label="Supplied live sample briefs (read-only)">
                  {samples.map((s) => (
                    <option key={`sample:${s.sample_id}`} value={`sample:${s.sample_id}`}>
                      [Sample] {s.effective_role} — {s.normalized_location} (
                      {s.source_name.replace(" Jobs API", "")})
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </div>

          <div className="lg:col-span-2 flex items-center gap-2">
            <button
              type="button"
              onClick={handleSwap}
              disabled={!leftId && !rightId}
              aria-label="Swap left and right briefs"
              title="Swap left and right"
              className="h-10 w-10 shrink-0 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] disabled:opacity-45 flex items-center justify-center text-[var(--ink-secondary)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
            >
              <ArrowLeftRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
            </button>
            <button
              type="submit"
              disabled={!leftId || !rightId || loading}
              className="flex-1 inline-flex items-center justify-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white font-medium text-sm px-4 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
            >
              <GitCompare className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
              <span>{loading ? "Comparing..." : "Compare"}</span>
            </button>
          </div>
        </form>
      )}

      {isSampleId(leftId) && isSampleId(rightId) && samples.length >= 2 && (
        <div className="rounded-xl bg-[var(--canvas)] border border-[var(--hairline)] px-4 py-3 text-sm text-[var(--ink-secondary)] flex flex-wrap items-center justify-between gap-3">
          <span>
            Comparing the two supplied live reference briefs (different sources and currencies). Run
            a search in the same market and source from the Workspace tab to compare direct deltas.
          </span>
          {onStartNewSearch && (
            <button
              type="button"
              onClick={onStartNewSearch}
              className="text-sm font-medium text-[var(--accent)] hover:underline shrink-0 cursor-pointer"
            >
              Run a matching search →
            </button>
          )}
        </div>
      )}

      {selectionChangedNotice && !result && !loading && (
        <div
          role="status"
          className="rounded-xl bg-[var(--canvas)] border border-[var(--hairline)] px-4 py-3 text-sm text-[var(--ink-secondary)]"
        >
          Selection changed — click Compare to load the updated side-by-side results.
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3.5 text-sm text-[var(--danger-ink)]"
        >
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-5 pt-2">
          {result.compatibility_warnings.length > 0 && (
            <div className="rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] p-4 text-sm text-[var(--warn-ink)] space-y-2">
              <div className="flex items-center gap-2 font-semibold text-[var(--ink)]">
                <AlertTriangle
                  className="w-4 h-4 text-[var(--warn-ink)] shrink-0"
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                <span>Comparability guardrails triggered</span>
              </div>
              <ul className="list-disc pl-5 text-[13px] text-[var(--ink-secondary)] space-y-1">
                {result.compatibility_warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Metric Comparison Table */}
          <div className="overflow-x-auto border-t border-b border-[var(--hairline)]">
            <table className="w-full text-left text-sm border-collapse min-w-[680px]">
              <thead className="border-b border-[var(--hairline)] bg-[var(--canvas)]">
                <tr>
                  <th
                    scope="col"
                    className="py-3.5 pr-4 pl-3 align-bottom text-[13px] font-semibold text-[var(--ink-muted)] w-[24%]"
                  >
                    Metric
                  </th>
                  <th
                    scope="col"
                    data-compare-col="left"
                    className="py-3.5 px-4 align-bottom w-[25%]"
                  >
                    <span className="block text-[13px] font-mono-code font-medium text-[var(--accent)]">
                      Left · {isSampleId(leftId) ? "Sample" : `v${result.left_revision}`}
                    </span>
                    <span className="block text-sm font-semibold text-[var(--ink)] mt-0.5 leading-snug">
                      {String(result.left_summary.role)} — {String(result.left_summary.location)}
                    </span>
                    <span className="block text-[13px] font-mono-code font-normal text-[var(--ink-secondary)] tabular-nums mt-1">
                      {String(result.left_summary.window_days)}d ·{" "}
                      {String(result.left_summary.currency)} · N=
                      {String(result.left_summary.relevant_count)}
                    </span>
                    <span className="block text-[13px] font-normal text-[var(--ink-muted)] mt-0.5">
                      {formatModeLabel(result.left_summary.mode)} ·{" "}
                      {String(result.left_summary.source)}
                    </span>
                  </th>
                  <th
                    scope="col"
                    data-compare-col="right"
                    className="py-3.5 px-4 align-bottom w-[25%]"
                  >
                    <span className="block text-[13px] font-mono-code font-medium text-[var(--accent)]">
                      Right · {isSampleId(rightId) ? "Sample" : `v${result.right_revision}`}
                    </span>
                    <span className="block text-sm font-semibold text-[var(--ink)] mt-0.5 leading-snug">
                      {String(result.right_summary.role)} — {String(result.right_summary.location)}
                    </span>
                    <span className="block text-[13px] font-mono-code font-normal text-[var(--ink-secondary)] tabular-nums mt-1">
                      {String(result.right_summary.window_days)}d ·{" "}
                      {String(result.right_summary.currency)} · N=
                      {String(result.right_summary.relevant_count)}
                    </span>
                    <span className="block text-[13px] font-normal text-[var(--ink-muted)] mt-0.5">
                      {formatModeLabel(result.right_summary.mode)} ·{" "}
                      {String(result.right_summary.source)}
                    </span>
                  </th>
                  <th
                    scope="col"
                    className="py-3.5 pl-4 pr-3 align-bottom text-[13px] font-semibold text-[var(--ink-muted)] w-[26%]"
                  >
                    Observed delta
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--hairline)] tabular-nums">
                {result.metrics.map((m) => (
                  <tr key={m.metric_name}>
                    <td className="py-3.5 pr-4 pl-3 align-top font-medium text-[var(--ink)]">
                      {m.metric_name}
                    </td>
                    <td className="py-3.5 px-4 align-top font-mono-code text-sm text-[var(--ink-secondary)]">
                      {m.left_display}
                    </td>
                    <td className="py-3.5 px-4 align-top font-mono-code text-sm text-[var(--ink-secondary)]">
                      {m.right_display}
                    </td>
                    <td className="py-3.5 pl-4 pr-3 align-top">
                      {m.comparable && m.delta_display ? (
                        <span className="font-mono-code text-sm font-semibold text-[var(--accent)]">
                          {m.delta_display}
                        </span>
                      ) : (
                        <div className="space-y-0.5 text-[13px]">
                          <span className="block font-medium text-[var(--ink-secondary)]">
                            Suppressed
                          </span>
                          {m.suppression_reason && (
                            <span className="block text-[var(--ink-muted)] leading-5">
                              {m.suppression_reason}
                            </span>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {result.shared_skills && result.shared_skills.length > 0 && (
            <div className="space-y-2.5">
              <h2 className="text-sm font-semibold text-[var(--ink)]">
                Shared skills across both samples
              </h2>
              <div className="flex flex-wrap gap-2">
                {result.shared_skills.map((s, idx) => (
                  <span
                    key={`${String(s.skill || idx)}`}
                    className="rounded-lg border border-[var(--hairline)] bg-[var(--canvas)] px-3 py-1.5 text-[13px] text-[var(--ink)] tabular-nums"
                  >
                    <span className="font-medium">{String(s.skill || "")}</span>
                    {s.left_denominator !== undefined && s.right_denominator !== undefined && (
                      <span className="font-mono-code text-[var(--ink-muted)] ml-1.5">
                        {String(s.left_count ?? 0)}/{String(s.left_denominator)} vs{" "}
                        {String(s.right_count ?? 0)}/{String(s.right_denominator)}
                      </span>
                    )}
                  </span>
                ))}
              </div>
            </div>
          )}

          <p className="text-[13px] text-[var(--ink-muted)] leading-relaxed">{result.caveat}</p>
        </div>
      )}
    </section>
  );
}
