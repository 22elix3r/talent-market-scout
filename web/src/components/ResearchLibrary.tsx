"use client";

import { CopyPlus, FolderOpen, Pencil, Pin, Search, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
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

export function ResearchLibrary({ onOpenRun, onDuplicatedRun }: ResearchLibraryProps) {
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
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

  const loadRuns = useCallback(
    async (cursor?: string) => {
      setLoading(true);
      setError(null);
      try {
        const res = await scoutApi.listRuns({
          q: debouncedQuery || undefined,
          status: statusFilter || undefined,
          mode: modeFilter || undefined,
          limit: 25,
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
    [debouncedQuery, statusFilter, modeFilter]
  );

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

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

  return (
    <section
      aria-labelledby="library-heading"
      className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 space-y-6"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <h1
            id="library-heading"
            className="text-2xl font-medium text-[var(--ink)] tracking-[-0.02em]"
          >
            Research library
          </h1>
          <p className="text-sm text-[var(--ink-secondary)] mt-1">
            Reopen any saved brief or paused question thread with zero provider calls, or duplicate
            a prior search into a fresh thread.
          </p>
        </div>
        <span className="text-xs font-mono-code text-[var(--ink-muted)] tabular-nums">
          {total} saved run{total === 1 ? "" : "s"}
        </span>
      </div>

      {/* Filters */}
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
            onChange={(e) => setStatusFilter(e.target.value)}
            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
          >
            <option value="">All statuses</option>
            <option value="completed">Completed</option>
            <option value="awaiting_answers">Needs clarification</option>
            <option value="awaiting_approval">Review plan</option>
            <option value="partial">Partial data</option>
            <option value="insufficient_evidence">Insufficient evidence</option>
            <option value="retryable_error">Retryable error</option>
            <option value="failed">Failed</option>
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

      {/* Clean Flat Hairline-Divided Runs List (no boxed pills per row) */}
      <div className="divide-y divide-[var(--hairline)] border-t border-b border-[var(--hairline)]">
        {runs.map((run) => (
          <div
            key={run.run_id}
            className="py-4 flex flex-col md:flex-row md:items-center justify-between gap-3"
          >
            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                {run.pinned && (
                  <Pin
                    className="w-4 h-4 text-[var(--accent)] shrink-0"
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
                    className="flex items-center gap-2"
                  >
                    <input
                      aria-label="New run title"
                      type="text"
                      value={renameText}
                      onChange={(e) => setRenameText(e.target.value)}
                      className="h-8 rounded-lg border border-[var(--border)] px-2.5 text-sm text-[var(--ink)]"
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
                    className="text-left text-sm font-medium text-[var(--ink)] hover:text-[var(--accent)] truncate transition-colors duration-150 cursor-pointer"
                  >
                    {run.title}
                  </button>
                )}

                <span
                  className={`inline-flex items-center gap-1.5 text-xs ${statusTextClasses(
                    run.status
                  )}`}
                >
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${statusDotClasses(run.status)}`}
                    aria-hidden="true"
                  />
                  <span>{humanizeStatus(run.status)}</span>
                </span>

                <span className="text-xs text-[var(--ink-muted)]">
                  {run.mode === "live_research" ? "Live" : "Offline Demo"}
                </span>
              </div>

              <p className="text-xs text-[var(--ink-muted)] tabular-nums">
                {run.effective_role || run.request_text}
                {run.normalized_location ? ` · ${run.normalized_location}` : ""}
                {run.relevant_count !== null && run.relevant_count !== undefined
                  ? ` · ${run.relevant_count} relevant ads`
                  : ""}
                {run.hiring_outlook ? ` · ${run.hiring_outlook}` : ""}
                {" · "}
                {formatDateTime(run.created_at_utc)}
                {run.parent_run_id ? ` · duplicated from ${run.parent_run_id.slice(0, 12)}` : ""}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-1 shrink-0">
              <button
                type="button"
                onClick={() => onOpenRun(run.run_id)}
                className="inline-flex items-center gap-1.5 h-8 rounded-lg px-2.5 text-xs font-medium text-[var(--accent)] hover:bg-[var(--accent-soft)] transition-colors duration-150 cursor-pointer"
              >
                <FolderOpen className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                <span>Open</span>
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
          </div>
        ))}

        {!loading && runs.length === 0 && (
          <p className="py-10 text-center text-sm text-[var(--ink-muted)]">
            No matching runs yet. Start a search from the Workspace tab to build your library.
          </p>
        )}
      </div>

      {nextCursor && (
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
