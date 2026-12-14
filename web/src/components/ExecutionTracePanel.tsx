"use client";

import {
  AlertTriangle,
  Check,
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
  sampleId?: string | null;
}

export function ExecutionTracePanel({
  runId,
  revisionNumber,
  brief,
  sampleId = null,
}: ExecutionTracePanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [integrity, setIntegrity] = useState<IntegrityCheckResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    setIntegrity(null);
    const req = sampleId
      ? scoutApi.verifyLiveSampleIntegrity(sampleId)
      : scoutApi.verifyIntegrity(runId, revisionNumber);
    req
      .then((res) => {
        if (!cancelled) setIntegrity(res);
      })
      .catch(() => {
        if (!cancelled) setIntegrity(null);
      });
    return () => {
      cancelled = true;
    };
  }, [runId, revisionNumber, sampleId]);

  const rn = brief.run_notes;
  const trace = rn.execution_trace || [];
  const attempts = (rn.search_attempts || []) as Array<Record<string, unknown>>;
  const quota = (rn.provider_quota_telemetry ?? null) as Record<string, unknown> | null;

  return (
    <section
      aria-labelledby="trace-integrity-heading"
      className="pt-6 border-t border-[var(--hairline)] space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2
            id="trace-integrity-heading"
            className="text-base font-semibold text-[var(--ink)] inline-flex items-center gap-2"
          >
            <GitBranch
              className="w-4 h-4 text-[var(--ink-muted)]"
              strokeWidth={1.5}
              aria-hidden="true"
            />
            <span>Execution trace &amp; integrity audit</span>
          </h2>

          {integrity && (
            <span
              className={`inline-flex items-center gap-1.5 text-[13px] font-medium ${
                integrity.passed ? "text-[var(--positive-ink)]" : "text-[var(--danger-ink)]"
              }`}
            >
              {integrity.passed ? (
                <ShieldCheck className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <AlertTriangle className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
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
          className="no-print inline-flex items-center gap-1.5 h-9 rounded-lg px-3 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
        >
          <span>{expanded ? "Hide trace inspector" : "Inspect execution trace & tool calls"}</span>
          {expanded ? (
            <ChevronUp className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <ChevronDown className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
          )}
        </button>
      </div>

      {expanded && (
        <div className="space-y-4 rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-5 text-[13px]">
          {/* Independent Pre-Export Integrity Checks */}
          {integrity && (
            <div className="space-y-2">
              <p className="font-semibold text-[var(--ink)]">
                Pre-export independent verification checks
              </p>
              <div className="flex flex-wrap gap-2">
                {integrity.checks_run.map((chk) => (
                  <span
                    key={chk}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[var(--hairline)] bg-[var(--surface)] px-2.5 py-1 font-mono-code text-[13px] text-[var(--ink-secondary)]"
                  >
                    <Check
                      className="w-3.5 h-3.5 text-[var(--positive-ink)] shrink-0"
                      strokeWidth={1.5}
                      aria-hidden="true"
                    />
                    <span>{chk}</span>
                  </span>
                ))}
              </div>
              {integrity.discrepancies && integrity.discrepancies.length > 0 && (
                <ul className="list-disc pl-5 text-[var(--danger-ink)] space-y-1">
                  {integrity.discrepancies.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {/* Graph Node Traversal Sequence */}
          <div className="pt-4 border-t border-[var(--hairline)] space-y-2">
            <p className="font-semibold text-[var(--ink)]">
              Workflow execution path ({trace.length} steps)
            </p>
            {trace.length > 0 ? (
              <ol className="flex flex-wrap items-center gap-2">
                {trace.map((node, idx) => (
                  <li key={`${node}-${idx}`} className="inline-flex items-center gap-2">
                    <span className="rounded-md border border-[var(--hairline)] bg-[var(--surface)] px-2.5 py-1 font-mono-code text-[13px] text-[var(--ink)]">
                      {idx + 1}. {node}
                    </span>
                    {idx < trace.length - 1 && (
                      <span className="text-[var(--ink-muted)]" aria-hidden="true">
                        →
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="text-[var(--ink-muted)]">
                Execution trace not recorded on this legacy revision.
              </p>
            )}
          </div>

          {/* Validated Tool Call Log */}
          <div className="pt-4 border-t border-[var(--hairline)] space-y-2">
            <p className="font-semibold text-[var(--ink)]">
              Server-validated <code className="font-mono-code">search_jobs</code> tool calls (
              {attempts.length})
            </p>
            {attempts.length > 0 ? (
              <div className="overflow-x-auto rounded-lg bg-[var(--surface)] border border-[var(--hairline)]">
                <table className="w-full text-left border-collapse text-[13px] tabular-nums">
                  <thead>
                    <tr className="border-b border-[var(--hairline)] text-[var(--ink-muted)]">
                      <th className="py-2.5 px-3 font-medium">Round</th>
                      <th className="py-2.5 px-3 font-medium">Provider</th>
                      <th className="py-2.5 px-3 font-medium">Query</th>
                      <th className="py-2.5 px-3 font-medium">Market / Location</th>
                      <th className="py-2.5 px-3 font-medium">Window</th>
                      <th className="py-2.5 px-3 font-medium">Page</th>
                      <th className="py-2.5 px-3 font-medium">Raw / New / Dup</th>
                      <th className="py-2.5 px-3 font-medium">Status</th>
                      <th className="py-2.5 px-3 font-medium text-right">Latency</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--hairline)]">
                    {attempts.map((a, idx) => (
                      <tr key={`${String(a.call_id || idx)}-${idx}`}>
                        <td className="py-2.5 px-3 font-mono-code text-[var(--ink-secondary)]">
                          R{String(a.round_index ?? 0)}
                        </td>
                        <td className="py-2.5 px-3 font-mono-code text-[var(--ink-secondary)]">
                          {String(a.provider || brief.metadata.provider_id || "—")}
                        </td>
                        <td className="py-2.5 px-3 font-medium text-[var(--ink)]">
                          {String(a.query ?? "")}
                        </td>
                        <td className="py-2.5 px-3 text-[var(--ink-secondary)]">
                          {String(a.country ?? "").toUpperCase()} · {String(a.location ?? "")}
                        </td>
                        <td className="py-2.5 px-3 font-mono-code text-[var(--ink-secondary)]">
                          {String(a.max_days_old ?? 30)}d
                        </td>
                        <td className="py-2.5 px-3 font-mono-code text-[var(--ink-secondary)]">
                          p{String(a.page ?? 1)}
                          {a.cursor_used ? " (cursor)" : ""}
                        </td>
                        <td className="py-2.5 px-3 font-mono-code text-[var(--ink-secondary)]">
                          {String(a.raw_count ?? 0)} / {String(a.new_unique_count ?? 0)} /{" "}
                          {String(a.duplicate_count ?? 0)}
                        </td>
                        <td className="py-2.5 px-3 font-mono-code text-[var(--ink-secondary)]">
                          {String(a.status ?? "ok")}
                        </td>
                        <td className="py-2.5 px-3 font-mono-code text-right text-[var(--ink)]">
                          {String(a.latency_ms ?? 0)} ms
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-[var(--ink-muted)]">No search tool calls recorded for this run.</p>
            )}
            {quota && Object.keys(quota).length > 0 && (
              <div className="rounded-lg bg-[var(--surface)] border border-[var(--hairline)] px-3.5 py-2.5 text-[13px] text-[var(--ink-secondary)] flex flex-wrap gap-x-4 gap-y-1 tabular-nums">
                <span className="font-medium text-[var(--ink)]">Provider quota telemetry:</span>
                {quota.records_remaining !== undefined && (
                  <span className="font-mono-code">
                    records {String(quota.records_remaining)}
                    {quota.records_limit !== undefined ? `/${String(quota.records_limit)}` : ""} rem
                    {quota.records_window ? ` (${String(quota.records_window)})` : ""}
                  </span>
                )}
                {quota.requests_remaining !== undefined && (
                  <span className="font-mono-code">
                    requests {String(quota.requests_remaining)}
                    {quota.requests_limit !== undefined ? `/${String(quota.requests_limit)}` : ""}{" "}
                    rem
                  </span>
                )}
                {quota.rate_limit_remaining !== undefined && (
                  <span className="font-mono-code">
                    rate-limit {String(quota.rate_limit_remaining)} rem
                  </span>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
