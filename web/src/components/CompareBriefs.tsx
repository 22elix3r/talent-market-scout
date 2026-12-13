"use client";

import { AlertTriangle, GitCompare } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { BriefComparisonResponse, RunSummaryResponse } from "@/lib/api-types";
import { formatShortDate } from "@/lib/format";

interface ScopedComparison {
  leftId: string;
  leftRev: number;
  rightId: string;
  rightRev: number;
  data: BriefComparisonResponse;
}

export function CompareBriefs() {
  const [runs, setRuns] = useState<RunSummaryResponse[]>([]);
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

  useEffect(() => {
    let cancelled = false;
    scoutApi
      .listRuns({ limit: 50 })
      .then((res) => {
        if (cancelled) return;
        const eligible = res.items.filter((r) => r.latest_revision_number);
        setRuns(eligible);
        if (eligible.length >= 2) {
          setLeftId(eligible[0].run_id);
          setLeftRev(eligible[0].latest_revision_number || 1);
          setRightId(eligible[1].run_id);
          setRightRev(eligible[1].latest_revision_number || 1);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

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

  function handleLeftChange(nextId: string) {
    const found = runs.find((r) => r.run_id === nextId);
    const nextRev = found?.latest_revision_number || 1;
    setLeftId(nextId);
    setLeftRev(nextRev);
    invalidateComparison();
  }

  function handleRightChange(nextId: string) {
    const found = runs.find((r) => r.run_id === nextId);
    const nextRev = found?.latest_revision_number || 1;
    setRightId(nextId);
    setRightRev(nextRev);
    invalidateComparison();
  }

  async function handleCompare(e: React.FormEvent) {
    e.preventDefault();
    if (!leftId || !rightId) return;
    const reqSeq = ++requestSeqRef.current;
    const reqLeftId = leftId;
    const reqLeftRev = leftRev;
    const reqRightId = rightId;
    const reqRightRev = rightRev;

    setLoading(true);
    setError(null);
    setSelectionChangedNotice(false);
    try {
      const comp = await scoutApi.compareBriefs(reqLeftId, reqLeftRev, reqRightId, reqRightRev);
      const current = selectionRef.current;
      if (
        reqSeq !== requestSeqRef.current ||
        current.leftId !== reqLeftId ||
        current.leftRev !== reqLeftRev ||
        current.rightId !== reqRightId ||
        current.rightRev !== reqRightRev
      ) {
        return;
      }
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
  }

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
      className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 space-y-6"
    >
      <div>
        <h1
          id="compare-heading"
          className="text-2xl font-medium text-[var(--ink)] tracking-[-0.02em]"
        >
          Compare saved briefs
        </h1>
        <p className="text-sm text-[var(--ink-secondary)] mt-1">
          Compare two saved brief revisions side by side. Deltas are suppressed automatically when
          currencies, date windows, methods, or minimum pay coverage are incompatible.
        </p>
      </div>

      <form onSubmit={handleCompare} className="grid grid-cols-1 md:grid-cols-5 gap-3 items-end">
        <div className="md:col-span-2">
          <label
            htmlFor="cmp-left"
            className="block text-xs font-medium text-[var(--ink-secondary)] mb-2"
          >
            Baseline brief (Left)
          </label>
          <select
            id="cmp-left"
            value={leftId}
            onChange={(e) => handleLeftChange(e.target.value)}
            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
          >
            <option value="">Select brief…</option>
            {runs.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {r.title} (v{r.latest_revision_number}) · {formatShortDate(r.created_at_utc)}
              </option>
            ))}
          </select>
        </div>

        <div className="md:col-span-2">
          <label
            htmlFor="cmp-right"
            className="block text-xs font-medium text-[var(--ink-secondary)] mb-2"
          >
            Comparison brief (Right)
          </label>
          <select
            id="cmp-right"
            value={rightId}
            onChange={(e) => handleRightChange(e.target.value)}
            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
          >
            <option value="">Select brief…</option>
            {runs.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {r.title} (v{r.latest_revision_number}) · {formatShortDate(r.created_at_utc)}
              </option>
            ))}
          </select>
        </div>

        <button
          type="submit"
          disabled={!leftId || !rightId || loading}
          className="inline-flex items-center justify-center gap-2 h-9 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white font-medium text-sm px-4 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
        >
          <GitCompare className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
          <span>{loading ? "Comparing..." : "Compare"}</span>
        </button>
      </form>

      {selectionChangedNotice && !result && !loading && (
        <div
          role="status"
          className="rounded-xl bg-[var(--canvas)] border border-[var(--hairline)] px-4 py-3 text-xs text-[var(--ink-secondary)]"
        >
          Selection changed — click Compare to load the updated side-by-side results.
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3 text-sm text-[var(--danger-ink)]"
        >
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-6 pt-2">
          {/* Show filters, source and sample sizes first */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            {[
              { label: `Left · Rev v${result.left_revision}`, data: result.left_summary },
              { label: `Right · Rev v${result.right_revision}`, data: result.right_summary },
            ].map((side) => (
              <div key={side.label} className="rounded-xl bg-[var(--canvas)] p-4 space-y-1">
                <span className="font-mono-code font-medium text-[var(--accent)]">
                  {side.label}
                </span>
                <p className="text-sm font-medium text-[var(--ink)]">
                  {String(side.data.role)} — {String(side.data.location)}
                </p>
                <p className="text-[var(--ink-secondary)] tabular-nums">
                  {String(side.data.source)} · {String(side.data.mode)} ·{" "}
                  {String(side.data.window_days)}d · {String(side.data.currency)} · N=
                  {String(side.data.relevant_count)}
                </p>
              </div>
            ))}
          </div>

          {result.compatibility_warnings.length > 0 && (
            <div className="rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] p-4 text-xs text-[var(--warn-ink)] space-y-1.5">
              <div className="flex items-center gap-2 font-medium text-[var(--ink)]">
                <AlertTriangle className="w-4 h-4 text-[var(--warn-ink)]" strokeWidth={1.5} aria-hidden="true" />
                <span>Comparability guardrails triggered</span>
              </div>
              <ul className="list-disc pl-5 text-[var(--ink-secondary)] space-y-1">
                {result.compatibility_warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Metric Comparison Table */}
          <div className="overflow-x-auto border-t border-b border-[var(--hairline)]">
            <table className="w-full text-left text-sm border-collapse">
              <thead className="border-b border-[var(--hairline)] text-xs text-[var(--ink-muted)]">
                <tr>
                  <th className="py-3 pr-4 font-medium">Metric</th>
                  <th className="py-3 px-4 font-medium">Left</th>
                  <th className="py-3 px-4 font-medium">Right</th>
                  <th className="py-3 pl-4 font-medium">Observed delta</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--hairline)] tabular-nums">
                {result.metrics.map((m) => (
                  <tr key={m.metric_name}>
                    <td className="py-3 pr-4 font-medium text-[var(--ink)]">{m.metric_name}</td>
                    <td className="py-3 px-4 font-mono-code text-xs text-[var(--ink-secondary)]">
                      {m.left_display}
                    </td>
                    <td className="py-3 px-4 font-mono-code text-xs text-[var(--ink-secondary)]">
                      {m.right_display}
                    </td>
                    <td className="py-3 pl-4">
                      {m.comparable && m.delta_display ? (
                        <span className="font-mono-code text-xs font-medium text-[var(--accent)]">
                          {m.delta_display}
                        </span>
                      ) : (
                        <span className="text-xs text-[var(--ink-muted)]">
                          Suppressed — {m.suppression_reason}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {result.shared_skills && result.shared_skills.length > 0 && (
            <div className="space-y-2">
              <h2 className="text-xs font-medium text-[var(--ink-muted)]">Shared skills</h2>
              <div className="flex flex-wrap gap-2">
                {result.shared_skills.map((s, idx) => (
                  <span
                    key={`${String(s.skill || idx)}`}
                    className="rounded-md bg-[var(--surface-subtle)] px-2.5 py-1 text-xs text-[var(--ink)] tabular-nums"
                  >
                    {String(s.skill || "")}
                  </span>
                ))}
              </div>
            </div>
          )}

          <p className="text-xs text-[var(--ink-muted)]">{result.caveat}</p>
        </div>
      )}
    </section>
  );
}
