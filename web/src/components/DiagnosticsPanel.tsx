"use client";

import { Check, Copy, Download, Link2, RefreshCw, ShieldOff } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type {
  CreateReviewerInviteResponse,
  DiagnosticsResponse,
  ReviewerInviteItem,
} from "@/lib/api-types";
import { formatDateTime } from "@/lib/format";

export function DiagnosticsPanel() {
  const [diag, setDiag] = useState<DiagnosticsResponse | null>(null);
  const [invites, setInvites] = useState<ReviewerInviteItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Owner reviewer-invite form state
  const [inviteLabel, setInviteLabel] = useState("Recruiting team review");
  const [inviteMaxRuns, setInviteMaxRuns] = useState("8");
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
      const res = await scoutApi.createReviewerInvite({
        label: inviteLabel.trim() || "Recruiting team review",
        max_live_runs: Math.max(1, Math.min(100, Number(inviteMaxRuns) || 8)),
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

          {/* Owner-managed Hosted Reviewer Invitations */}
          <div className="pt-6 border-t border-[var(--hairline)] space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="font-medium text-sm text-[var(--ink)] inline-flex items-center gap-2">
                  <Link2 className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
                  <span>Hosted reviewer invitations</span>
                </h2>
                <p className="mt-1 text-xs text-[var(--ink-secondary)] leading-5">
                  Generate an expiring, revocable link with a shared live-run cap. Each opener gets
                  an isolated reviewer session with no owner login, diagnostics, or admin access.
                </p>
              </div>
            </div>

            {inviteError && (
              <div
                role="alert"
                className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3 text-xs text-[var(--danger-ink)]"
              >
                {inviteError}
              </div>
            )}

            <form
              onSubmit={(e) => void handleCreateInvite(e)}
              className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-end rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4 text-xs"
            >
              <div className="sm:col-span-5">
                <label
                  htmlFor="invite-label"
                  className="block font-medium text-[var(--ink-secondary)] mb-1.5"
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
                  className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-xs text-[var(--ink)]"
                />
              </div>
              <div className="sm:col-span-2">
                <label
                  htmlFor="invite-max-runs"
                  className="block font-medium text-[var(--ink-secondary)] mb-1.5"
                >
                  Live runs cap
                </label>
                <input
                  id="invite-max-runs"
                  type="number"
                  min={1}
                  max={100}
                  value={inviteMaxRuns}
                  onChange={(e) => setInviteMaxRuns(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-xs tabular-nums text-[var(--ink)]"
                />
              </div>
              <div className="sm:col-span-2">
                <label
                  htmlFor="invite-ttl"
                  className="block font-medium text-[var(--ink-secondary)] mb-1.5"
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
                  className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-xs tabular-nums text-[var(--ink)]"
                />
              </div>
              <div className="sm:col-span-3">
                <button
                  type="submit"
                  disabled={creatingInvite}
                  className="w-full h-9 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-50 text-white font-medium text-xs px-3 transition-colors duration-150 cursor-pointer"
                >
                  {creatingInvite ? "Creating..." : "Create reviewer link"}
                </button>
              </div>
            </form>

            {createdInvite && (
              <div className="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 p-4 space-y-2 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-[var(--ink)]">
                    One-time reviewer link (copy now — raw token is never shown again)
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleCopyInviteUrl(createdInvite.invite_url)}
                    className="inline-flex items-center gap-1.5 h-7 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] cursor-pointer"
                  >
                    {copiedUrl ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-[var(--positive-ink)]" strokeWidth={1.75} />
                        <span>Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5 text-[var(--ink-muted)]" strokeWidth={1.5} />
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
                  className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 font-mono-code text-xs text-[var(--ink)]"
                />
                {!createdInvite.reviewer_invites_enabled && (
                  <p className="text-[var(--warn-ink)]">
                    Reviewer entry is currently disabled (<code>SCOUT_REVIEWER_INVITES_ENABLED=false</code>). Enable it in hosted settings before sharing this link.
                  </p>
                )}
              </div>
            )}

            {invites.length > 0 ? (
              <div className="overflow-x-auto rounded-xl border border-[var(--hairline)]">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[var(--canvas)] text-[var(--ink-muted)] border-b border-[var(--hairline)]">
                    <tr>
                      <th className="py-2.5 px-3 font-medium">Label</th>
                      <th className="py-2.5 px-3 font-medium">Status</th>
                      <th className="py-2.5 px-3 font-medium">Live budget</th>
                      <th className="py-2.5 px-3 font-medium">Sessions</th>
                      <th className="py-2.5 px-3 font-medium">Expires</th>
                      <th className="py-2.5 px-3 font-medium text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--hairline)] tabular-nums">
                    {invites.map((inv) => (
                      <tr key={inv.invite_id}>
                        <td className="py-2.5 px-3 font-medium text-[var(--ink)]">
                          {inv.label}
                          <span className="block font-mono-code text-[11px] font-normal text-[var(--ink-muted)]">
                            {inv.invite_id}
                          </span>
                        </td>
                        <td className="py-2.5 px-3">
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
                        <td className="py-2.5 px-3 font-mono-code text-[var(--ink)]">
                          {inv.live_runs_used}/{inv.max_live_runs} used
                        </td>
                        <td className="py-2.5 px-3 font-mono-code text-[var(--ink-secondary)]">
                          {inv.sessions_created}/{inv.max_sessions}
                        </td>
                        <td className="py-2.5 px-3 text-[var(--ink-secondary)]">
                          {formatDateTime(inv.expires_at_utc)}
                        </td>
                        <td className="py-2.5 px-3 text-right">
                          {inv.status === "active" ? (
                            <button
                              type="button"
                              disabled={revokingId === inv.invite_id}
                              onClick={() => void handleRevokeInvite(inv.invite_id)}
                              className="inline-flex items-center gap-1 h-7 rounded-md border border-[var(--danger-border)] bg-[var(--danger-bg)] px-2.5 text-xs font-medium text-[var(--danger-ink)] hover:opacity-90 disabled:opacity-50 cursor-pointer"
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
              <p className="text-xs text-[var(--ink-muted)]">
                No reviewer invitations created yet. You can also manage them from the terminal via{" "}
                <code className="font-mono-code">uv run scout reviewer create</code>.
              </p>
            )}
          </div>
        </>
      )}
    </section>
  );
}
