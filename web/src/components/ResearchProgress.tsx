"use client";

import { AlertCircle, CheckCircle2, Loader2, RefreshCw, RotateCcw, Square } from "lucide-react";
import { useState } from "react";
import type { RunDetailResponse, RunEventPayload } from "@/lib/api-types";
import {
  formatDateTime,
  humanizeStage,
  humanizeStatus,
  statusDotClasses,
  statusTextClasses,
} from "@/lib/format";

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
  const latestEventStage = events.length > 0 ? events[events.length - 1].stage : null;
  const liveStage = latestEventStage || run.current_stage || run.last_checkpoint_node || run.status;
  const effectiveStatusForStyle =
    isRunning && liveStage && liveStage !== "queued" ? "running" : run.status;
  const liveStatusLabel = isRunning ? humanizeStage(liveStage) : humanizeStatus(run.status);

  return (
    <section
      aria-labelledby="progress-heading"
      className="max-w-5xl mx-auto bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 space-y-6"
    >
      <div className="rounded-xl bg-[var(--surface-subtle)] px-4 py-3.5 text-sm flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
            Search request
          </span>
          <p className="mt-1 text-[15px] font-medium text-[var(--ink)]">{run.request_text}</p>
        </div>
        <span
          data-progress-status="true"
          className={`inline-flex items-center gap-2 text-sm font-medium ${statusTextClasses(
            effectiveStatusForStyle
          )}`}
        >
          <span
            className={`w-2 h-2 rounded-full ${statusDotClasses(effectiveStatusForStyle)}`}
            aria-hidden="true"
          />
          <span>{liveStatusLabel}</span>
        </span>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          {isRunning ? (
            <Loader2
              className="w-5 h-5 mt-1 text-[var(--accent)] animate-spin shrink-0"
              strokeWidth={1.5}
              aria-hidden="true"
            />
          ) : isError ? (
            <AlertCircle
              className="w-5 h-5 mt-1 text-[var(--danger-ink)] shrink-0"
              strokeWidth={1.5}
              aria-hidden="true"
            />
          ) : (
            <CheckCircle2
              className="w-5 h-5 mt-1 text-[var(--ink-muted)] shrink-0"
              strokeWidth={1.5}
              aria-hidden="true"
            />
          )}
          <div>
            <h2 id="progress-heading" className="text-lg sm:text-xl font-semibold text-[var(--ink)]">
              {isRunning
                ? "Collecting and analyzing market evidence"
                : isError
                  ? "Run paused on a recoverable error"
                  : isCancelledOrExpired
                    ? `Run ${humanizeStatus(run.status).toLowerCase()}`
                    : "Research status"}
            </h2>
            <p className="text-sm text-[var(--ink-secondary)] mt-1">
              Last checkpoint{" "}
              <span className="font-mono-code font-medium text-[var(--ink)]">{liveStage}</span>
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
            className="inline-flex items-center gap-2 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors duration-150 cursor-pointer"
          >
            <RefreshCw className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Refresh</span>
          </button>
          {isRunning && (
            <button
              type="button"
              onClick={onCancel}
              className="inline-flex items-center gap-2 h-9 rounded-lg border border-[var(--danger-border)] bg-[var(--danger-bg)] px-3.5 text-sm font-medium text-[var(--danger-ink)] hover:opacity-90 transition-opacity duration-150 cursor-pointer"
            >
              <Square className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
              <span>Cancel run</span>
            </button>
          )}
        </div>
      </div>

      {/* Recoverable error card */}
      {isError && (
        <div
          role="alert"
          className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-5 space-y-4"
        >
          <div className="prose-measure">
            <p className="text-[15px] font-semibold text-[var(--danger-ink)]">
              {run.error_message || "An error interrupted this run."}
            </p>
            {run.recovery_action && (
              <p className="text-sm text-[var(--ink-secondary)] mt-1 leading-6">
                {run.recovery_action}
              </p>
            )}
          </div>

          {run.retry_cost_warning && (
            <div className="rounded-lg bg-[var(--surface)] border border-[var(--danger-border)] p-3.5 text-sm text-[var(--ink)] space-y-2.5">
              <p className="text-[var(--ink-secondary)]">{run.retry_cost_warning}</p>
              <label className="inline-flex items-start gap-2.5 font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={ackRetryCost}
                  onChange={(e) => setAckRetryCost(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)]"
                />
                <span>I understand retrying in Live Research mode may incur additional calls</span>
              </label>
            </div>
          )}

          <div className="flex flex-wrap gap-2.5">
            {run.status === "retryable_error" && (
              <button
                type="button"
                disabled={Boolean(run.retry_cost_warning) && !ackRetryCost}
                onClick={() => onRetry(ackRetryCost)}
                className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white text-sm font-medium px-4 cursor-pointer"
              >
                <RotateCcw className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                <span>Retry from checkpoint</span>
              </button>
            )}
            <button
              type="button"
              onClick={onEditNew}
              className="h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] cursor-pointer"
            >
              Revise request without losing inputs
            </button>
          </div>
        </div>
      )}

      {isCancelledOrExpired && (
        <div className="rounded-xl bg-[var(--surface-subtle)] p-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-[var(--ink-secondary)]">
            This run is {run.status}. Your original role and location inputs have been preserved.
          </p>
          <button
            type="button"
            onClick={onEditNew}
            className="h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white text-sm font-medium px-4 cursor-pointer"
          >
            Start a new search with these inputs
          </button>
        </div>
      )}

      {/* Actual durable LangGraph stage feed */}
      <div className="pt-4 border-t border-[var(--hairline)]" aria-live="polite">
        <h3 className="text-[13px] font-semibold text-[var(--ink-muted)] mb-4">
          Recorded graph progress
        </h3>
        {events.length > 0 ? (
          <ol className="space-y-3">
            {events.map((ev, index) => (
              <li key={ev.seq} className="flex items-start gap-3 text-[15px]">
                <span className="flex flex-col items-center pt-2 shrink-0" aria-hidden="true">
                  <span
                    className={`w-2 h-2 rounded-full ${
                      index === events.length - 1 ? "bg-[var(--accent)]" : "bg-[var(--border-strong)]"
                    }`}
                  />
                </span>
                <div className="flex-1 min-w-0 flex flex-wrap items-baseline justify-between gap-2 pb-3 border-b border-[var(--hairline)] last:border-b-0">
                  <span className="text-[var(--ink)]">{ev.message}</span>
                  <span className="text-[13px] font-mono-code text-[var(--ink-muted)] tabular-nums shrink-0">
                    {formatDateTime(ev.created_at_utc)}
                  </span>
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-sm text-[var(--ink-muted)]">Waiting for worker to claim queued job…</p>
        )}
      </div>
    </section>
  );
}
