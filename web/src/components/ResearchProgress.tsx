"use client";

import { AlertCircle, CheckCircle2, Loader2, RefreshCw, RotateCcw, Square } from "lucide-react";
import { useState } from "react";
import type { RunDetailResponse, RunEventPayload } from "@/lib/api-types";
import { formatDateTime, humanizeStatus, statusBadgeClasses } from "@/lib/format";

interface ResearchProgressProps {
  run: RunDetailResponse;
  events: RunEventPayload[];
  streamMode: "sse" | "polling" | "disconnected";
  onCancel: () => void;
  onRetry: (ackCost: boolean) => void;
  onEditNew: () => void;
  onRefresh: () => void;
}

export function ResearchProgress({
  run,
  events,
  streamMode,
  onCancel,
  onRetry,
  onEditNew,
  onRefresh,
}: ResearchProgressProps) {
  const [ackRetryCost, setAckRetryCost] = useState(false);

  const isRunning = run.status === "queued" || run.status === "running";
  const isError = run.status === "retryable_error" || run.status === "failed";
  const isCancelledOrExpired = run.status === "cancelled" || run.status === "expired";

  return (
    <section
      aria-labelledby="progress-heading"
      className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 sm:p-8"
    >
      <div className="mb-5 rounded-lg bg-slate-50 border border-slate-200 px-4 py-3 text-sm flex flex-wrap items-center justify-between gap-2">
        <div>
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Original request
          </span>
          <p className="mt-0.5 font-medium text-[#0F1D3A]">{run.request_text}</p>
        </div>
        <span
          className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${statusBadgeClasses(
            run.status
          )}`}
        >
          {humanizeStatus(run.status)}
        </span>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          {isRunning ? (
            <Loader2 className="w-6 h-6 text-[#3730A3] animate-spin" aria-hidden="true" />
          ) : isError ? (
            <AlertCircle className="w-6 h-6 text-rose-700" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="w-6 h-6 text-slate-600" aria-hidden="true" />
          )}
          <div>
            <h2 id="progress-heading" className="text-lg font-bold text-[#0F1D3A]">
              {isRunning
                ? "Collecting and analyzing market evidence"
                : isError
                  ? "Run paused on a recoverable error"
                  : isCancelledOrExpired
                    ? `Run ${humanizeStatus(run.status).toLowerCase()}`
                    : "Research status"}
            </h2>
            <p className="text-xs text-slate-600">
              Last checkpoint:{" "}
              <span className="font-mono-code font-medium">
                {run.last_checkpoint_node || run.current_stage}
              </span>
              {" · "}
              {streamMode === "sse"
                ? "Live updates connected"
                : streamMode === "polling"
                  ? "Polling updates"
                  : "Connection interrupted — reload safe"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Refresh</span>
          </button>
          {isRunning && (
            <button
              type="button"
              onClick={onCancel}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-900 hover:bg-rose-100 cursor-pointer"
            >
              <Square className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Cancel run</span>
            </button>
          )}
        </div>
      </div>

      {/* Recoverable error card */}
      {isError && (
        <div
          role="alert"
          className="mt-5 rounded-lg border border-rose-300 bg-rose-50 p-4 space-y-3"
        >
          <div>
            <p className="text-sm font-semibold text-rose-950">
              {run.error_message || "An error interrupted this run."}
            </p>
            {run.recovery_action && (
              <p className="text-xs text-rose-900 mt-1">{run.recovery_action}</p>
            )}
          </div>

          {run.retry_cost_warning && (
            <div className="rounded bg-white/80 border border-rose-200 p-3 text-xs text-rose-950 space-y-2">
              <p>{run.retry_cost_warning}</p>
              <label className="inline-flex items-center gap-2 font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={ackRetryCost}
                  onChange={(e) => setAckRetryCost(e.target.checked)}
                />
                <span>I understand retrying in Live Research mode may incur additional calls.</span>
              </label>
            </div>
          )}

          <div className="flex flex-wrap gap-2">
            {run.status === "retryable_error" && (
              <button
                type="button"
                disabled={Boolean(run.retry_cost_warning) && !ackRetryCost}
                onClick={() => onRetry(ackRetryCost)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-50 text-white text-xs font-semibold px-4 py-2 cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Retry from checkpoint</span>
              </button>
            )}
            <button
              type="button"
              onClick={onEditNew}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-[#0F1D3A] hover:bg-slate-50 cursor-pointer"
            >
              Revise request without losing text
            </button>
          </div>
        </div>
      )}

      {isCancelledOrExpired && (
        <div className="mt-5 rounded-lg border border-slate-200 bg-slate-50 p-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-slate-700">
            This run is {run.status}. Your original request has been preserved.
          </p>
          <button
            type="button"
            onClick={onEditNew}
            className="rounded-lg bg-[#3730A3] text-white text-xs font-semibold px-4 py-2 cursor-pointer"
          >
            Start a new search with this request
          </button>
        </div>
      )}

      {/* Actual durable LangGraph stage feed (no invented percentages!) */}
      <div className="mt-6" aria-live="polite">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">
          Recorded graph progress
        </h3>
        <ol className="space-y-2.5 border-l-2 border-indigo-100 pl-4">
          {events.map((ev) => (
            <li key={ev.seq} className="relative text-sm">
              <span
                className="absolute -left-[21px] top-1.5 w-2.5 h-2.5 rounded-full bg-[#3730A3] ring-4 ring-white"
                aria-hidden="true"
              />
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-medium text-[#0F1D3A]">{ev.message}</span>
                <span className="text-xs text-slate-500 tabular-nums">
                  {formatDateTime(ev.created_at_utc)}
                </span>
              </div>
            </li>
          ))}
          {events.length === 0 && (
            <li className="text-sm text-slate-500">Waiting for worker to claim queued job…</li>
          )}
        </ol>
      </div>
    </section>
  );
}
