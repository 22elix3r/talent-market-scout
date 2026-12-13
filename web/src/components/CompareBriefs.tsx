"use client";

import { AlertTriangle, GitCompare } from "lucide-react";
import { useEffect, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { BriefComparisonResponse, RunSummaryResponse } from "@/lib/api-types";
import { formatShortDate } from "@/lib/format";

export function CompareBriefs() {
  const [runs, setRuns] = useState<RunSummaryResponse[]>([]);
  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  const [leftRev, setLeftRev] = useState(1);
  const [rightRev, setRightRev] = useState(1);
  const [result, setResult] = useState<BriefComparisonResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    scoutApi
      .listRuns({ limit: 50 })
      .then((res) => {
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
  }, []);

  async function handleCompare(e: React.FormEvent) {
    e.preventDefault();
    if (!leftId || !rightId) return;
    setLoading(true);
    setError(null);
    try {
      const comp = await scoutApi.compareBriefs(leftId, leftRev, rightId, rightRev);
      setResult(comp);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Comparison failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section
      aria-labelledby="compare-heading"
      className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 sm:p-8 space-y-6"
    >
      <div>
        <h1 id="compare-heading" className="text-2xl font-bold text-[#0F1D3A]">
          Compare saved briefs
        </h1>
        <p className="text-sm text-slate-600 mt-0.5">
          Compare two saved brief revisions side by side. Deltas are automatically suppressed when
          currencies, date windows, methods or minimum pay coverage are incompatible.
        </p>
      </div>

      <form onSubmit={handleCompare} className="grid grid-cols-1 md:grid-cols-5 gap-3 items-end">
        <div className="md:col-span-2">
          <label htmlFor="cmp-left" className="block text-xs font-semibold text-slate-700 mb-1">
            Baseline brief (Left)
          </label>
          <select
            id="cmp-left"
            value={leftId}
            onChange={(e) => {
              setLeftId(e.target.value);
              const found = runs.find((r) => r.run_id === e.target.value);
              setLeftRev(found?.latest_revision_number || 1);
            }}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#0F1D3A]"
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
          <label htmlFor="cmp-right" className="block text-xs font-semibold text-slate-700 mb-1">
            Comparison brief (Right)
          </label>
          <select
            id="cmp-right"
            value={rightId}
            onChange={(e) => {
              setRightId(e.target.value);
              const found = runs.find((r) => r.run_id === e.target.value);
              setRightRev(found?.latest_revision_number || 1);
            }}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#0F1D3A]"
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
          className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-50 text-white font-semibold text-sm px-4 py-2 cursor-pointer"
        >
          <GitCompare className="w-4 h-4" aria-hidden="true" />
          <span>{loading ? "Comparing..." : "Compare"}</span>
        </button>
      </form>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm text-rose-900">
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-5">
          {/* Show filters, source and sample sizes FIRST */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            {[
              { label: `Left · Rev v${result.left_revision}`, data: result.left_summary },
              { label: `Right · Rev v${result.right_revision}`, data: result.right_summary },
            ].map((side) => (
              <div key={side.label} className="rounded-lg border border-slate-200 bg-slate-50 p-4 space-y-1">
                <span className="font-bold text-[#3730A3]">{side.label}</span>
                <p className="text-sm font-bold text-[#0F1D3A]">
                  {String(side.data.role)} — {String(side.data.location)}
                </p>
                <p className="text-slate-600">
                  Source: {String(side.data.source)} · Mode: {String(side.data.mode)} · Window:{" "}
                  {String(side.data.window_days)}d · Currency: {String(side.data.currency)} · N=
                  {String(side.data.relevant_count)}
                </p>
              </div>
            ))}
          </div>

          {result.compatibility_warnings.length > 0 && (
            <div className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-xs text-amber-950 space-y-1">
              <div className="flex items-center gap-1.5 font-semibold">
                <AlertTriangle className="w-4 h-4 text-amber-700" aria-hidden="true" />
                <span>Comparability guardrails triggered</span>
              </div>
              <ul className="list-disc pl-5">
                {result.compatibility_warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Metric Comparison Table */}
          <div className="overflow-x-auto border border-slate-200 rounded-xl">
            <table className="w-full text-left text-sm border-collapse">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-600">
                <tr>
                  <th className="py-2.5 px-4">Metric</th>
                  <th className="py-2.5 px-4">Left</th>
                  <th className="py-2.5 px-4">Right</th>
                  <th className="py-2.5 px-4">Observed delta</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 tabular-nums">
                {result.metrics.map((m) => (
                  <tr key={m.metric_name}>
                    <td className="py-3 px-4 font-semibold text-[#0F1D3A]">{m.metric_name}</td>
                    <td className="py-3 px-4">{m.left_display}</td>
                    <td className="py-3 px-4">{m.right_display}</td>
                    <td className="py-3 px-4">
                      {m.comparable && m.delta_display ? (
                        <span className="font-semibold text-[#3730A3]">{m.delta_display}</span>
                      ) : (
                        <span className="text-xs text-slate-500">
                          Suppressed — {m.suppression_reason}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <p className="text-xs text-slate-600 italic">{result.caveat}</p>
        </div>
      )}
    </section>
  );
}
