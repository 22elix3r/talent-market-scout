"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AuthGate } from "@/components/AuthGate";
import { BriefView } from "@/components/BriefView";
import { ClarificationPanel } from "@/components/ClarificationPanel";
import { CompareBriefs } from "@/components/CompareBriefs";
import { DiagnosticsPanel } from "@/components/DiagnosticsPanel";
import { EvidenceDrawer } from "@/components/EvidenceDrawer";
import { ExportModal } from "@/components/ExportModal";
import { PlanReviewPanel } from "@/components/PlanReviewPanel";
import { PreferencesPanel } from "@/components/PreferencesPanel";
import { RequestForm } from "@/components/RequestForm";
import { ResearchLibrary } from "@/components/ResearchLibrary";
import { ResearchProgress } from "@/components/ResearchProgress";
import { type NavTab, TopBar } from "@/components/TopBar";
import {
  type PublicConfigResponse,
  ScoutApiError,
  scoutApi,
  setCsrfToken,
} from "@/lib/api-client";
import type {
  AuthStatusResponse,
  CreateRunRequest,
  MarketBrief,
  PlanEdit,
  PreferenceSet,
  RunDetailResponse,
  RunEventPayload,
} from "@/lib/api-types";

function getRunIdFromUrl(): string | null {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.search);
  return params.get("run");
}

function setRunIdInUrl(runId: string | null): void {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  if (runId) {
    url.searchParams.set("run", runId);
  } else {
    url.searchParams.delete("run");
  }
  window.history.replaceState({}, "", url.toString());
}

