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
      setError(err instanceof ScoutApiError ? err.message : "Failed to load diagnostics.");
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
      className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 sm:p-8 space-y-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 id="diag-heading" className="text-2xl font-bold text-[#0F1D3A]">
            Local workstation diagnostics
          </h1>
          <p className="text-sm text-slate-600 mt-0.5">
            Sanitized health, worker liveness, queue age, stage latencies and versioned token
            accounting. Never displays secrets or makes paid calls.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-[#0F1D3A] hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Refresh</span>
          </button>
          <a
            href="/api/v1/diagnostics/bundle"
            download
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#3730A3] hover:bg-[#312E81] text-white px-3 py-1.5 text-xs font-semibold"
          >
            <Download className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Download redacted bundle</span>
          </a>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm text-rose-900">
          {error}
        </div>
      )}

      {diag && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 tabular-nums">
            <div className="rounded-lg border border-slate-200 p-4">
              <span className="text-xs text-slate-500">PostgreSQL &amp; migrations</span>
              <p className="mt-1 text-lg font-bold text-[#0F1D3A]">
                {diag.database_ready ? "Ready" : "Unavailable"}
              </p>
              <span className="text-xs font-mono-code text-slate-600">{diag.migration_head}</span>
            </div>

            <div className="rounded-lg border border-slate-200 p-4">
              <span className="text-xs text-slate-500">LangGraph worker</span>
              <p className="mt-1 text-lg font-bold text-[#0F1D3A]">
                {diag.worker_alive ? "Healthy" : "Idle / Offline"}
              </p>
              <span className="text-xs text-slate-600">
                Active: {diag.worker_active_jobs} · Heartbeat:{" "}
                {formatDateTime(diag.worker_last_heartbeat_utc)}
              </span>
            </div>

            <div className="rounded-lg border border-slate-200 p-4">
              <span className="text-xs text-slate-500">Durable queue</span>
              <p className="mt-1 text-lg font-bold text-[#0F1D3A]">{diag.queue_depth} queued</p>
              <span className="text-xs text-slate-600">
                Oldest: {diag.oldest_queued_seconds !== null && diag.oldest_queued_seconds !== undefined ? `${diag.oldest_queued_seconds}s` : "None"}
              </span>
            </div>

            <div className="rounded-lg border border-slate-200 p-4">
              <span className="text-xs text-slate-500">Local disk free</span>
              <p className="mt-1 text-lg font-bold text-[#0F1D3A]">
                {(diag.free_disk_mb / 1024).toFixed(1)} GB
              </p>
              <span className="text-xs text-slate-600">
                {diag.total_runs} runs ({diag.active_runs} active)
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            <div className="rounded-lg border border-slate-200 p-4 space-y-2">
              <h2 className="font-bold text-sm text-[#0F1D3A]">Average latency by stage (ms)</h2>
              {Object.keys(diag.stage_latency_ms_avg).length > 0 ? (
                <dl className="space-y-1 tabular-nums">
                  {Object.entries(diag.stage_latency_ms_avg).map(([stage, ms]) => (
                    <div key={stage} className="flex justify-between">
                      <dt className="font-mono-code text-slate-600">{stage}</dt>
                      <dd className="font-semibold text-[#0F1D3A]">{ms} ms</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="text-slate-500">No stage timings recorded yet.</p>
              )}
            </div>

            <div className="rounded-lg border border-slate-200 p-4 space-y-2 tabular-nums">
              <h2 className="font-bold text-sm text-[#0F1D3A]">Usage &amp; quality counters</h2>
              <dl className="space-y-1">
                <div className="flex justify-between">
                  <dt className="text-slate-600">Provider search calls</dt>
                  <dd className="font-semibold">{String(diag.usage_summary.provider_calls ?? 0)}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-600">Model calls</dt>
                  <dd className="font-semibold">{String(diag.usage_summary.model_calls ?? 0)}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-600">Tokens (in / out)</dt>
                  <dd className="font-semibold">
                    {String(diag.usage_summary.input_tokens ?? 0)} /{" "}
                    {String(diag.usage_summary.output_tokens ?? 0)}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-600">
                    Estimated spend ({String(diag.pricing_metadata.currency ?? "USD")} ·{" "}
                    {String(diag.pricing_metadata.pricing_version ?? "")})
                  </dt>
                  <dd className="font-semibold">
                    {diag.usage_summary.estimated_cost_usd === "unknown"
                      ? "Unknown"
                      : `$${Number(diag.usage_summary.estimated_cost_usd ?? 0).toFixed(4)}`}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-600">Model schema validation failures</dt>
                  <dd className="font-semibold">{diag.schema_failure_count}</dd>
                </div>
              </dl>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
