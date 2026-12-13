"use client";

import { Download, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { DiagnosticsResponse } from "@/lib/api-types";
import { formatDateTime } from "@/lib/format";

export function DiagnosticsPanel() {
  const [diag, setDiag] = useState<DiagnosticsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await scoutApi.getDiagnostics();
      setDiag(res);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to load diagnostics");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section
      aria-labelledby="diag-heading"
      className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 space-y-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1
            id="diag-heading"
            className="text-2xl font-medium text-[var(--ink)] tracking-[-0.02em]"
          >
            Local workstation diagnostics
          </h1>
          <p className="text-sm text-[var(--ink-secondary)] mt-1">
            Sanitized health, worker liveness, queue age, stage latencies, and versioned token
            accounting. Never displays secrets or makes paid calls.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors duration-150 cursor-pointer"
          >
            <RefreshCw className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Refresh</span>
          </button>
          <a
            href="/api/v1/diagnostics/bundle"
            download
            className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white px-3.5 text-xs font-medium transition-colors duration-150"
          >
            <Download className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
            <span>Download redacted bundle</span>
          </a>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3 text-sm text-[var(--danger-ink)]"
        >
          {error}
        </div>
      )}

      {diag && (
        <>
          {/* Joveo-style Connected 4-Column Health Overview Strip */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--hairline)] border-t border-b border-[var(--hairline)] tabular-nums">
            <div className="py-4 sm:pr-5">
              <span className="block text-xs text-[var(--ink-muted)]">
                PostgreSQL &amp; migrations
              </span>
              <p className="mt-2 flex items-center gap-2 text-xl font-medium text-[var(--ink)]">
                <span
                  className={`w-2 h-2 rounded-full ${
                    diag.database_ready ? "bg-[var(--positive-ink)]" : "bg-[var(--danger-ink)]"
                  }`}
                  aria-hidden="true"
                />
                <span>{diag.database_ready ? "Ready" : "Unavailable"}</span>
              </p>
              <span className="mt-1.5 block text-xs font-mono-code text-[var(--ink-muted)]">
                {diag.migration_head}
              </span>
            </div>

            <div className="py-4 sm:px-5">
              <span className="block text-xs text-[var(--ink-muted)]">LangGraph worker</span>
              <p className="mt-2 flex items-center gap-2 text-xl font-medium text-[var(--ink)]">
                <span
                  className={`w-2 h-2 rounded-full ${
                    diag.worker_alive ? "bg-[var(--positive-ink)]" : "bg-[var(--warn-ink)]"
                  }`}
                  aria-hidden="true"
                />
                <span>{diag.worker_alive ? "Healthy" : "Idle / Offline"}</span>
              </p>
              <span className="mt-1.5 block text-xs text-[var(--ink-muted)]">
                Active {diag.worker_active_jobs} · {formatDateTime(diag.worker_last_heartbeat_utc)}
              </span>
            </div>

            <div className="py-4 sm:px-5">
              <span className="block text-xs text-[var(--ink-muted)]">Durable queue</span>
              <p className="mt-2 text-xl font-medium text-[var(--ink)]">
                {diag.queue_depth} queued
              </p>
              <span className="mt-1.5 block text-xs text-[var(--ink-muted)]">
                Oldest{" "}
                {diag.oldest_queued_seconds !== null && diag.oldest_queued_seconds !== undefined
                  ? `${diag.oldest_queued_seconds}s`
                  : "None"}
              </span>
            </div>

            <div className="py-4 sm:pl-5">
              <span className="block text-xs text-[var(--ink-muted)]">Local disk free</span>
              <p className="mt-2 text-xl font-medium text-[var(--ink)]">
                {(diag.free_disk_mb / 1024).toFixed(1)} GB
              </p>
              <span className="mt-1.5 block text-xs text-[var(--ink-muted)]">
                {diag.total_runs} runs ({diag.active_runs} active)
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-8 text-xs">
            <div className="space-y-3">
              <h2 className="font-medium text-sm text-[var(--ink)]">
                Average latency by stage (ms)
              </h2>
              {Object.keys(diag.stage_latency_ms_avg).length > 0 ? (
                <dl className="divide-y divide-[var(--hairline)] border-t border-b border-[var(--hairline)] tabular-nums">
                  {Object.entries(diag.stage_latency_ms_avg).map(([stage, ms]) => (
                    <div key={stage} className="py-2.5 flex justify-between gap-4">
                      <dt className="font-mono-code text-[var(--ink-secondary)]">{stage}</dt>
                      <dd className="font-mono-code font-medium text-[var(--ink)]">{ms} ms</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="text-[var(--ink-muted)]">No stage timings recorded yet.</p>
              )}
            </div>

            <div className="space-y-3 tabular-nums">
              <h2 className="font-medium text-sm text-[var(--ink)]">Usage &amp; quality counters</h2>
              <dl className="divide-y divide-[var(--hairline)] border-t border-b border-[var(--hairline)]">
                <div className="py-2.5 flex justify-between gap-4">
                  <dt className="text-[var(--ink-secondary)]">Provider search calls</dt>
                  <dd className="font-mono-code font-medium text-[var(--ink)]">
                    {String(diag.usage_summary.provider_calls ?? 0)}
                  </dd>
                </div>
                <div className="py-2.5 flex justify-between gap-4">
                  <dt className="text-[var(--ink-secondary)]">Model calls</dt>
                  <dd className="font-mono-code font-medium text-[var(--ink)]">
                    {String(diag.usage_summary.model_calls ?? 0)}
                  </dd>
                </div>
                <div className="py-2.5 flex justify-between gap-4">
                  <dt className="text-[var(--ink-secondary)]">Tokens (in / out)</dt>
                  <dd className="font-mono-code font-medium text-[var(--ink)]">
                    {String(diag.usage_summary.input_tokens ?? 0)} /{" "}
                    {String(diag.usage_summary.output_tokens ?? 0)}
                  </dd>
                </div>
                <div className="py-2.5 flex justify-between gap-4">
                  <dt className="text-[var(--ink-secondary)]">
                    Estimated spend ({String(diag.pricing_metadata.currency ?? "USD")} ·{" "}
                    {String(diag.pricing_metadata.pricing_version ?? "")})
                  </dt>
                  <dd className="font-mono-code font-medium text-[var(--ink)]">
                    {diag.usage_summary.estimated_cost_usd === "unknown"
                      ? "Unknown"
                      : `$${Number(diag.usage_summary.estimated_cost_usd ?? 0).toFixed(4)}`}
                  </dd>
                </div>
                <div className="py-2.5 flex justify-between gap-4">
                  <dt className="text-[var(--ink-secondary)]">Model schema validation failures</dt>
                  <dd className="font-mono-code font-medium text-[var(--ink)]">
                    {diag.schema_failure_count}
                  </dd>
                </div>
              </dl>
            </div>
          </div>

          {(() => {
            const liveCfg = (diag.mode_config?.live_research ?? null) as {
              enabled?: boolean;
              llm_credentials_configured?: boolean;
              llm_provider?: string;
              default_live_provider?: string;
              providers?: Record<
                string,
                {
                  display_name?: string;
                  credentials_configured?: boolean;
                  ready?: boolean;
                }
              >;
            } | null;
            if (!liveCfg) return null;
            const provEntries = Object.entries(liveCfg.providers ?? {});
            return (
              <div className="pt-4 border-t border-[var(--hairline)] space-y-2.5 text-xs">
                <h2 className="font-medium text-sm text-[var(--ink)]">
                  Live provider readiness (worker-side credentials only)
                </h2>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] px-3.5 py-3">
                    <span className="block text-[var(--ink-muted)]">LLM provider</span>
                    <p className="mt-1 font-medium text-[var(--ink)]">
                      {liveCfg.llm_provider ?? "auto"} ·{" "}
                      <span
                        className={
                          liveCfg.llm_credentials_configured
                            ? "text-[var(--positive-ink)]"
                            : "text-[var(--ink-muted)]"
                        }
                      >
                        {liveCfg.llm_credentials_configured ? "Key configured" : "Not configured"}
                      </span>
                    </p>
                  </div>
                  {provEntries.map(([pid, info]) => (
                    <div
                      key={pid}
                      className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] px-3.5 py-3"
                    >
                      <span className="block text-[var(--ink-muted)]">
                        {info.display_name ?? pid}
                        {liveCfg.default_live_provider === pid ? " (default)" : ""}
                      </span>
                      <p className="mt-1 font-medium text-[var(--ink)]">
                        <span
                          className={
                            info.ready
                              ? "text-[var(--positive-ink)]"
                              : info.credentials_configured
                                ? "text-[var(--warn-ink)]"
                                : "text-[var(--ink-muted)]"
                          }
                        >
                          {info.ready
                            ? "Ready"
                            : info.credentials_configured
                              ? "Key set (waiting on live flag/LLM)"
                              : "Key not configured"}
                        </span>
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            );
          })()}
        </>
      )}
    </section>
  );
}