export default function ScoutWorkspacePage() {
  const [auth, setAuth] = useState<AuthStatusResponse | null>(null);
  const [config, setConfig] = useState<PublicConfigResponse | null>(null);
  const [preferences, setPreferences] = useState<PreferenceSet | null>(null);
  const [activeTab, setActiveTab] = useState<NavTab>("workspace");

  // Active run workspace state
  const [activeRun, setActiveRun] = useState<RunDetailResponse | null>(null);
  const [activeBrief, setActiveBrief] = useState<MarketBrief | null>(null);
  const [selectedRevision, setSelectedRevision] = useState<number>(1);
  const [events, setEvents] = useState<RunEventPayload[]>([]);
  const [streamMode, setStreamMode] = useState<"sse" | "polling" | "disconnected">("sse");
  const [draftRequestText, setDraftRequestText] = useState<string>("");

  const [submitting, setSubmitting] = useState(false);
  const [approving, setApproving] = useState(false);
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);

  // Evidence Drawer (signature interaction) + focus return ref
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedFactId, setSelectedFactId] = useState<string | null>(null);
  const lastTriggerRef = useRef<HTMLElement | null>(null);

  // Export & Client Handoff modal
  const [exportModalOpen, setExportModalOpen] = useState(false);

  const loadRun = useCallback(async (runId: string) => {
    try {
      const detail = await scoutApi.getRun(runId);
      setActiveRun(detail);
      setEvents(detail.progress_events || []);
      if (detail.latest_brief) {
        setActiveBrief(detail.latest_brief);
        setSelectedRevision(detail.latest_brief.metadata.revision_number);
      } else {
        setActiveBrief(null);
      }
      setRunIdInUrl(runId);
      setWorkspaceError(null);
    } catch (err) {
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Failed to load run.");
    }
  }, []);

  // Bootstrap auth, public config, preferences & deep-linked ?run=<id>
  useEffect(() => {
    let cancelled = false;
    Promise.all([scoutApi.getAuthStatus(), scoutApi.getConfig()])
      .then(async ([authRes, cfgRes]) => {
        if (cancelled) return;
        setAuth(authRes);
        setConfig(cfgRes);
        setCsrfToken(authRes.csrf_token || null);
        if (authRes.authenticated) {
          const prefs = await scoutApi.getPreferences().catch(() => null);
          if (!cancelled && prefs) setPreferences(prefs);
          const urlRunId = getRunIdFromUrl();
          if (!cancelled && urlRunId) {
            await loadRun(urlRunId);
          }
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAuth({ owner_initialized: true, authenticated: false });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [loadRun]);

  // Live SSE progress subscription with automatic polling fallback when run is active
  useEffect(() => {
    if (!auth?.authenticated || !activeRun) return;
    if (activeRun.status !== "queued" && activeRun.status !== "running") return;

    const runId = activeRun.run_id;
    let lastSeq = events.length > 0 ? events[events.length - 1].seq : 0;
    let closed = false;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let es: EventSource | null = null;

    const startPollingFallback = () => {
      if (closed || pollTimer) return;
      setStreamMode("polling");
      pollTimer = setInterval(async () => {
        if (closed) return;
        try {
          const fresh = await scoutApi.getRun(runId);
          if (closed) return;
          setActiveRun(fresh);
          setEvents(fresh.progress_events || []);
          if (fresh.latest_brief) {
            setActiveBrief(fresh.latest_brief);
            setSelectedRevision(fresh.latest_brief.metadata.revision_number);
          }
          if (fresh.status !== "queued" && fresh.status !== "running") {
            if (pollTimer) clearInterval(pollTimer);
          }
        } catch {
          setStreamMode("disconnected");
        }
      }, 900);
    };

    try {
      es = new EventSource(`/api/v1/runs/${encodeURIComponent(runId)}/events?after_seq=${lastSeq}`);
      setStreamMode("sse");

      es.addEventListener("stage", (ev) => {
        if (closed) return;
        try {
          const parsed = JSON.parse((ev as MessageEvent).data) as RunEventPayload;
          lastSeq = Math.max(lastSeq, parsed.seq);
          setEvents((prev) =>
            prev.some((p) => p.seq === parsed.seq) ? prev : [...prev, parsed]
          );
        } catch {
          // ignore malformed event frame
        }
      });

      es.addEventListener("status", () => {
        if (closed) return;
        es?.close();
        void loadRun(runId);
      });

      es.onerror = () => {
        es?.close();
        startPollingFallback();
      };
    } catch {
      startPollingFallback();
    }

    return () => {
      closed = true;
      es?.close();
      if (pollTimer) clearInterval(pollTimer);
    };
    // Intentionally keyed on run_id + status + version so each new transition opens fresh stream
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth?.authenticated, activeRun?.run_id, activeRun?.status, activeRun?.version, loadRun]);

  async function handleAuthenticated(status: AuthStatusResponse) {
    setAuth(status);
    setCsrfToken(status.csrf_token || null);
    const prefs = await scoutApi.getPreferences().catch(() => null);
    if (prefs) setPreferences(prefs);
    const urlRunId = getRunIdFromUrl();
    if (urlRunId) {
      await loadRun(urlRunId);
    }
  }

  async function handleLogout() {
    await scoutApi.logout().catch(() => {});
    setCsrfToken(null);
    setAuth({ owner_initialized: true, authenticated: false });
    setActiveRun(null);
    setActiveBrief(null);
    setDrawerOpen(false);
  }

  async function handleCreateRun(payload: CreateRunRequest) {
    setSubmitting(true);
    setWorkspaceError(null);
    setDraftRequestText(payload.request_text);
    setDrawerOpen(false);
    setSelectedFactId(null);
    try {
      const detail = await scoutApi.createRun(payload);
      setActiveRun(detail);
      setActiveBrief(null);
      setEvents(detail.progress_events || []);
      setRunIdInUrl(detail.run_id);
      setActiveTab("workspace");
    } catch (err) {
      setWorkspaceError(
        err instanceof ScoutApiError
          ? `${err.message} ${err.recoveryAction}`
          : "Could not create research run."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResumeAnswers(answers: Record<string, string>) {
    if (!activeRun || !activeRun.pending_interrupt_id) return;
    setSubmitting(true);
    setWorkspaceError(null);
    try {
      const updated = await scoutApi.resumeRun(activeRun.run_id, {
        expected_version: activeRun.version,
        interrupt_id: activeRun.pending_interrupt_id,
        answers,
        idempotency_key: `ans_${activeRun.run_id}_${activeRun.version}`,
      });
      setActiveRun(updated);
      setEvents(updated.progress_events || []);
    } catch (err) {
      setWorkspaceError(
        err instanceof ScoutApiError ? `${err.message} ${err.recoveryAction}` : "Resume failed."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResumePlan(edit: PlanEdit) {
    if (!activeRun || !activeRun.pending_interrupt_id) return;
    setSubmitting(true);
    setWorkspaceError(null);
    try {
      const updated = await scoutApi.resumeRun(activeRun.run_id, {
        expected_version: activeRun.version,
        interrupt_id: activeRun.pending_interrupt_id,
        plan_edit: edit,
        idempotency_key: `plan_${activeRun.run_id}_${activeRun.version}`,
      });
      setActiveRun(updated);
      setEvents(updated.progress_events || []);
    } catch (err) {
      setWorkspaceError(
        err instanceof ScoutApiError ? `${err.message} ${err.recoveryAction}` : "Plan update failed."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCancelRun() {
    if (!activeRun) return;
    try {
      const updated = await scoutApi.cancelRun(activeRun.run_id);
      setActiveRun(updated);
      setEvents(updated.progress_events || []);
    } catch (err) {
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Cancel failed.");
    }
  }

  async function handleRetryRun(ackCost: boolean) {
    if (!activeRun) return;
    try {
      const updated = await scoutApi.retryRun(activeRun.run_id, {
        expected_version: activeRun.version,
        acknowledge_additional_cost: ackCost,
        idempotency_key: `retry_${activeRun.run_id}_${activeRun.version}`,
      });
      setActiveRun(updated);
      setEvents(updated.progress_events || []);
    } catch (err) {
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Retry failed.");
    }
  }

  async function handleSelectRevision(rev: number) {
    if (!activeRun) return;
    setSelectedRevision(rev);
    try {
      const b = await scoutApi.getRevision(activeRun.run_id, rev);
      setActiveBrief(b);
    } catch (err) {
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Failed to load revision.");
    }
  }

  async function handleApproveRevision() {
    if (!activeRun) return;
    setApproving(true);
    try {
      await scoutApi.approveRevision(activeRun.run_id, selectedRevision, {
        reviewer_note: "Approved in local workspace",
      });
      await loadRun(activeRun.run_id);
      const b = await scoutApi.getRevision(activeRun.run_id, selectedRevision);
      setActiveBrief(b);
    } catch (err) {
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Approval failed.");
    } finally {
      setApproving(false);
    }
  }

  function handleInspectFact(factId: string, triggerEl?: HTMLElement | null) {
    lastTriggerRef.current = triggerEl || (document.activeElement as HTMLElement | null);
    setSelectedFactId(factId);
    setDrawerOpen(true);
  }

  function handleOpenAllEvidence(triggerEl?: HTMLElement | null) {
    lastTriggerRef.current = triggerEl || (document.activeElement as HTMLElement | null);
    setSelectedFactId(null);
    setDrawerOpen(true);
  }

  function handleCloseDrawer() {
    setDrawerOpen(false);
    // Accessible focus return to triggering control
    setTimeout(() => {
      lastTriggerRef.current?.focus();
    }, 0);
  }

  function handleNewSearch(preserveText = false) {
    if (preserveText && activeRun) {
      setDraftRequestText(activeRun.request_text);
    } else {
      setDraftRequestText("");
    }
    setActiveRun(null);
    setActiveBrief(null);
    setDrawerOpen(false);
    setSelectedFactId(null);
    setWorkspaceError(null);
    setRunIdInUrl(null);
    setActiveTab("workspace");
  }

  // Loading auth bootstrap
  if (auth === null) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-sm text-slate-600">
        Connecting to local Talent Market Scout service…
      </div>
    );
  }

  // Owner setup or login gate
  if (!auth.authenticated) {
    return (
      <AuthGate
        ownerInitialized={auth.owner_initialized}
        onAuthenticated={(st) => void handleAuthenticated(st)}
      />
    );
  }

  const activeMode = activeRun?.mode || config?.default_mode || "offline_demo";

  return (
    <div className="min-h-screen flex flex-col">
      <TopBar
        activeTab={activeTab}
        onSelectTab={(tab) => setActiveTab(tab)}
        activeMode={activeMode}
        username={auth.username || "owner"}
        onLogout={() => void handleLogout()}
      />

      <main id="main-content" className="flex-1 max-w-[1440px] w-full mx-auto px-4 sm:px-6 py-6 sm:py-8">
        {activeTab === "workspace" && (
          <div className="flex flex-col lg:flex-row items-start gap-6">
            <div className="flex-1 min-w-0 w-full">
              {/* State 1: Request Form */}
              {!activeRun && (
                <RequestForm
                  config={config}
                  preferences={preferences}
                  initialRequestText={draftRequestText}
                  submitting={submitting}
                  error={workspaceError}
                  onSubmit={(p) => void handleCreateRun(p)}
                />
              )}

              {/* State 2a: Clarification Interrupt */}
              {activeRun && activeRun.status === "awaiting_answers" && (
                <ClarificationPanel
                  run={activeRun}
                  submitting={submitting}
                  error={workspaceError}
                  onSubmitAnswers={(ans) => void handleResumeAnswers(ans)}
                  onCancel={() => void handleCancelRun()}
                />
              )}

              {/* State 2b: Plan Review Interrupt */}
              {activeRun &&
                activeRun.status === "awaiting_approval" &&
                activeRun.proposed_plan && (
                  <PlanReviewPanel
                    run={activeRun}
                    submitting={submitting}
                    error={workspaceError}
                    onSubmitPlan={(edit) => void handleResumePlan(edit)}
                  />
                )}

              {/* State 3: Research Progress / Error / Cancelled */}
              {activeRun &&
                !activeBrief &&
                activeRun.status !== "awaiting_answers" &&
                activeRun.status !== "awaiting_approval" && (
                  <ResearchProgress
                    run={activeRun}
                    events={events}
                    streamMode={streamMode}
                    onCancel={() => void handleCancelRun()}
                    onRetry={(ack) => void handleRetryRun(ack)}
                    onEditNew={() => handleNewSearch(true)}
                    onRefresh={() => void loadRun(activeRun.run_id)}
                  />
                )}

              {/* State 4: Validated Market Brief */}
              {activeRun && activeBrief && (
                <BriefView
                  run={activeRun}
                  brief={activeBrief}
                  selectedRevision={selectedRevision}
                  selectedFactId={drawerOpen ? selectedFactId : null}
                  onSelectRevision={(rev) => void handleSelectRevision(rev)}
                  onInspectFact={handleInspectFact}
                  onOpenAllEvidence={handleOpenAllEvidence}
                  onOpenExportModal={() => setExportModalOpen(true)}
                  onApproveRevision={() => void handleApproveRevision()}
                  onNewSearch={() => handleNewSearch(false)}
                  approving={approving}
                />
              )}
            </div>

            {/* Signature Interaction: Evidence Drawer */}
            {activeRun && activeBrief && (
              <EvidenceDrawer
                runId={activeRun.run_id}
                revisionNumber={selectedRevision}
                currency={activeBrief.compensation.currency}
                factId={selectedFactId}
                open={drawerOpen}
                onClose={handleCloseDrawer}
                onRevisionCreated={async (newBrief) => {
                  setActiveBrief(newBrief);
                  setSelectedRevision(newBrief.metadata.revision_number);
                  await loadRun(activeRun.run_id);
                }}
              />
            )}
          </div>
        )}

        {activeTab === "library" && (
          <ResearchLibrary
            onOpenRun={(runId) => {
              setActiveTab("workspace");
              setDrawerOpen(false);
              void loadRun(runId);
            }}
            onDuplicatedRun={(runId) => {
              setActiveTab("workspace");
              setDrawerOpen(false);
              void loadRun(runId);
            }}
          />
        )}

        {activeTab === "compare" && <CompareBriefs />}

        {activeTab === "preferences" && (
          <PreferencesPanel
            preferences={preferences}
            onUpdated={(updated) => setPreferences(updated)}
          />
        )}

        {activeTab === "diagnostics" && <DiagnosticsPanel />}
      </main>

      {activeRun && activeBrief && (
        <ExportModal
          runId={activeRun.run_id}
          revisionNumber={selectedRevision}
          open={exportModalOpen}
          onClose={() => setExportModalOpen(false)}
          onApproved={async () => {
            await loadRun(activeRun.run_id);
            const b = await scoutApi.getRevision(activeRun.run_id, selectedRevision);
            setActiveBrief(b);
          }}
        />
      )}
    </div>
  );
}
