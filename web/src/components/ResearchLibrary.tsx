"use client";

import { ArrowRight, CopyPlus, Pencil, Pin, Search, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { RunSummaryResponse } from "@/lib/api-types";
import {
  formatDateTime,
  humanizeStatus,
  statusDotClasses,
  statusTextClasses,
} from "@/lib/format";
import { useModalDialog } from "@/lib/useModalDialog";

interface ResearchLibraryProps {
  onOpenRun: (runId: string) => void;
  onDuplicatedRun: (runId: string) => void;
}

type QuickView = "all" | "needs_input" | "completed";

function isActionableStatus(status: RunSummaryResponse["status"]): boolean {
  return (
    status === "awaiting_answers" ||
    status === "awaiting_approval" ||
    status === "retryable_error"
  );
}

function getNextAction(status: RunSummaryResponse["status"]): {
  label: string;
  needsInput: boolean;
} {
  switch (status) {
    case "awaiting_answers":
      return { label: "Answer questions", needsInput: true };
    case "awaiting_approval":
      return { label: "Review plan", needsInput: true };
    case "retryable_error":
      return { label: "Inspect & retry", needsInput: true };
    case "queued":
    case "running":
      return { label: "View progress", needsInput: false };
    case "completed":
    case "partial":
    case "insufficient_evidence":
      return { label: "Open brief", needsInput: false };
    default:
      return { label: "Open run", needsInput: false };
  }
}

function formatMarketCell(run: RunSummaryResponse): string {
  if (run.normalized_location) return run.normalized_location;
  if (run.status === "awaiting_answers") return "Clarifying scope";
  return "Scope pending";
}

export function ResearchLibrary({ onOpenRun, onDuplicatedRun }: ResearchLibraryProps) {
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [quickView, setQuickView] = useState<QuickView>("all");
  const [statusFilter, setStatusFilter] = useState("");
  const [modeFilter, setModeFilter] = useState("");
  const [runs, setRuns] = useState<RunSummaryResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<{
    run_id: string;
    title: string;
    observations_to_remove: number;
    revisions_to_remove: number;
    note: string;
  } | null>(null);

  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const deleteDialogRef = useRef<HTMLDivElement | null>(null);
  const cancelDeleteBtnRef = useRef<HTMLButtonElement | null>(null);
  const deleteTriggerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(query), 200);
    return () => clearTimeout(t);
  }, [query]);

  useModalDialog({
    active: Boolean(deleteTarget),
    containerRef: deleteDialogRef,
    initialFocusRef: cancelDeleteBtnRef,
    returnFocusRef: deleteTriggerRef,
    fallbackFocusRef: searchInputRef,
    onClose: () => setDeleteTarget(null),
  });

  const effectiveStatusFilter =
    quickView === "completed" ? "completed" : quickView === "needs_input" ? "" : statusFilter;

  const loadRuns = useCallback(
    async (cursor?: string) => {
      setLoading(true);
      setError(null);
      try {
        const res = await scoutApi.listRuns({
          q: debouncedQuery || undefined,
          status: effectiveStatusFilter || undefined,
          mode: modeFilter || undefined,
          limit: quickView === "needs_input" ? 50 : 25,
          cursor,
        });
        setRuns((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setTotal(res.total_matching);
        setNextCursor(res.next_cursor || null);
      } catch (err) {
        setError(err instanceof ScoutApiError ? err.message : "Failed to load research library");
      } finally {
        setLoading(false);
      }
    },
    [debouncedQuery, effectiveStatusFilter, modeFilter, quickView]
  );

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  // Preserve server ordering (pinned first, newest first)
  const pausedRuns = useMemo(() => runs.filter((r) => isActionableStatus(r.status)), [runs]);
  const visibleRuns = useMemo(
    () => (quickView === "needs_input" ? pausedRuns : runs),
    [quickView, pausedRuns, runs]
  );

  function handleSelectQuickView(next: QuickView) {
    setQuickView(next);
    if (next === "completed") {
      setStatusFilter("completed");
    } else if (next === "needs_input") {
      setStatusFilter("");
    } else if (statusFilter === "completed") {
      setStatusFilter("");
    }
  }

  function handleStatusDropdownChange(val: string) {
    setStatusFilter(val);
    if (val === "completed") {
      setQuickView("completed");
    } else {
      setQuickView("all");
    }
  }

  async function togglePin(run: RunSummaryResponse) {
    try {
      await scoutApi.updateRunMeta(run.run_id, { pinned: !run.pinned });
      await loadRuns();
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to update pin");
    }
  }

  async function submitRename(runId: string) {
    if (!renameText.trim()) return;
    try {
      await scoutApi.updateRunMeta(runId, { title: renameText.trim() });
      setRenamingId(null);
      await loadRuns();
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to rename run");
    }
  }

  async function duplicateRun(run: RunSummaryResponse) {
    try {
      const dup = await scoutApi.duplicateRun(run.run_id, { mode: "offline_demo" });
      onDuplicatedRun(dup.run_id);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to duplicate run");
    }
  }

  async function openDeletePreview(runId: string, triggerEl?: HTMLElement | null) {
    deleteTriggerRef.current = triggerEl || (document.activeElement as HTMLElement | null);
    try {
      const preview = await scoutApi.getDeletePreview(runId);
      setDeleteTarget(preview);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to preview deletion");
    }
  }

  async function confirmDelete() {
    if (!deleteTarget) return;
    try {
      await scoutApi.deleteRun(deleteTarget.run_id);
      setDeleteTarget(null);
      await loadRuns();
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to delete run");
    }
  }

  const displayedCount = quickView === "needs_input" ? visibleRuns.length : total;

  return (
    <section
      aria-labelledby="library-heading"
      className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 space-y-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1
            id="library-heading"
            className="text-2xl font-medium text-[var(--ink)] tracking-[-0.02em]"
          >
            Research library
          </h1>
          <p className="text-sm text-[var(--ink-secondary)] mt-1">
            Resume paused clarification or plan-review threads, reopen saved briefs with zero
            provider calls, or duplicate a search into a fresh thread.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div
            role="group"
            aria-label="Quick library view"
            className="inline-flex items-center rounded-lg bg-[var(--surface-subtle)] p-1 gap-0.5"
          >
            {(
              [
                { id: "all", label: "All runs" },
                {
                  id: "needs_input",
                  label: pausedRuns.length > 0 ? `Needs input (${pausedRuns.length})` : "Needs input",
                },
                { id: "completed", label: "Completed" },
              ] as const
            ).map((tab) => {
              const active = quickView === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => handleSelectQuickView(tab.id)}
                  className={`h-7 rounded-md px-2.5 text-xs whitespace-nowrap transition-colors duration-150 cursor-pointer ${
                    active
                      ? "bg-[var(--surface)] text-[var(--ink)] font-medium shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                      : "text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          <span className="text-xs font-mono-code text-[var(--ink-muted)] tabular-nums">
            {displayedCount} {displayedCount === 1 ? "run" : "runs"}
          </span>
        </div>
      </div>

      {/* Search & Filter Controls */}
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
        <div className="sm:col-span-2 relative">
          <label htmlFor="lib-search" className="sr-only">
            Search runs by role, title or geography
          </label>
          <Search
            className="w-4 h-4 text-[var(--ink-muted)] absolute left-3 top-1/2 -translate-y-1/2"
            strokeWidth={1.5}
            aria-hidden="true"
          />
          <input
            ref={searchInputRef}
            id="lib-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter by role or city"
            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] pl-9 pr-3 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
          />
        </div>

        <div>
          <label htmlFor="lib-status" className="sr-only">
            Filter by status
          </label>
          <select
            id="lib-status"
            value={statusFilter}
            onChange={(e) => handleStatusDropdownChange(e.target.value)}
            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
          >
            <option value="">All statuses</option>
            <option value="awaiting_answers">Needs clarification</option>
            <option value="awaiting_approval">Review search plan</option>
            <option value="retryable_error">Retryable error</option>
            <option value="completed">Completed</option>
            <option value="partial">Partial data</option>
            <option value="insufficient_evidence">Insufficient evidence</option>
            <option value="failed">Action needed</option>
          </select>
        </div>

        <div>
          <label htmlFor="lib-mode" className="sr-only">
            Filter by mode
          </label>
          <select
            id="lib-mode"
            value={modeFilter}
            onChange={(e) => setModeFilter(e.target.value)}
            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
          >
            <option value="">All modes</option>
            <option value="offline_demo">Offline Demo</option>
            <option value="live_research">Live Research</option>
          </select>
        </div>
      </div>

      {/* Return-to-work paused runs callout when browsing all runs */}
      {quickView === "all" && !statusFilter && pausedRuns.length > 0 && (
        <div
          data-paused-callout="true"
          className="rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs"
        >
          <div className="min-w-0">
            <span className="font-medium text-[var(--accent)]">
              {pausedRuns.length === 1
                ? "1 paused run ready to resume"
                : `${pausedRuns.length} paused runs ready to resume`}
            </span>
            <span className="text-[var(--ink-secondary)]">
              {" · "}
              {pausedRuns[0].title} ({humanizeStatus(pausedRuns[0].status)})
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => onOpenRun(pausedRuns[0].run_id)}
              className="inline-flex items-center gap-1.5 h-7 rounded-md bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white font-medium px-2.5 transition-colors duration-150 cursor-pointer"
            >
              <span>{getNextAction(pausedRuns[0].status).label}</span>
              <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
            </button>
            {pausedRuns.length > 1 && (
              <button
                type="button"
                onClick={() => handleSelectQuickView("needs_input")}
                className="h-7 rounded-md px-2 text-xs font-medium text-[var(--accent)] hover:bg-[var(--surface)]/70 transition-colors duration-150 cursor-pointer"
              >
                Show all paused
              </button>
            )}
          </div>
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

      {/* Accessible Delete Confirmation Modal */}
      {deleteTarget && (
        <div
          onClick={(e) => {
            if (e.target === e.currentTarget) setDeleteTarget(null);
          }}
          className="fixed inset-0 z-50 bg-slate-950/40 flex items-center justify-center p-4 overflow-hidden"
        >
          <div
            ref={deleteDialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-run-title"
            tabIndex={-1}
            className="animate-modal-enter w-full max-w-md max-h-[calc(100dvh-32px)] overflow-y-auto overscroll-contain rounded-2xl border border-[var(--hairline)] bg-[var(--surface)] shadow-[var(--shadow-float)] p-6 space-y-4 focus:outline-none"
          >
            <h2 id="delete-run-title" className="text-base font-medium text-[var(--ink)]">
              Delete &ldquo;{deleteTarget.title}&rdquo;?
            </h2>
            <p className="text-xs text-[var(--ink-secondary)] leading-5">
              This permanently removes{" "}
              <strong className="font-medium text-[var(--ink)]">
                {deleteTarget.observations_to_remove}
              </strong>{" "}
              observations,{" "}
              <strong className="font-medium text-[var(--ink)]">
                {deleteTarget.revisions_to_remove}
              </strong>{" "}
              brief revision(s), and all LangGraph checkpoints for this thread. {deleteTarget.note}
            </p>
            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                ref={cancelDeleteBtnRef}
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void confirmDelete()}
                className="h-9 rounded-lg bg-[var(--danger-ink)] hover:opacity-90 text-white text-xs font-medium px-4 cursor-pointer"
              >
                Confirm permanent deletion
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Desktop Structured Table (Role, Market, Status, Revision, Last updated, Actions) */}
      {visibleRuns.length > 0 ? (
        <>
          <div className="hidden lg:block overflow-x-auto border-t border-b border-[var(--hairline)]">
            <table className="w-full text-left border-collapse text-sm">
              <thead className="border-b border-[var(--hairline)] text-xs text-[var(--ink-muted)]">
                <tr>
                  <th className="py-3 pr-4 font-medium">Role</th>
                  <th className="py-3 px-4 font-medium">Market</th>
                  <th className="py-3 px-4 font-medium">Status</th>
                  <th className="py-3 px-4 font-medium">Revision</th>
                  <th className="py-3 px-4 font-medium">Last updated</th>
                  <th className="py-3 pl-4 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--hairline)]">
                {visibleRuns.map((run) => {
                  const action = getNextAction(run.status);
                  const subtitleParts: string[] = [];
                  if (run.effective_role && run.effective_role !== run.title) {
                    subtitleParts.push(run.effective_role);
                  }
                  subtitleParts.push(run.mode === "live_research" ? "Live" : "Offline Demo");
                  if (run.parent_run_id) {
                    subtitleParts.push(`duplicated from ${run.parent_run_id.slice(0, 12)}`);
                  }

                  return (
                    <tr
                      key={run.run_id}
                      className="hover:bg-[var(--canvas)]/70 transition-colors duration-150"
                    >
                      <td className="py-3 pr-4 align-top min-w-[220px]">
                        <div className="flex items-start gap-2">
                          {run.pinned && (
                            <Pin
                              className="w-3.5 h-3.5 text-[var(--accent)] shrink-0 mt-1"
                              strokeWidth={1.5}
                              aria-label="Pinned"
                            />
                          )}
                          <div className="min-w-0">
                            {renamingId === run.run_id ? (
                              <form
                                onSubmit={(e) => {
                                  e.preventDefault();
                                  void submitRename(run.run_id);
                                }}
                                className="flex items-center gap-2"
                              >
                                <input
                                  aria-label="New run title"
                                  type="text"
                                  value={renameText}
                                  onChange={(e) => setRenameText(e.target.value)}
                                  className="h-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm text-[var(--ink)]"
                                />
                                <button
                                  type="submit"
                                  className="h-8 rounded-lg bg-[var(--primary)] text-white text-xs font-medium px-3 cursor-pointer"
                                >
                                  Save
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setRenamingId(null)}
                                  className="h-8 text-xs text-[var(--ink-secondary)] px-2 cursor-pointer"
                                >
                                  Cancel
                                </button>
                              </form>
                            ) : (
                              <button
                                type="button"
                                onClick={() => onOpenRun(run.run_id)}
                                className="text-left text-sm font-medium text-[var(--ink)] hover:text-[var(--accent)] transition-colors duration-150 cursor-pointer"
                              >
                                {run.title}
                              </button>
                            )}
                            <p className="text-xs text-[var(--ink-muted)] mt-0.5">
                              {subtitleParts.join(" · ")}
                            </p>
                          </div>
                        </div>
                      </td>

                      <td className="py-3 px-4 align-top text-xs text-[var(--ink-secondary)]">
                        <span className="block text-[13px] text-[var(--ink)]">
                          {formatMarketCell(run)}
                        </span>
                        {run.relevant_count !== null && run.relevant_count !== undefined && (
                          <span className="block text-xs text-[var(--ink-muted)] tabular-nums mt-0.5">
                            {run.relevant_count} ads
                            {run.hiring_outlook ? ` · ${run.hiring_outlook}` : ""}
                          </span>
                        )}
                      </td>

                      <td className="py-3 px-4 align-top whitespace-nowrap">
                        <span
                          className={`inline-flex items-center gap-1.5 text-xs font-medium ${statusTextClasses(
                            run.status
                          )}`}
                        >
                          <span
                            className={`w-1.5 h-1.5 rounded-full shrink-0 ${statusDotClasses(
                              run.status
                            )}`}
                            aria-hidden="true"
                          />
                          <span>{humanizeStatus(run.status)}</span>
                        </span>
                      </td>

                      <td className="py-3 px-4 align-top font-mono-code text-xs text-[var(--ink-secondary)] tabular-nums whitespace-nowrap">
                        {run.latest_revision_number ? `v${run.latest_revision_number}` : "—"}
                      </td>

                      <td className="py-3 px-4 align-top font-mono-code text-xs text-[var(--ink-muted)] tabular-nums whitespace-nowrap">
                        {formatDateTime(run.updated_at_utc || run.created_at_utc)}
                      </td>

                      <td className="py-3 pl-4 align-top text-right whitespace-nowrap">
                        <div className="inline-flex items-center justify-end gap-1">
                          <button
                            type="button"
                            onClick={() => onOpenRun(run.run_id)}
                            className={`inline-flex items-center gap-1 h-8 rounded-lg px-2.5 text-xs font-medium transition-colors duration-150 cursor-pointer ${
                              action.needsInput
                                ? "bg-[var(--accent-soft)] text-[var(--accent)] hover:bg-[var(--primary)] hover:text-white"
                                : "text-[var(--accent)] hover:bg-[var(--accent-soft)]"
                            }`}
                          >
                            <span>{action.label}</span>
                            <ArrowRight
                              className="w-3.5 h-3.5"
                              strokeWidth={1.5}
                              aria-hidden="true"
                            />
                          </button>
                          <button
                            type="button"
                            onClick={() => void togglePin(run)}
                            aria-label={run.pinned ? "Unpin brief" : "Pin brief"}
                            className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                          >
                            <Pin className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setRenamingId(run.run_id);
                              setRenameText(run.title);
                            }}
                            aria-label="Rename brief"
                            className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                          >
                            <Pencil className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void duplicateRun(run)}
                            aria-label="Duplicate run into new thread"
                            title="Duplicate run into new thread"
                            className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                          >
                            <CopyPlus className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            onClick={(e) => void openDeletePreview(run.run_id, e.currentTarget)}
                            aria-label="Delete run"
                            className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger-ink)] transition-colors duration-150 cursor-pointer"
                          >
                            <Trash2 className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile & Tablet Stacked Layout (< lg) */}
          <div className="lg:hidden divide-y divide-[var(--hairline)] border-t border-b border-[var(--hairline)]">
            {visibleRuns.map((run) => {
              const action = getNextAction(run.status);
              return (
                <div key={run.run_id} className="py-4 space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-start gap-2 min-w-0">
                      {run.pinned && (
                        <Pin
                          className="w-3.5 h-3.5 text-[var(--accent)] shrink-0 mt-1"
                          strokeWidth={1.5}
                          aria-label="Pinned"
                        />
                      )}
                      {renamingId === run.run_id ? (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            void submitRename(run.run_id);
                          }}
                          className="flex flex-wrap items-center gap-2"
                        >
                          <input
                            aria-label="New run title"
                            type="text"
                            value={renameText}
                            onChange={(e) => setRenameText(e.target.value)}
                            className="h-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm text-[var(--ink)]"
                          />
                          <button
                            type="submit"
                            className="h-8 rounded-lg bg-[var(--primary)] text-white text-xs font-medium px-3 cursor-pointer"
                          >
                            Save
                          </button>
                          <button
                            type="button"
                            onClick={() => setRenamingId(null)}
                            className="h-8 text-xs text-[var(--ink-secondary)] px-2 cursor-pointer"
                          >
                            Cancel
                          </button>
                        </form>
                      ) : (
                        <button
                          type="button"
                          onClick={() => onOpenRun(run.run_id)}
                          className="text-left text-sm font-medium text-[var(--ink)] hover:text-[var(--accent)] transition-colors duration-150 cursor-pointer"
                        >
                          {run.title}
                        </button>
                      )}
                    </div>

                    <span
                      className={`inline-flex items-center gap-1.5 text-xs font-medium shrink-0 ${statusTextClasses(
                        run.status
                      )}`}
                    >
                      <span
                        className={`w-1.5 h-1.5 rounded-full shrink-0 ${statusDotClasses(
                          run.status
                        )}`}
                        aria-hidden="true"
                      />
                      <span>{humanizeStatus(run.status)}</span>
                    </span>
                  </div>

                  <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs tabular-nums">
                    <div>
                      <dt className="text-[var(--ink-muted)]">Market</dt>
                      <dd className="text-[var(--ink)] mt-0.5">{formatMarketCell(run)}</dd>
                    </div>
                    <div>
                      <dt className="text-[var(--ink-muted)]">Revision</dt>
                      <dd className="font-mono-code text-[var(--ink)] mt-0.5">
                        {run.latest_revision_number ? `v${run.latest_revision_number}` : "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[var(--ink-muted)]">Last updated</dt>
                      <dd className="font-mono-code text-[var(--ink-secondary)] mt-0.5">
                        {formatDateTime(run.updated_at_utc || run.created_at_utc)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[var(--ink-muted)]">Mode</dt>
                      <dd className="text-[var(--ink-secondary)] mt-0.5">
                        {run.mode === "live_research" ? "Live Research" : "Offline Demo"}
                      </dd>
                    </div>
                  </dl>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => onOpenRun(run.run_id)}
                      className={`inline-flex items-center gap-1.5 h-8 rounded-lg px-3 text-xs font-medium transition-colors duration-150 cursor-pointer ${
                        action.needsInput
                          ? "bg-[var(--primary)] text-white hover:bg-[var(--primary-hover)]"
                          : "bg-[var(--accent-soft)] text-[var(--accent)] hover:opacity-90"
                      }`}
                    >
                      <span>{action.label}</span>
                      <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                    </button>

                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => void togglePin(run)}
                        aria-label={run.pinned ? "Unpin brief" : "Pin brief"}
                        className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] cursor-pointer"
                      >
                        <Pin className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setRenamingId(run.run_id);
                          setRenameText(run.title);
                        }}
                        aria-label="Rename brief"
                        className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] cursor-pointer"
                      >
                        <Pencil className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={() => void duplicateRun(run)}
                        aria-label="Duplicate run into new thread"
                        title="Duplicate run into new thread"
                        className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] cursor-pointer"
                      >
                        <CopyPlus className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={(e) => void openDeletePreview(run.run_id, e.currentTarget)}
                        aria-label="Delete run"
                        className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger-ink)] cursor-pointer"
                      >
                        <Trash2 className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </>
      ) : (
        !loading && (
          <p className="py-10 text-center text-sm text-[var(--ink-muted)] border-t border-b border-[var(--hairline)]">
            {quickView === "needs_input"
              ? "No paused runs waiting for input."
              : "No matching runs yet. Start a search from the Workspace tab to build your library."}
          </p>
        )
      )}

      {nextCursor && quickView !== "needs_input" && (
        <div className="text-center">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadRuns(nextCursor)}
            className="h-9 rounded-lg border border-[var(--border)] px-4 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors duration-150 cursor-pointer"
          >
            {loading ? "Loading..." : "Load more runs"}
          </button>
        </div>
      )}
    </section>
  );
}
