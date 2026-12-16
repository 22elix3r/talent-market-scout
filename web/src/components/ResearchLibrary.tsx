"use client";

import {
  ArrowRight,
  BookOpen,
  CopyPlus,
  GitCompare,
  Pencil,
  Pin,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { LiveSampleSummary, RunSummaryResponse } from "@/lib/api-types";
import {
  formatDateTime,
  formatShortDate,
  humanizeStatus,
  statusDotClasses,
  statusTextClasses,
} from "@/lib/format";
import { useModalDialog } from "@/lib/useModalDialog";

interface ResearchLibraryProps {
  isReviewer?: boolean;
  onOpenRun: (runId: string) => void;
  onDuplicatedRun: (runId: string) => void;
  onOpenSample: (sampleId: string) => void;
  onCompareSamples: () => void;
  onStartNewSearch: (prefill?: { role?: string; location?: string }) => void;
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

export function ResearchLibrary({
  isReviewer = false,
  onOpenRun,
  onDuplicatedRun,
  onOpenSample,
  onCompareSamples,
  onStartNewSearch,
}: ResearchLibraryProps) {
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [quickView, setQuickView] = useState<QuickView>("all");
  const [statusFilter, setStatusFilter] = useState("");
  const [modeFilter, setModeFilter] = useState("");
  const [runs, setRuns] = useState<RunSummaryResponse[]>([]);
  const [samples, setSamples] = useState<LiveSampleSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<{
    run_id: string;
    title: string;
    observations_to_remove: number | null;
    revisions_to_remove: number | null;
    note: string;
    loadingPreview?: boolean;
  } | null>(null);
  const [deleting, setDeleting] = useState(false);

  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const deleteDialogRef = useRef<HTMLDivElement | null>(null);
  const cancelDeleteBtnRef = useRef<HTMLButtonElement | null>(null);
  const deleteTriggerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(query), 200);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    let cancelled = false;
    scoutApi
      .listLiveSamples()
      .then((res) => {
        if (!cancelled) setSamples(res);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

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
    if (run.mode === "live_research") {
      // Never auto-spend live quota when duplicating: prefill the search form instead
      onStartNewSearch({
        role: run.effective_role || run.title,
        location: run.normalized_location || "",
      });
      return;
    }
    try {
      const dup = await scoutApi.duplicateRun(run.run_id, { mode: "offline_demo" });
      onDuplicatedRun(dup.run_id);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to duplicate run");
    }
  }

  async function openDeletePreview(run: RunSummaryResponse, triggerEl?: HTMLElement | null) {
    deleteTriggerRef.current = triggerEl || (document.activeElement as HTMLElement | null);
    setDeleting(false);
    // Open confirmation modal immediately so Delete always requires explicit confirmation
    setDeleteTarget({
      run_id: run.run_id,
      title: run.title,
      observations_to_remove: null,
      revisions_to_remove: run.latest_revision_number ?? 0,
      note: "Downloaded JSON, Markdown or PDF files already saved on disk remain under your control.",
      loadingPreview: true,
    });
    try {
      const preview = await scoutApi.getDeletePreview(run.run_id);
      setDeleteTarget((prev) =>
        prev && prev.run_id === run.run_id ? { ...preview, loadingPreview: false } : prev
      );
    } catch {
      setDeleteTarget((prev) =>
        prev && prev.run_id === run.run_id ? { ...prev, loadingPreview: false } : prev
      );
    }
  }

  async function confirmDelete() {
    if (!deleteTarget || deleting) return;
    setDeleting(true);
    try {
      await scoutApi.deleteRun(deleteTarget.run_id);
      setDeleteTarget(null);
      await loadRuns();
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to delete run");
    } finally {
      setDeleting(false);
    }
  }

  const displayedCount = quickView === "needs_input" ? visibleRuns.length : total;
  const hasActiveSearchFilters = Boolean(query.trim() || statusFilter || modeFilter);

  return (
    <div className="space-y-6">
      {/* Private Session / Profile Runs */}
      <section
        aria-labelledby="library-heading"
        className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-5 sm:p-7 lg:p-8 space-y-6"
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="prose-measure">
            <h1
              id="library-heading"
              className="text-2xl font-semibold text-[var(--ink)] tracking-[-0.02em]"
            >
              Research library
            </h1>
            <p className="text-[15px] text-[var(--ink-secondary)] mt-1 leading-6">
              {isReviewer
                ? "Your private research runs from this reviewer session appear here. Supplied live sample briefs are listed separately below."
                : "Resume paused clarification or plan-review runs, reopen saved briefs with zero provider calls, or duplicate a search into a fresh thread."}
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
                    label:
                      pausedRuns.length > 0 ? `Needs input (${pausedRuns.length})` : "Needs input",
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
                    className={`h-8 rounded-md px-3 text-[13px] whitespace-nowrap transition-colors duration-150 cursor-pointer ${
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

            <span className="text-[13px] font-mono-code text-[var(--ink-muted)] tabular-nums">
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
              placeholder="Filter your runs by role or location"
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] pl-9 pr-3 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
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
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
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
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            >
              <option value="">All modes</option>
              <option value="live_research">Live Research</option>
              <option value="offline_demo">Offline Demo</option>
            </select>
          </div>
        </div>

        {/* Return-to-work paused runs callout */}
        {quickView === "all" && !statusFilter && pausedRuns.length > 0 && (
          <div
            data-paused-callout="true"
            className="rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-sm"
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
                className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white text-sm font-medium px-3.5 transition-colors duration-150 cursor-pointer"
              >
                <span>{getNextAction(pausedRuns[0].status).label}</span>
                <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
              </button>
              {pausedRuns.length > 1 && (
                <button
                  type="button"
                  onClick={() => handleSelectQuickView("needs_input")}
                  className="h-9 rounded-lg px-3 text-sm font-medium text-[var(--accent)] hover:bg-[var(--surface)]/70 transition-colors duration-150 cursor-pointer"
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
            className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3.5 text-sm text-[var(--danger-ink)]"
          >
            {error}
          </div>
        )}

        {/* Delete Confirmation Modal */}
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
              <h2 id="delete-run-title" className="text-lg font-semibold text-[var(--ink)]">
                Delete &ldquo;{deleteTarget.title}&rdquo;?
              </h2>
              <p className="text-sm text-[var(--ink-secondary)] leading-6">
                {deleteTarget.observations_to_remove !== null ? (
                  <>
                    This permanently removes{" "}
                    <strong className="font-semibold text-[var(--ink)]">
                      {deleteTarget.observations_to_remove}
                    </strong>{" "}
                    observations,{" "}
                    <strong className="font-semibold text-[var(--ink)]">
                      {deleteTarget.revisions_to_remove ?? 0}
                    </strong>{" "}
                    brief revision(s), and all workflow checkpoints for this thread.{" "}
                  </>
                ) : (
                  "This permanently removes all observations, brief revisions, and workflow checkpoints for this thread. "
                )}
                {deleteTarget.note}
              </p>
              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  ref={cancelDeleteBtnRef}
                  type="button"
                  disabled={deleting}
                  onClick={() => setDeleteTarget(null)}
                  className="h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={deleting}
                  onClick={() => void confirmDelete()}
                  className="h-10 rounded-lg bg-[var(--danger-ink)] hover:opacity-90 disabled:opacity-50 text-white text-sm font-medium px-4 cursor-pointer"
                >
                  {deleting ? "Deleting..." : "Confirm permanent deletion"}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Desktop Table */}
        {visibleRuns.length > 0 ? (
          <>
            <div className="hidden lg:block overflow-x-auto border-t border-b border-[var(--hairline)]">
              <table className="w-full text-left border-collapse text-sm">
                <thead className="border-b border-[var(--hairline)] text-[13px] text-[var(--ink-muted)]">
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
                    subtitleParts.push(
                      run.mode === "live_research"
                        ? run.live_provider === "headcount_labs"
                          ? "Live · Headcount Labs"
                          : "Live · Adzuna"
                        : "Offline Demo"
                    );
                    if (run.parent_run_id) {
                      subtitleParts.push(`duplicated from ${run.parent_run_id.slice(0, 12)}`);
                    }

                    return (
                      <tr
                        key={run.run_id}
                        className="hover:bg-[var(--canvas)]/70 transition-colors duration-150"
                      >
                        <td className="py-3.5 pr-4 align-top min-w-[240px]">
                          <div className="flex items-start gap-2">
                            {run.pinned && (
                              <Pin
                                className="w-4 h-4 text-[var(--accent)] shrink-0 mt-0.5"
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
                                    className="h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)]"
                                  />
                                  <button
                                    type="submit"
                                    className="h-9 rounded-lg bg-[var(--primary)] text-white text-sm font-medium px-3 cursor-pointer"
                                  >
                                    Save
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setRenamingId(null)}
                                    className="h-9 text-sm text-[var(--ink-secondary)] px-2 cursor-pointer"
                                  >
                                    Cancel
                                  </button>
                                </form>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => onOpenRun(run.run_id)}
                                  className="text-left text-[15px] font-medium text-[var(--ink)] hover:text-[var(--accent)] transition-colors duration-150 cursor-pointer"
                                >
                                  {run.title}
                                </button>
                              )}
                              <p className="text-[13px] text-[var(--ink-muted)] mt-0.5">
                                {subtitleParts.join(" · ")}
                              </p>
                            </div>
                          </div>
                        </td>

                        <td className="py-3.5 px-4 align-top text-sm text-[var(--ink-secondary)]">
                          <span className="block text-[var(--ink)]">{formatMarketCell(run)}</span>
                          {run.relevant_count !== null && run.relevant_count !== undefined && (
                            <span className="block text-[13px] text-[var(--ink-muted)] tabular-nums mt-0.5">
                              {run.relevant_count} ads
                              {run.hiring_outlook ? ` · ${run.hiring_outlook}` : ""}
                            </span>
                          )}
                        </td>

                        <td className="py-3.5 px-4 align-top whitespace-nowrap">
                          <span
                            className={`inline-flex items-center gap-1.5 text-[13px] font-medium ${statusTextClasses(
                              run.status
                            )}`}
                          >
                            <span
                              className={`w-2 h-2 rounded-full shrink-0 ${statusDotClasses(
                                run.status
                              )}`}
                              aria-hidden="true"
                            />
                            <span>{humanizeStatus(run.status)}</span>
                          </span>
                        </td>

                        <td className="py-3.5 px-4 align-top font-mono-code text-[13px] text-[var(--ink-secondary)] tabular-nums whitespace-nowrap">
                          {run.latest_revision_number ? `v${run.latest_revision_number}` : "—"}
                        </td>

                        <td className="py-3.5 px-4 align-top font-mono-code text-[13px] text-[var(--ink-muted)] tabular-nums whitespace-nowrap">
                          {formatDateTime(run.updated_at_utc || run.created_at_utc)}
                        </td>

                        <td className="py-3.5 pl-4 align-top text-right whitespace-nowrap">
                          <div className="inline-flex items-center justify-end gap-1">
                            <button
                              type="button"
                              onClick={() => onOpenRun(run.run_id)}
                              className={`inline-flex items-center gap-1.5 h-9 rounded-lg px-3 text-sm font-medium transition-colors duration-150 cursor-pointer ${
                                action.needsInput
                                  ? "bg-[var(--accent-soft)] text-[var(--accent)] hover:bg-[var(--primary)] hover:text-white"
                                  : "text-[var(--accent)] hover:bg-[var(--accent-soft)]"
                              }`}
                            >
                              <span>{action.label}</span>
                              <ArrowRight
                                className="w-4 h-4"
                                strokeWidth={1.5}
                                aria-hidden="true"
                              />
                            </button>
                            <button
                              type="button"
                              onClick={() => void togglePin(run)}
                              aria-label={run.pinned ? "Unpin brief" : "Pin brief"}
                              title={run.pinned ? "Unpin brief from top" : "Pin brief to top"}
                              className="inline-flex items-center gap-1 h-9 rounded-lg px-2 text-[13px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                            >
                              <Pin className="w-3.5 h-3.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                              <span>{run.pinned ? "Unpin" : "Pin"}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRenamingId(run.run_id);
                                setRenameText(run.title);
                              }}
                              aria-label="Rename brief"
                              title="Rename this brief"
                              className="inline-flex items-center gap-1 h-9 rounded-lg px-2 text-[13px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                            >
                              <Pencil className="w-3.5 h-3.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                              <span>Rename</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => void duplicateRun(run)}
                              aria-label={
                                run.mode === "live_research"
                                  ? "Load role and location into a new search"
                                  : "Duplicate run into new thread"
                              }
                              title={
                                run.mode === "live_research"
                                  ? "Load role & location into a new search"
                                  : "Duplicate run into new thread"
                              }
                              className="inline-flex items-center gap-1 h-9 rounded-lg px-2 text-[13px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                            >
                              <CopyPlus className="w-3.5 h-3.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                              <span>{run.mode === "live_research" ? "Reuse" : "Duplicate"}</span>
                            </button>
                            <button
                              type="button"
                              onClick={(e) => void openDeletePreview(run, e.currentTarget)}
                              aria-label="Delete run"
                              title="Delete run (asks for confirmation)"
                              className="inline-flex items-center gap-1 h-9 rounded-lg px-2 text-[13px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger-ink)] transition-colors duration-150 cursor-pointer"
                            >
                              <Trash2 className="w-3.5 h-3.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                              <span>Delete</span>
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
                            className="w-4 h-4 text-[var(--accent)] shrink-0 mt-0.5"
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
                              className="h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)]"
                            />
                            <button
                              type="submit"
                              className="h-9 rounded-lg bg-[var(--primary)] text-white text-sm font-medium px-3 cursor-pointer"
                            >
                              Save
                            </button>
                            <button
                              type="button"
                              onClick={() => setRenamingId(null)}
                              className="h-9 text-sm text-[var(--ink-secondary)] px-2 cursor-pointer"
                            >
                              Cancel
                            </button>
                          </form>
                        ) : (
                          <button
                            type="button"
                            onClick={() => onOpenRun(run.run_id)}
                            className="text-left text-[15px] font-medium text-[var(--ink)] hover:text-[var(--accent)] transition-colors duration-150 cursor-pointer"
                          >
                            {run.title}
                          </button>
                        )}
                      </div>

                      <span
                        className={`inline-flex items-center gap-1.5 text-[13px] font-medium shrink-0 ${statusTextClasses(
                          run.status
                        )}`}
                      >
                        <span
                          className={`w-2 h-2 rounded-full shrink-0 ${statusDotClasses(
                            run.status
                          )}`}
                          aria-hidden="true"
                        />
                        <span>{humanizeStatus(run.status)}</span>
                      </span>
                    </div>

                    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-[13px] tabular-nums">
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
                        className={`inline-flex items-center gap-1.5 h-9 rounded-lg px-3.5 text-sm font-medium transition-colors duration-150 cursor-pointer ${
                          action.needsInput
                            ? "bg-[var(--primary)] text-white hover:bg-[var(--primary-hover)]"
                            : "bg-[var(--accent-soft)] text-[var(--accent)] hover:opacity-90"
                        }`}
                      >
                        <span>{action.label}</span>
                        <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                      </button>

                      <div className="flex flex-wrap items-center gap-1">
                        <button
                          type="button"
                          onClick={() => void togglePin(run)}
                          aria-label={run.pinned ? "Unpin brief" : "Pin brief"}
                          title={run.pinned ? "Unpin brief from top" : "Pin brief to top"}
                          className="inline-flex items-center gap-1 h-9 rounded-lg px-2 text-[13px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] cursor-pointer"
                        >
                          <Pin className="w-3.5 h-3.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                          <span>{run.pinned ? "Unpin" : "Pin"}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setRenamingId(run.run_id);
                            setRenameText(run.title);
                          }}
                          aria-label="Rename brief"
                          title="Rename this brief"
                          className="inline-flex items-center gap-1 h-9 rounded-lg px-2 text-[13px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] cursor-pointer"
                        >
                          <Pencil className="w-3.5 h-3.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                          <span>Rename</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => void duplicateRun(run)}
                          aria-label={
                            run.mode === "live_research"
                              ? "Load role and location into a new search"
                              : "Duplicate run into new thread"
                          }
                          title={
                            run.mode === "live_research"
                              ? "Load role & location into a new search"
                              : "Duplicate run into new thread"
                          }
                          className="inline-flex items-center gap-1 h-9 rounded-lg px-2 text-[13px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] cursor-pointer"
                        >
                          <CopyPlus className="w-3.5 h-3.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                          <span>{run.mode === "live_research" ? "Reuse" : "Duplicate"}</span>
                        </button>
                        <button
                          type="button"
                          onClick={(e) => void openDeletePreview(run, e.currentTarget)}
                          aria-label="Delete run"
                          title="Delete run (asks for confirmation)"
                          className="inline-flex items-center gap-1 h-9 rounded-lg px-2 text-[13px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger-ink)] cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                          <span>Delete</span>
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
            <div className="py-10 px-4 text-center border-t border-b border-[var(--hairline)] space-y-3">
              <p className="text-[15px] font-medium text-[var(--ink)]">
                {quickView === "needs_input"
                  ? "No paused runs waiting for input"
                  : hasActiveSearchFilters
                    ? "No private runs match your current filters"
                    : "No private research runs yet"}
              </p>
              <p className="text-sm text-[var(--ink-secondary)] max-w-lg mx-auto">
                {quickView === "needs_input"
                  ? "Any run paused on clarification or plan review will appear here."
                  : hasActiveSearchFilters
                    ? "Try clearing your search or status filter."
                    : "Runs you start are saved privately to your library here. You can start a new live search or open one of the completed reference briefs below."}
              </p>
              {!hasActiveSearchFilters && quickView !== "needs_input" && (
                <div className="pt-1">
                  <button
                    type="button"
                    onClick={() => onStartNewSearch()}
                    className="inline-flex items-center gap-1.5 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white text-sm font-medium px-4 transition-colors duration-150 cursor-pointer"
                  >
                    <Plus className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                    <span>Start a search</span>
                  </button>
                </div>
              )}
            </div>
          )
        )}

        {nextCursor && quickView !== "needs_input" && (
          <div className="text-center">
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadRuns(nextCursor)}
              className="h-10 rounded-lg border border-[var(--border)] px-4 text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors duration-150 cursor-pointer"
            >
              {loading ? "Loading..." : "Load more runs"}
            </button>
          </div>
        )}
      </section>

      {/* Supplied Live Sample Briefs (Always discoverable separately from private runs) */}
      {samples.length > 0 && (
        <section
          aria-labelledby="supplied-samples-heading"
          className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-5 sm:p-7 lg:p-8 space-y-5"
        >
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="prose-measure">
              <div className="flex items-center gap-2">
                <BookOpen
                  className="w-4 h-4 text-[var(--accent)] shrink-0"
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                <h2
                  id="supplied-samples-heading"
                  className="text-lg font-semibold text-[var(--ink)]"
                >
                  Supplied live sample briefs
                </h2>
                <span className="rounded-md bg-[var(--surface-subtle)] px-2 py-0.5 text-[13px] font-medium text-[var(--ink-secondary)]">
                  Read-only · Zero quota
                </span>
              </div>
              <p className="text-sm text-[var(--ink-secondary)] mt-1 leading-6">
                Genuine completed briefs captured from both live job sources. Inspect full evidence,
                run the Draft JD comparator, export PDF/Markdown/JSON, or compare side by side.
              </p>
            </div>

            {samples.length >= 2 && (
              <button
                type="button"
                onClick={onCompareSamples}
                className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] px-3.5 text-sm font-medium text-[var(--ink)] transition-colors duration-150 cursor-pointer shrink-0"
              >
                <GitCompare className="w-4 h-4 text-[var(--accent)]" strokeWidth={1.5} aria-hidden="true" />
                <span>Compare samples</span>
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {samples.map((s) => (
              <div
                key={s.sample_id}
                className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4 sm:p-5 flex flex-col justify-between gap-4"
              >
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[13px] text-[var(--ink-muted)]">
                    <span className="font-medium text-[var(--ink-secondary)]">
                      {s.source_name}
                    </span>
                    <span className="font-mono-code tabular-nums">
                      Collected {formatShortDate(s.collected_at_utc)}
                    </span>
                  </div>
                  <h3 className="text-base font-semibold text-[var(--ink)]">
                    {s.effective_role} — {s.normalized_location}
                  </h3>
                  <p className="text-sm text-[var(--ink-secondary)] leading-6 line-clamp-2">
                    {s.summary}
                  </p>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-[var(--ink-muted)] tabular-nums pt-0.5">
                    <span>{s.relevant_count} relevant ads</span>
                    <span>{s.comparable_pay_count} comparable pay</span>
                    <span>Outlook: {s.hiring_outlook}</span>
                    {s.qa_count > 0 && <span>{s.qa_count} clarification Q&amp;A</span>}
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-[var(--hairline)]">
                  <button
                    type="button"
                    onClick={() => onOpenSample(s.sample_id)}
                    className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white text-sm font-medium px-3.5 transition-colors duration-150 cursor-pointer"
                  >
                    <span>Open sample brief</span>
                    <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      onStartNewSearch({
                        role: s.effective_role,
                        location: s.normalized_location,
                      })
                    }
                    className="h-9 rounded-lg px-3 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                  >
                    Run fresh search
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
