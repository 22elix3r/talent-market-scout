"use client";

import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  GitBranch,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useState } from "react";
import { scoutApi } from "@/lib/api-client";
import type { IntegrityCheckResult, MarketBrief } from "@/lib/api-types";

interface ExecutionTracePanelProps {
  runId: string;
  revisionNumber: number;
  brief: MarketBrief;
}

export function ExecutionTracePanel({
  runId,
  revisionNumber,
  brief,
}: ExecutionTracePanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [integrity, setIntegrity] = useState<IntegrityCheckResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    scoutApi
      .verifyIntegrity(runId, revisionNumber)
      .then((res) => {
        if (!cancelled) setIntegrity(res);
      })
      .catch(() => {
        if (!cancelled) setIntegrity(null);
      });
    return () => {
      cancelled = true;
    };
  }, [runId, revisionNumber]);

  const rn = brief.run_notes;
  const trace = rn.execution_trace || [];
  const attempts = (rn.search_attempts || []) as Array<Record<string, unknown>>;

  return (
    <section
      aria-labelledby="trace-integrity-heading"
      className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 id="trace-integrity-heading" className="text-sm font-bold text-[#0F1D3A] flex items-center gap-1.5">
            <GitBranch className="w-4 h-4 text-[#3730A3]" aria-hidden="true" />
            <span>Execution trace &amp; integrity audit</span>
          </h2>

          {integrity && (
            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                integrity.passed
                  ? "bg-emerald-50 text-emerald-900 border-emerald-300"
                  : "bg-rose-50 text-rose-900 border-rose-300"
              }`}
            >
              {integrity.passed ? (
                <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
              ) : (
                <AlertTriangle className="w-3.5 h-3.5" aria-hidden="true" />
              )}
              <span>
                {integrity.passed
                  ? `Verified: 100% evidence reconciled (${integrity.checks_run.length}/${integrity.checks_run.length} checks)`
                  : `Integrity alert (${integrity.discrepancies?.length || 0} issue(s))`}
              </span>
            </span>
          )}
        </div>

        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
          className="no-print inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 px-3 py-1 text-xs font-semibold text-[#0F1D3A] cursor-pointer"
        >
          <span>{expanded ? "Hide trace inspector" : "Inspect LangGraph trace & tool calls"}</span>
          {expanded ? (
            <ChevronUp className="w-3.5 h-3.5" aria-hidden="true" />
          ) : (
            <ChevronDown className="w-3.5 h-3.5" aria-hidden="true" />
          )}
        </button>
      </div>

      {expanded && (
        <div className="space-y-4 pt-3 border-t border-slate-200 text-xs">
          {/* Independent Pre-Export Integrity Checks */}
          {integrity && (
            <div className="rounded-lg border border-slate-200 bg-white p-3 space-y-2">
              <p className="font-semibold text-[#0F1D3A]">
                Pre-export independent verification checks
              </p>
              <div className="flex flex-wrap gap-1.5">
                {integrity.checks_run.map((chk) => (
                  <span
                    key={chk}
                    className="rounded-md bg-emerald-50 border border-emerald-200 px-2 py-0.5 font-mono-code text-[11px] text-emerald-900"
                  >
                    ✓ {chk}
                  </span>
                ))}
              </div>
              {integrity.discrepancies && integrity.discrepancies.length > 0 && (
                <ul className="list-disc pl-4 text-rose-800 space-y-0.5">
                  {integrity.discrepancies.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {/* LangGraph Node Traversal Sequence */}
          <div className="rounded-lg border border-slate-200 bg-white p-3 space-y-2">
            <p className="font-semibold text-[#0F1D3A]">
              LangGraph node execution path ({trace.length} steps)
            </p>
            {trace.length > 0 ? (
              <ol className="flex flex-wrap items-center gap-1.5">
                {trace.map((node, idx) => (
                  <li key={`${node}-${idx}`} className="inline-flex items-center gap-1.5">
                    <span className="rounded-md border border-indigo-200 bg-indigo-50/70 px-2 py-0.5 font-mono-code text-[11px] font-medium text-[#0F1D3A]">
                      {idx + 1}. {node}
                    </span>
                    {idx < trace.length - 1 && (
                      <span className="text-slate-400" aria-hidden="true">
                        →
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="text-slate-500">Execution trace not recorded on this legacy revision.</p>
            )}
          </div>

          {/* Validated Tool Call Log */}
          <div className="rounded-lg border border-slate-200 bg-white p-3 space-y-2">
            <p className="font-semibold text-[#0F1D3A]">
              Server-validated <code className="font-mono-code">search_jobs</code> tool calls (
              {attempts.length})
            </p>
            {attempts.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-[11px] tabular-nums">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500">
                      <th className="py-1.5 pr-3">Round</th>
                      <th className="py-1.5 pr-3">Query</th>
                      <th className="py-1.5 pr-3">Market / Location</th>
                      <th className="py-1.5 pr-3">Window</th>
                      <th className="py-1.5 pr-3">Page</th>
                      <th className="py-1.5 pr-3">Raw / New / Dup</th>
                      <th className="py-1.5 pr-3">Status</th>
                      <th className="py-1.5 text-right">Latency</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {attempts.map((a, idx) => (
                      <tr key={`${String(a.call_id || idx)}-${idx}`}>
                        <td className="py-1.5 pr-3 font-medium">R{String(a.round_index ?? 0)}</td>
                        <td className="py-1.5 pr-3 font-semibold text-[#0F1D3A]">
                          {String(a.query ?? "")}
                        </td>
                        <td className="py-1.5 pr-3">
                          {String(a.country ?? "").toUpperCase()} · {String(a.location ?? "")}
                        </td>
                        <td className="py-1.5 pr-3">{String(a.max_days_old ?? 30)}d</td>
                        <td className="py-1.5 pr-3">p{String(a.page ?? 1)}</td>
                        <td className="py-1.5 pr-3">
                          {String(a.raw_count ?? 0)} / {String(a.new_unique_count ?? 0)} /{" "}
                          {String(a.duplicate_count ?? 0)}
                        </td>
                        <td className="py-1.5 pr-3">
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono-code">
                            {String(a.status ?? "ok")}
                          </span>
                        </td>
                        <td className="py-1.5 text-right">{String(a.latency_ms ?? 0)} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-slate-500">No search tool calls recorded for this run.</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
