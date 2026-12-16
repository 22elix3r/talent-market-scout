"use client";

import { Check, ChevronDown, Copy, Download, Link2, RefreshCw, ShieldOff } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { type PublicConfigResponse, ScoutApiError, scoutApi } from "@/lib/api-client";
import type {
  CreateReviewerInviteResponse,
  DiagnosticsResponse,
  ReviewerInviteItem,
} from "@/lib/api-types";
import { formatDateTime } from "@/lib/format";

interface DiagnosticsPanelProps {
  config?: PublicConfigResponse | null;
}

export function DiagnosticsPanel({ config = null }: DiagnosticsPanelProps) {
  const [diag, setDiag] = useState<DiagnosticsResponse | null>(null);
  const [invites, setInvites] = useState<ReviewerInviteItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Owner reviewer-invite form state
  const [inviteLabel, setInviteLabel] = useState("Recruiting team review");
  const [inviteMaxRuns, setInviteMaxRuns] = useState("0");
  const [inviteTtlHours, setInviteTtlHours] = useState("168");
  const [creatingInvite, setCreatingInvite] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [createdInvite, setCreatedInvite] = useState<CreateReviewerInviteResponse | null>(null);
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [inviteError, setInviteError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [res, invRes] = await Promise.all([
        scoutApi.getDiagnostics(),
        scoutApi.listReviewerInvites().catch(() => [] as ReviewerInviteItem[]),
      ]);
      setDiag(res);
      setInvites(invRes);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to load diagnostics");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleCreateInvite(e: React.FormEvent) {
    e.preventDefault();
    setCreatingInvite(true);
    setInviteError(null);
    setCopiedUrl(false);
    try {
      const parsedMaxRuns = Number(inviteMaxRuns);
      const res = await scoutApi.createReviewerInvite({
        label: inviteLabel.trim() || "Recruiting team review",
        max_live_runs: Number.isFinite(parsedMaxRuns)
          ? Math.max(0, Math.min(10000, Math.trunc(parsedMaxRuns)))
          : 0,
        ttl_hours: Math.max(1, Math.min(720, Number(inviteTtlHours) || 168)),
        max_sessions: 25,
      });
      setCreatedInvite(res);
      setInvites((prev) => [res.invite, ...prev]);
    } catch (err) {
      setInviteError(
        err instanceof ScoutApiError ? err.message : "Failed to create reviewer invitation"
      );
    } finally {
      setCreatingInvite(false);
    }
  }

  async function handleRevokeInvite(inviteId: string) {
    setRevokingId(inviteId);
    setInviteError(null);
    try {
      const updated = await scoutApi.revokeReviewerInvite(inviteId);
      setInvites((prev) => prev.map((it) => (it.invite_id === inviteId ? updated : it)));
    } catch (err) {
      setInviteError(err instanceof ScoutApiError ? err.message : "Failed to revoke invitation");
    } finally {
      setRevokingId(null);
    }
  }

  async function handleCopyInviteUrl(url: string) {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedUrl(true);
      setTimeout(() => setCopiedUrl(false), 2000);
    } catch {
      // Fallback: user can still copy directly from input
    }
  }

  const liveCfg = (diag?.mode_config?.live_research ?? config?.modes.live_research ?? null) as {
    enabled?: boolean;
    llm_credentials_configured?: boolean;
    llm_provider?: string;
    model_id?: string;
    fallback_model_id?: string | null;
    default_live_provider?: string;
    destinations?: { provider: string; endpoint: string; fields_sent?: string[] }[];
    limits?: {
      max_rows_per_run?: number;
      max_model_calls_per_run?: number;
      max_run_cost_usd?: number;
      max_daily_cost_usd?: number;
    };
    providers?: Record<
      string,
      {
        display_name?: string;
        credentials_configured?: boolean;
        ready?: boolean;
      }
    >;
  } | null;

  return (
    <div className="space-y-6">
      {/* Section 1: System Health & Live Provider Readiness */}
      <section
        aria-labelledby="diag-heading"
        className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-5 sm:p-7 lg:p-8 space-y-6"
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="prose-measure">
            <h1
              id="diag-heading"
              className="text-2xl font-semibold text-[var(--ink)] tracking-[-0.02em]"
            >
              System diagnostics &amp; access
            </h1>
            <p className="text-[15px] text-[var(--ink-secondary)] mt-1 leading-6">
              Service health, live provider readiness, and hosted reviewer link management.
              Technical endpoints, model IDs, and stage metrics are available below.
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => void load()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors duration-150 cursor-pointer"
            >
              <RefreshCw className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3.5 text-sm text-[var(--danger-ink)]"
          >
            {error}
          </div>
        )}

        {diag && (
          <>
            {/* 4-Column Health Overview Strip */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--hairline)] border-t border-b border-[var(--hairline)] tabular-nums">
              <div className="py-4 sm:pr-5">
                <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                  Database &amp; migrations
                </span>
                <p className="mt-2 flex items-center gap-2 text-xl font-semibold text-[var(--ink)]">
                  <span
                    className={`w-2.5 h-2.5 rounded-full ${
                      diag.database_ready ? "bg-[var(--positive-ink)]" : "bg-[var(--danger-ink)]"
                    }`}
                    aria-hidden="true"
                  />
                  <span>{diag.database_ready ? "Ready" : "Unavailable"}</span>
                </p>
                <span className="mt-1.5 block text-[13px] font-mono-code text-[var(--ink-muted)]">
                  {diag.migration_head}
                </span>
              </div>

              <div className="py-4 sm:px-5">
                <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                  Background worker
                </span>
                <p className="mt-2 flex items-center gap-2 text-xl font-semibold text-[var(--ink)]">
                  <span
                    className={`w-2.5 h-2.5 rounded-full ${
                      diag.worker_alive ? "bg-[var(--positive-ink)]" : "bg-[var(--warn-ink)]"
                    }`}
                    aria-hidden="true"
                  />
                  <span>{diag.worker_alive ? "Healthy" : "Idle / Offline"}</span>
                </p>
                <span className="mt-1.5 block text-[13px] text-[var(--ink-muted)]">
                  Active {diag.worker_active_jobs} · {formatDateTime(diag.worker_last_heartbeat_utc)}
                </span>
              </div>

              <div className="py-4 sm:px-5">
                <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                  Job queue
                </span>
                <p className="mt-2 text-xl font-semibold text-[var(--ink)]">
                  {diag.queue_depth} queued
                </p>
                <span className="mt-1.5 block text-[13px] text-[var(--ink-muted)]">
                  Oldest{" "}
                  {diag.oldest_queued_seconds !== null && diag.oldest_queued_seconds !== undefined
                    ? `${diag.oldest_queued_seconds}s`
                    : "None"}
                </span>
              </div>

              <div className="py-4 sm:pl-5">
                <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                  Storage &amp; runs
                </span>
                <p className="mt-2 text-xl font-semibold text-[var(--ink)]">
                  {(diag.free_disk_mb / 1024).toFixed(1)} GB free
                </p>
                <span className="mt-1.5 block text-[13px] text-[var(--ink-muted)]">
                  {diag.total_runs} runs ({diag.active_runs} active)
                </span>
              </div>
            </div>

            {/* Live Provider Readiness */}
            {liveCfg && (
              <div className="space-y-3">
                <h2 className="text-base font-semibold text-[var(--ink)]">
                  Live provider readiness
                </h2>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
                  <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] px-4 py-3.5">
                    <span className="block text-[13px] text-[var(--ink-muted)]">
                      Language model provider
                    </span>
                    <p className="mt-1 text-sm font-semibold text-[var(--ink)]">
                      {liveCfg.llm_provider ?? "auto"} ·{" "}
                      <span
                        className={
                          liveCfg.llm_credentials_configured
                            ? "text-[var(--positive-ink)]"
                            : "text-[var(--ink-muted)]"
                        }
                      >
                        {liveCfg.llm_credentials_configured ? "Configured" : "Not configured"}
                      </span>
                    </p>
                  </div>
                  {Object.entries(liveCfg.providers ?? {}).map(([pid, info]) => (
                    <div
                      key={pid}
                      className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] px-4 py-3.5"
                    >
                      <span className="block text-[13px] text-[var(--ink-muted)]">
                        {info.display_name ?? pid}
                        {liveCfg.default_live_provider === pid ? " (default)" : ""}
                      </span>
                      <p className="mt-1 text-sm font-semibold text-[var(--ink)]">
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
                              ? "Key set (waiting on live flag / LLM)"
                              : "Key not configured"}
                        </span>
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </section>

      {/* Section 2: Prioritized Hosted Reviewer Invitations */}
      <section
        aria-labelledby="invites-heading"
        className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-5 sm:p-7 lg:p-8 space-y-5"
      >
        <div className="prose-measure">
          <h2
            id="invites-heading"
            className="text-lg font-semibold text-[var(--ink)] inline-flex items-center gap-2"
          >
            <Link2 className="w-4 h-4 text-[var(--accent)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Hosted reviewer invitations</span>
          </h2>
          <p className="mt-1 text-sm text-[var(--ink-secondary)] leading-6">
            Create an expiring, revocable link with a shared live-run cap. Each reviewer opens into
            an isolated session with the two completed live sample briefs and zero owner/admin
            access.
          </p>
        </div>

        {inviteError && (
          <div
            role="alert"
            className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3.5 text-sm text-[var(--danger-ink)]"
          >
            {inviteError}
          </div>
        )}

        <form
          onSubmit={(e) => void handleCreateInvite(e)}
          className="grid grid-cols-1 sm:grid-cols-12 gap-3.5 items-end rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4"
        >
          <div className="sm:col-span-5">
            <label
              htmlFor="invite-label"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Invitation label
            </label>
            <input
              id="invite-label"
              type="text"
              required
              minLength={2}
              maxLength={120}
              value={inviteLabel}
              onChange={(e) => setInviteLabel(e.target.value)}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)]"
            />
          </div>
          <div className="sm:col-span-2">
            <label
              htmlFor="invite-max-runs"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Live runs cap (0 = ∞)
            </label>
            <input
              id="invite-max-runs"
              type="number"
              min={0}
              max={10000}
              value={inviteMaxRuns}
              onChange={(e) => setInviteMaxRuns(e.target.value)}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm tabular-nums text-[var(--ink)]"
            />
          </div>
          <div className="sm:col-span-2">
            <label
              htmlFor="invite-ttl"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Expires (hours)
            </label>
            <input
              id="invite-ttl"
              type="number"
              min={1}
              max={720}
              value={inviteTtlHours}
              onChange={(e) => setInviteTtlHours(e.target.value)}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm tabular-nums text-[var(--ink)]"
            />
          </div>
          <div className="sm:col-span-3">
            <button
              type="submit"
              disabled={creatingInvite}
              className="w-full h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-50 text-white font-medium text-sm px-4 transition-colors duration-150 cursor-pointer"
            >
              {creatingInvite ? "Creating..." : "Create reviewer link"}
            </button>
          </div>
        </form>

        {createdInvite && (
          <div className="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 p-4 space-y-2.5 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-[var(--ink)]">
                One-time reviewer link (copy now — raw token is never shown again)
              </span>
              <button
                type="button"
                onClick={() => void handleCopyInviteUrl(createdInvite.invite_url)}
                className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] cursor-pointer"
              >
                {copiedUrl ? (
                  <>
                    <Check className="w-4 h-4 text-[var(--positive-ink)]" strokeWidth={1.75} />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} />
                    <span>Copy link</span>
                  </>
                )}
              </button>
            </div>
            <input
              type="text"
              readOnly
              value={createdInvite.invite_url}
              aria-label="Generated reviewer invitation URL"
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 font-mono-code text-[13px] text-[var(--ink)]"
            />
            {!createdInvite.reviewer_invites_enabled && (
              <p className="text-[13px] text-[var(--warn-ink)]">
                Reviewer entry is currently disabled (
                <code className="font-mono-code">SCOUT_REVIEWER_INVITES_ENABLED=false</code>).
                Enable it in hosted settings before sharing this link.
              </p>
            )}
          </div>
        )}

        {invites.length > 0 ? (
          <div className="overflow-x-auto rounded-xl border border-[var(--hairline)]">
            <table className="w-full text-left text-sm">
              <thead className="bg-[var(--canvas)] text-[13px] text-[var(--ink-muted)] border-b border-[var(--hairline)]">
                <tr>
                  <th className="py-3 px-4 font-medium">Label</th>
                  <th className="py-3 px-4 font-medium">Status</th>
                  <th className="py-3 px-4 font-medium">Live budget</th>
                  <th className="py-3 px-4 font-medium">Sessions</th>
                  <th className="py-3 px-4 font-medium">Expires</th>
                  <th className="py-3 px-4 font-medium text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--hairline)] tabular-nums">
                {invites.map((inv) => (
                  <tr key={inv.invite_id}>
                    <td className="py-3 px-4 font-medium text-[var(--ink)]">
                      {inv.label}
                      <span className="block font-mono-code text-[13px] font-normal text-[var(--ink-muted)]">
                        {inv.invite_id}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={
                          inv.status === "active"
                            ? "text-[var(--positive-ink)] font-medium"
                            : inv.status === "revoked"
                              ? "text-[var(--danger-ink)] font-medium"
                              : "text-[var(--ink-muted)]"
                        }
                      >
                        {inv.status}
                      </span>
                    </td>
                    <td className="py-3 px-4 font-mono-code text-[13px] text-[var(--ink)]">
                      {inv.max_live_runs <= 0
                        ? `${inv.live_runs_used} used · Unlimited`
                        : `${inv.live_runs_used}/${inv.max_live_runs} used`}
                    </td>
                    <td className="py-3 px-4 font-mono-code text-[13px] text-[var(--ink-secondary)]">
                      {inv.sessions_created}/{inv.max_sessions}
                    </td>
                    <td className="py-3 px-4 text-[13px] text-[var(--ink-secondary)]">
                      {formatDateTime(inv.expires_at_utc)}
                    </td>
                    <td className="py-3 px-4 text-right">
                      {inv.status === "active" ? (
                        <button
                          type="button"
                          disabled={revokingId === inv.invite_id}
                          onClick={() => void handleRevokeInvite(inv.invite_id)}
                          className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--danger-border)] bg-[var(--danger-bg)] px-3 text-[13px] font-medium text-[var(--danger-ink)] hover:opacity-90 disabled:opacity-50 cursor-pointer"
                        >
                          <ShieldOff className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                          <span>{revokingId === inv.invite_id ? "Revoking..." : "Revoke"}</span>
                        </button>
                      ) : (
                        <span className="text-[var(--ink-muted)]">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-sm text-[var(--ink-muted)]">
            No reviewer invitations created yet. You can also manage them via{" "}
            <code className="font-mono-code text-[13px]">uv run scout reviewer create</code>.
          </p>
        )}
      </section>

      {/* Section 3: Collapsible Advanced Technical Details (endpoints, model IDs, latencies, usage, bundle) */}
      {diag && (
        <details className="group bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] overflow-hidden">
          <summary className="list-none flex items-center justify-between gap-4 px-5 sm:px-7 lg:px-8 py-5 cursor-pointer hover:bg-[var(--canvas)] transition-colors duration-150">
            <div>
              <h2 className="text-base font-semibold text-[var(--ink)]">
                Advanced technical details
              </h2>
              <p className="text-[13px] text-[var(--ink-muted)] mt-0.5">
                Active model IDs, outbound API endpoints, stage latencies, token accounting, and
                redacted support bundle.
              </p>
            </div>
            <ChevronDown
              className="w-5 h-5 text-[var(--ink-muted)] transition-transform duration-150 group-open:rotate-180 shrink-0"
              strokeWidth={1.5}
              aria-hidden="true"
            />
          </summary>

          <div className="px-5 sm:px-7 lg:px-8 pb-7 pt-2 border-t border-[var(--hairline)] space-y-6 text-sm">
            {/* Endpoints & Model IDs */}
            {liveCfg && (
              <div className="space-y-3 pt-4">
                <h3 className="font-semibold text-[var(--ink)]">
                  Configured models, endpoints &amp; ceilings
                </h3>
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4 space-y-2 text-[13px]">
                    <p className="font-semibold text-[var(--ink)]">Model configuration</p>
                    <p className="text-[var(--ink-secondary)]">
                      Primary model:{" "}
                      <code className="font-mono-code text-[var(--ink)]">
                        {liveCfg.model_id || "—"}
                      </code>
                    </p>
                    {liveCfg.fallback_model_id && (
                      <p className="text-[var(--ink-secondary)]">
                        Fallback model:{" "}
                        <code className="font-mono-code text-[var(--ink)]">
                          {liveCfg.fallback_model_id}
                        </code>
                      </p>
                    )}
                    {liveCfg.limits && (
                      <p className="text-[var(--ink-muted)] tabular-nums">
                        Ceilings: {liveCfg.limits.max_rows_per_run} rows/run ·{" "}
                        {liveCfg.limits.max_model_calls_per_run} model calls/run · $
                        {Number(liveCfg.limits.max_run_cost_usd ?? 0).toFixed(2)}/run · $
                        {Number(liveCfg.limits.max_daily_cost_usd ?? 0).toFixed(2)}/day
                      </p>
                    )}
                  </div>

                  {liveCfg.destinations && liveCfg.destinations.length > 0 && (
                    <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4 space-y-2 text-[13px]">
                      <p className="font-semibold text-[var(--ink)]">Outbound endpoints</p>
                      <ul className="space-y-1.5">
                        {liveCfg.destinations.map((d) => (
                          <li key={`${d.provider}-${d.endpoint}`} className="text-[var(--ink-secondary)]">
                            <span className="font-medium text-[var(--ink)]">{d.provider}:</span>{" "}
                            <code className="font-mono-code break-all text-[var(--ink-muted)]">
                              {d.endpoint}
                            </code>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Stage Latencies + Usage Accounting */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-8 text-[13px]">
              <div className="space-y-3">
                <h3 className="font-semibold text-sm text-[var(--ink)]">
                  Average latency by stage (ms)
                </h3>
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
                <h3 className="font-semibold text-sm text-[var(--ink)]">
                  Usage &amp; quality counters
                </h3>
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

            <div className="pt-4 border-t border-[var(--hairline)] flex flex-wrap items-center justify-between gap-3">
              <span className="text-[13px] text-[var(--ink-muted)]">
                Diagnostics bundle strips secrets, tokens, and session cookies before export.
              </span>
              <a
                href="/api/v1/diagnostics/bundle"
                download
                className="inline-flex items-center gap-2 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] text-[var(--ink)] px-3.5 text-sm font-medium transition-colors duration-150"
              >
                <Download className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
                <span>Download redacted bundle</span>
              </a>
            </div>
          </div>
        </details>
      )}
    </div>
  );
}
