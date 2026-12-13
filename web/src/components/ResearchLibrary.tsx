"use client";

import { CopyPlus, FolderOpen, Pencil, Pin, Search, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { RunSummaryResponse } from "@/lib/api-types";
import { formatDateTime, humanizeStatus, statusBadgeClasses } from "@/lib/format";

interface ResearchLibraryProps {
  onOpenRun: (runId: string) => void;
  onDuplicatedRun: (runId: string) => void;
}

export function ResearchLibrary({ onOpenRun, onDuplicatedRun }: ResearchLibraryProps) {
  const [query, setQuery] = useState("");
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

  const loadRuns = useCallback(
    async (cursor?: string) => {
      setLoading(true);
      setError(null);
      try {
        const res = await scoutApi.listRuns({
          q: query || undefined,
          status: statusFilter || undefined,
          mode: modeFilter || undefined,
          limit: 25,
          cursor,
        });
        setRuns((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setTotal(res.total_matching);
        setNextCursor(res.next_cursor || null);
      } catch (err) {
        setError(err instanceof ScoutApiError ? err.message : "Failed to load research library.");
      } finally {
        setLoading(false);
      }
    },
    [query, statusFilter, modeFilter]
  );

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  async function togglePin(run: RunSummaryResponse) {
    try {
      await scoutApi.updateRunMeta(run.run_id, { pinned: !run.pinned });
      await loadRuns();
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to update pin.");
    }
  }

  async function submitRename(runId: string) {
    if (!renameText.trim()) return;
    try {
      await scoutApi.updateRunMeta(runId, { title: renameText.trim() });
      setRenamingId(null);
      await loadRuns();
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to rename run.");
    }
  }

  async function duplicateRun(run: RunSummaryResponse) {
    try {
      const dup = await scoutApi.duplicateRun(run.run_id, { mode: "offline_demo" });
      onDuplicatedRun(dup.run_id);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to duplicate run.");
    }
  }

  async function openDeletePreview(runId: string) {
    try {
      const preview = await scoutApi.getDeletePreview(runId);
      setDeleteTarget(preview);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to preview deletion.");
    }
  }

  async function confirmDelete() {
    if (!deleteTarget) return;
    try {
      await scoutApi.deleteRun(deleteTarget.run_id);
      setDeleteTarget(null);
      await loadRuns();
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to delete run.");
    }
  }

  return (
    <section
      aria-labelledby="library-heading"
      className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 sm:p-8 space-y-5"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 id="library-heading" className="text-2xl font-bold text-[#0F1D3A]">
            Research library
          </h1>
          <p className="text-sm text-slate-600 mt-0.5">
            Reopen any saved brief or paused question thread with zero provider calls, or duplicate
            a prior search into a fresh thread.
          </p>
        </div>
        <span className="text-xs font-semibold text-slate-500 tabular-nums">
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
            className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2"
            aria-hidden="true"
          />
          <input
            id="lib-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter by role, city or request…"
            className="w-full rounded-lg border border-slate-300 pl-9 pr-3 py-2 text-sm text-[#0F1D3A]"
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
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#0F1D3A]"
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
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#0F1D3A]"
          >
            <option value="">All modes</option>
            <option value="offline_demo">Offline Demo</option>
            <option value="live_research">Live Research</option>
          </select>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm text-rose-900">
          {error}
        </div>
      )}

      {/* Delete confirmation box */}
      {deleteTarget && (
        <div
          role="dialog"
          aria-modal="true"
          className="rounded-xl border border-rose-300 bg-rose-50 p-4 space-y-2 text-xs text-rose-950"
        >
          <p className="font-bold text-sm">Delete &ldquo;{deleteTarget.title}&rdquo;?</p>
          <p>
            This permanently removes <strong>{deleteTarget.observations_to_remove}</strong>{" "}
            observations, <strong>{deleteTarget.revisions_to_remove}</strong> brief revision(s), and
            all LangGraph checkpoints for this thread. {deleteTarget.note}
          </p>
          <div className="flex gap-2 pt-1">
            <button
              type="button"
              onClick={confirmDelete}
              className="rounded-lg bg-rose-700 hover:bg-rose-800 text-white font-semibold px-3.5 py-1.5 cursor-pointer"
            >
              Confirm permanent deletion
            </button>
            <button
              type="button"
              onClick={() => setDeleteTarget(null)}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 font-medium text-slate-700 cursor-pointer"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {/* Runs List */}
      <div className="divide-y divide-slate-200 border border-slate-200 rounded-xl overflow-hidden">
        {runs.map((run) => (
          <div
            key={run.run_id}
            className="p-4 flex flex-col md:flex-row md:items-center justify-between gap-3 hover:bg-slate-50/70"
          >
            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                {run.pinned && (
                  <Pin className="w-3.5 h-3.5 text-[#3730A3] shrink-0" aria-label="Pinned" />
                )}
                {renamingId === run.run_id ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void submitRename(run.run_id);
                    }}
                    className="flex items-center gap-1.5"
                  >
                    <input
                      aria-label="New run title"
                      type="text"
                      value={renameText}
                      onChange={(e) => setRenameText(e.target.value)}
                      className="rounded border border-slate-300 px-2 py-1 text-sm text-[#0F1D3A]"
                    />
                    <button
                      type="submit"
                      className="rounded bg-[#3730A3] text-white text-xs px-2.5 py-1 cursor-pointer"
                    >
                      Save
                    </button>
                    <button
                      type="button"
                      onClick={() => setRenamingId(null)}
                      className="text-xs text-slate-600 px-1.5 py-1 cursor-pointer"
                    >
                      Cancel
                    </button>
                  </form>
                ) : (
                  <button
                    type="button"
                    onClick={() => onOpenRun(run.run_id)}
                    className="text-left text-sm font-bold text-[#0F1D3A] hover:text-[#3730A3] truncate cursor-pointer"
                  >
                    {run.title}
                  </button>
                )}

                <span
                  className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusBadgeClasses(
                    run.status
                  )}`}
                >
                  {humanizeStatus(run.status)}
                </span>
                <span className="rounded-full bg-slate-100 border border-slate-200 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                  {run.mode === "live_research" ? "Live" : "Offline Demo"}
                </span>
              </div>

              <p className="text-xs text-slate-600">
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

            <div className="flex flex-wrap items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => onOpenRun(run.run_id)}
                className="inline-flex items-center gap-1 rounded-lg bg-[#EEF2FF] hover:bg-indigo-100 text-[#3730A3] px-3 py-1.5 text-xs font-semibold cursor-pointer"
              >
                <FolderOpen className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Open</span>
              </button>
              <button
                type="button"
                onClick={() => void togglePin(run)}
                aria-label={run.pinned ? "Unpin brief" : "Pin brief"}
                className="rounded-lg border border-slate-300 p-1.5 text-slate-600 hover:bg-slate-100 cursor-pointer"
              >
                <Pin className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => {
                  setRenamingId(run.run_id);
                  setRenameText(run.title);
                }}
                aria-label="Rename brief"
                className="rounded-lg border border-slate-300 p-1.5 text-slate-600 hover:bg-slate-100 cursor-pointer"
              >
                <Pencil className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => void duplicateRun(run)}
                aria-label="Duplicate run into new thread"
                title="Duplicate run into new thread"
                className="rounded-lg border border-slate-300 p-1.5 text-slate-600 hover:bg-slate-100 cursor-pointer"
              >
                <CopyPlus className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => void openDeletePreview(run.run_id)}
                aria-label="Delete run"
                className="rounded-lg border border-slate-300 p-1.5 text-rose-700 hover:bg-rose-50 cursor-pointer"
              >
                <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        ))}

        {!loading && runs.length === 0 && (
          <p className="p-8 text-center text-sm text-slate-500">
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
            className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-semibold text-[#0F1D3A] hover:bg-slate-50 cursor-pointer"
          >
            {loading ? "Loading..." : "Load more runs"}
          </button>
        </div>
      )}
    </section>
  );
}
