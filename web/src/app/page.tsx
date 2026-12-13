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
import { ReviewerShowcaseBar } from "@/components/ReviewerShowcaseBar";
import { type NavTab, TopBar } from "@/components/TopBar";
import { WorkspaceContextBar } from "@/components/WorkspaceContextBar";
import {
  type PublicConfigResponse,
  ScoutApiError,
  scoutApi,
  setCsrfToken,
} from "@/lib/api-client";
import type {
  AuthStatusResponse,
  CreateRunRequest,
  LiveSampleDetailResponse,
  LiveSampleSummary,
  MarketBrief,
  PlanEdit,
  PreferenceSet,
  RunDetailResponse,
  RunEventPayload,
  RunSummaryResponse,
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

  // Supplied genuine live samples (preloaded immediately for reviewers)
  const [liveSamples, setLiveSamples] = useState<LiveSampleSummary[]>([]);
  const [activeSample, setActiveSample] = useState<LiveSampleDetailResponse | null>(null);
  const [loadingSample, setLoadingSample] = useState(false);
  const [reviewerComposeMode, setReviewerComposeMode] = useState(false);
  const [pausedReviewerRun, setPausedReviewerRun] = useState<RunSummaryResponse | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [approving, setApproving] = useState(false);
  const [switchingRevision, setSwitchingRevision] = useState(false);
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);

  // Monotonic sequence guard so stale async run/revision/approval fetches never overwrite a newer selection
  const briefRequestSeqRef = useRef(0);
  const activeRunIdRef = useRef<string | null>(null);

  // Evidence Drawer (signature interaction) + focus return ref
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedFactId, setSelectedFactId] = useState<string | null>(null);
  const lastTriggerRef = useRef<HTMLElement | null>(null);

  // Export & Client Handoff modal + focus return ref
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const exportTriggerRef = useRef<HTMLElement | null>(null);
  const stickyChromeRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    activeRunIdRef.current = activeRun?.run_id ?? null;
  }, [activeRun?.run_id]);

  // Keep --sticky-offset synced with combined TopBar + WorkspaceContextBar height
  useEffect(() => {
    if (!auth?.authenticated) return;
    const el = stickyChromeRef.current;
    if (!el) return;
    const updateOffset = () => {
      const height = Math.ceil(el.getBoundingClientRect().height);
      document.documentElement.style.setProperty("--sticky-offset", `${height}px`);
    };
    updateOffset();
    const ro = new ResizeObserver(updateOffset);
    ro.observe(el);
    window.addEventListener("resize", updateOffset);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", updateOffset);
    };
  }, [auth?.authenticated, activeTab, activeRun?.run_id, activeRun?.status, Boolean(activeBrief)]);

  const loadRun = useCallback(
    async (runId: string, options?: { preserveRevision?: number }) => {
      const reqSeq = ++briefRequestSeqRef.current;
      try {
        const detail = await scoutApi.getRun(runId);
        if (reqSeq !== briefRequestSeqRef.current) return;

        let targetBrief: MarketBrief | null = detail.latest_brief || null;
        if (options?.preserveRevision !== undefined) {
          const targetRev = options.preserveRevision;
          if (detail.latest_brief?.metadata.revision_number === targetRev) {
            targetBrief = detail.latest_brief;
          } else {
            targetBrief = await scoutApi.getRevision(runId, targetRev);
            if (reqSeq !== briefRequestSeqRef.current) return;
          }
        }

        setActiveRun(detail);
        setEvents(detail.progress_events || []);
        if (targetBrief) {
          setActiveBrief(targetBrief);
          setSelectedRevision(targetBrief.metadata.revision_number);
        } else {
          setActiveBrief(null);
          setSelectedRevision(1);
        }
        setRunIdInUrl(runId);
        setWorkspaceError(null);
      } catch (err) {
        if (reqSeq !== briefRequestSeqRef.current) return;
        setWorkspaceError(err instanceof ScoutApiError ? err.message : "Failed to load run.");
      }
    },
    []
  );

  const refreshAuthBudget = useCallback(async () => {
    try {
      const fresh = await scoutApi.getAuthStatus();
      setAuth(fresh);
      setCsrfToken(fresh.csrf_token || null);
    } catch {
      // ignore transient refresh failure
    }
  }, []);

  const loadLiveSample = useCallback(async (sampleId: string) => {
    setLoadingSample(true);
    try {
      const detail = await scoutApi.getLiveSample(sampleId);
      setActiveSample(detail);
      setDrawerOpen(false);
      setSelectedFactId(null);
    } catch {
      // fall back cleanly to compose form if sample unavailable
      setReviewerComposeMode(true);
    } finally {
      setLoadingSample(false);
    }
  }, []);

  // Bootstrap auth, public config, preferences, live samples & deep-linked ?run=<id>
  useEffect(() => {
    let cancelled = false;
    Promise.all([scoutApi.getAuthStatus(), scoutApi.getConfig()])
      .then(async ([authRes, cfgRes]) => {
        if (cancelled) return;
        setAuth(authRes);
        setConfig(cfgRes);
        setCsrfToken(authRes.csrf_token || null);
        if (authRes.authenticated) {
          const isRev = authRes.role === "reviewer";
          const prefs = await scoutApi.getPreferences().catch(() => null);
          if (!cancelled && prefs) setPreferences(prefs);

          const urlRunId = getRunIdFromUrl();
          if (!cancelled && urlRunId) {
            await loadRun(urlRunId);
          }

          if (isRev) {
            const [samplesRes, runsRes] = await Promise.all([
              scoutApi.listLiveSamples().catch(() => [] as LiveSampleSummary[]),
              scoutApi.listRuns({ limit: 5 }).catch(() => null),
            ]);
            if (cancelled) return;
            setLiveSamples(samplesRes);
            if (runsRes) {
              const resumable =
                runsRes.items.find(
                  (r) =>
                    r.status === "awaiting_answers" ||
                    r.status === "awaiting_approval" ||
                    r.status === "running" ||
                    r.status === "queued"
                ) ?? null;
              setPausedReviewerRun(resumable);
            }
            if (samplesRes.length > 0) {
              const firstDetail = await scoutApi
                .getLiveSample(samplesRes[0].sample_id)
                .catch(() => null);
              if (!cancelled && firstDetail) {
                setActiveSample(firstDetail);
              }
            } else {
              setReviewerComposeMode(true);
            }
          }
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAuth({ owner_initialized: auth?.owner_initialized ?? true, authenticated: false });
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
        if (closed || activeRunIdRef.current !== runId) return;
        const reqSeq = ++briefRequestSeqRef.current;
        try {
          const fresh = await scoutApi.getRun(runId);
          if (closed || reqSeq !== briefRequestSeqRef.current || activeRunIdRef.current !== runId) {
            return;
          }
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
          if (!closed) setStreamMode("disconnected");
        }
      }, 900);
    };

    try {
      es = new EventSource(`/api/v1/runs/${encodeURIComponent(runId)}/events?after_seq=${lastSeq}`);
      setStreamMode("sse");

      es.addEventListener("stage", (ev) => {
        if (closed || activeRunIdRef.current !== runId) return;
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
        if (closed || activeRunIdRef.current !== runId) return;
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
    briefRequestSeqRef.current += 1;
    await scoutApi.logout().catch(() => {});
    setCsrfToken(null);
    setAuth({ owner_initialized: auth?.owner_initialized ?? true, authenticated: false });
    setActiveRun(null);
    setActiveBrief(null);
    setActiveSample(null);
    setLiveSamples([]);
    setPausedReviewerRun(null);
    setReviewerComposeMode(false);
    setSelectedRevision(1);
    setDrawerOpen(false);
    setExportModalOpen(false);
    setRunIdInUrl(null);
  }

  async function handleCreateRun(payload: CreateRunRequest) {
    const reqSeq = ++briefRequestSeqRef.current;
    setSubmitting(true);
    setWorkspaceError(null);
    setDraftRequestText(payload.request_text);
    setDrawerOpen(false);
    setExportModalOpen(false);
    setSelectedFactId(null);
    try {
      const detail = await scoutApi.createRun(payload);
      if (reqSeq !== briefRequestSeqRef.current) return;
      setActiveRun(detail);
      setActiveBrief(null);
      setSelectedRevision(1);
      setEvents(detail.progress_events || []);
      setRunIdInUrl(detail.run_id);
      setActiveTab("workspace");
      setPausedReviewerRun(null);
      if (auth?.role === "reviewer") {
        void refreshAuthBudget();
      }
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(
        err instanceof ScoutApiError
          ? `${err.message} ${err.recoveryAction}`
          : "Could not create research run."
      );
    } finally {
      if (reqSeq === briefRequestSeqRef.current) setSubmitting(false);
    }
  }

  async function handleResumeAnswers(answers: Record<string, string>) {
    if (!activeRun || !activeRun.pending_interrupt_id) return;
    const reqSeq = ++briefRequestSeqRef.current;
    setSubmitting(true);
    setWorkspaceError(null);
    try {
      const updated = await scoutApi.resumeRun(activeRun.run_id, {
        expected_version: activeRun.version,
        interrupt_id: activeRun.pending_interrupt_id,
        answers,
        idempotency_key: `ans_${activeRun.run_id}_${activeRun.version}`,
      });
      if (reqSeq !== briefRequestSeqRef.current) return;
      setActiveRun(updated);
      setEvents(updated.progress_events || []);
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(
        err instanceof ScoutApiError ? `${err.message} ${err.recoveryAction}` : "Resume failed."
      );
    } finally {
      if (reqSeq === briefRequestSeqRef.current) setSubmitting(false);
    }
  }

  async function handleResumePlan(edit: PlanEdit) {
    if (!activeRun || !activeRun.pending_interrupt_id) return;
    const reqSeq = ++briefRequestSeqRef.current;
    setSubmitting(true);
    setWorkspaceError(null);
    try {
      const updated = await scoutApi.resumeRun(activeRun.run_id, {
        expected_version: activeRun.version,
        interrupt_id: activeRun.pending_interrupt_id,
        plan_edit: edit,
        idempotency_key: `plan_${activeRun.run_id}_${activeRun.version}`,
      });
      if (reqSeq !== briefRequestSeqRef.current) return;
      setActiveRun(updated);
      setEvents(updated.progress_events || []);
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(
        err instanceof ScoutApiError
          ? `${err.message} ${err.recoveryAction}`
          : "Plan update failed."
      );
    } finally {
      if (reqSeq === briefRequestSeqRef.current) setSubmitting(false);
    }
  }

  async function handleCancelRun() {
    if (!activeRun) return;
    const reqSeq = ++briefRequestSeqRef.current;
    try {
      const updated = await scoutApi.cancelRun(activeRun.run_id);
      if (reqSeq !== briefRequestSeqRef.current) return;
      setActiveRun(updated);
      setEvents(updated.progress_events || []);
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Cancel failed.");
    }
  }

  async function handleRetryRun(ackCost: boolean) {
    if (!activeRun) return;
    const reqSeq = ++briefRequestSeqRef.current;
    try {
      const updated = await scoutApi.retryRun(activeRun.run_id, {
        expected_version: activeRun.version,
        acknowledge_additional_cost: ackCost,
        idempotency_key: `retry_${activeRun.run_id}_${activeRun.version}`,
      });
      if (reqSeq !== briefRequestSeqRef.current) return;
      setActiveRun(updated);
      setEvents(updated.progress_events || []);
      if (auth?.role === "reviewer") {
        void refreshAuthBudget();
      }
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Retry failed.");
    }
  }

  async function handleSelectRevision(rev: number) {
    if (!activeRun) return;
    const targetRunId = activeRun.run_id;
    const reqSeq = ++briefRequestSeqRef.current;
    setSwitchingRevision(true);
    setWorkspaceError(null);
    try {
      const b = await scoutApi.getRevision(targetRunId, rev);
      if (reqSeq !== briefRequestSeqRef.current) return;
      setActiveBrief(b);
      setSelectedRevision(b.metadata.revision_number);
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Failed to load revision.");
    } finally {
      if (reqSeq === briefRequestSeqRef.current) setSwitchingRevision(false);
    }
  }

  async function refreshSynchronizedRevision(runId: string, targetRev: number, reqSeq: number) {
    const [detail, refreshedBrief] = await Promise.all([
      scoutApi.getRun(runId),
      scoutApi.getRevision(runId, targetRev),
    ]);
    if (reqSeq !== briefRequestSeqRef.current) return;
    setActiveRun(detail);
    setEvents(detail.progress_events || []);
    setActiveBrief(refreshedBrief);
    setSelectedRevision(refreshedBrief.metadata.revision_number);
    setWorkspaceError(null);
  }

  async function handleApproveRevision() {
    if (!activeRun || !activeBrief) return;
    const targetRunId = activeRun.run_id;
    const targetRev = activeBrief.metadata.revision_number;
    const reqSeq = ++briefRequestSeqRef.current;
    setApproving(true);
    setWorkspaceError(null);
    try {
      await scoutApi.approveRevision(targetRunId, targetRev, {
        reviewer_note: "Approved in local workspace",
      });
      if (reqSeq !== briefRequestSeqRef.current) return;
      await refreshSynchronizedRevision(targetRunId, targetRev, reqSeq);
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Approval failed.");
    } finally {
      if (reqSeq === briefRequestSeqRef.current) setApproving(false);
    }
  }

  async function handleExportModalApproved(approvedRev: number) {
    if (!activeRun) return;
    const targetRunId = activeRun.run_id;
    const reqSeq = ++briefRequestSeqRef.current;
    try {
      await refreshSynchronizedRevision(targetRunId, approvedRev, reqSeq);
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Failed to refresh revision.");
    }
  }

  async function handleRevisionCreated(newBrief: MarketBrief) {
    if (!activeRun) return;
    const targetRunId = activeRun.run_id;
    const targetRev = newBrief.metadata.revision_number;
    const reqSeq = ++briefRequestSeqRef.current;
    setActiveBrief(newBrief);
    setSelectedRevision(targetRev);
    try {
      const detail = await scoutApi.getRun(targetRunId);
      if (reqSeq !== briefRequestSeqRef.current) return;
      setActiveRun(detail);
      setEvents(detail.progress_events || []);
    } catch (err) {
      if (reqSeq !== briefRequestSeqRef.current) return;
      setWorkspaceError(err instanceof ScoutApiError ? err.message : "Failed to refresh run.");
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
      if (lastTriggerRef.current?.isConnected) {
        lastTriggerRef.current.focus();
      }
    }, 0);
  }

  function handleOpenExportModal(triggerEl?: HTMLElement | null) {
    exportTriggerRef.current = triggerEl || (document.activeElement as HTMLElement | null);
    setExportModalOpen(true);
  }

  function handleCloseExportModal() {
    setExportModalOpen(false);
    setTimeout(() => {
      if (exportTriggerRef.current?.isConnected) {
        exportTriggerRef.current.focus();
      }
    }, 0);
  }

  function handleNewSearch(preserveText = false, prefillText?: string) {
    briefRequestSeqRef.current += 1;
    if (prefillText !== undefined) {
      setDraftRequestText(prefillText);
    } else if (preserveText && activeRun) {
      setDraftRequestText(activeRun.request_text);
    } else {
      setDraftRequestText("");
    }
    setActiveRun(null);
    setActiveBrief(null);
    setSelectedRevision(1);
    setSwitchingRevision(false);
    setApproving(false);
    setDrawerOpen(false);
    setExportModalOpen(false);
    setSelectedFactId(null);
    setWorkspaceError(null);
    setRunIdInUrl(null);
    setReviewerComposeMode(true);
    setActiveTab("workspace");
  }

  // Loading auth bootstrap
  if (auth === null) {
    return (
      <main
        id="main-content"
        tabIndex={-1}
        className="min-h-screen flex items-center justify-center bg-[var(--canvas)] text-sm text-[var(--ink-secondary)] focus:outline-none"
      >
        Connecting to local Talent Market Scout service…
      </main>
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

  const isReviewer = auth.role === "reviewer";
  const activeMode =
    activeRun?.mode || (isReviewer ? "live_research" : config?.default_mode || "offline_demo");
  // Only treat activeBrief as synchronized when it belongs to activeRun
  const syncedBrief =
    activeRun && activeBrief && activeBrief.metadata.run_id === activeRun.run_id
      ? activeBrief
      : null;
  // Single synchronized revision number derived directly from the displayed brief
  const synchronizedRevision = syncedBrief
    ? syncedBrief.metadata.revision_number
    : selectedRevision;
  const showingReviewerSample =
    isReviewer && !activeRun && !reviewerComposeMode && activeSample !== null;

  return (
    <div className="min-h-screen flex flex-col">
      <div ref={stickyChromeRef} className="no-print sticky top-0 z-30 bg-[var(--surface)]">
        <TopBar
          activeTab={activeTab}
          onSelectTab={(tab) => setActiveTab(tab)}
          activeMode={activeMode}
          username={auth.username || "owner"}
          isReviewer={isReviewer}
          reviewerInvite={auth.reviewer_invite ?? null}
          onLogout={() => void handleLogout()}
        />

        {activeTab === "workspace" && activeRun && (
          <WorkspaceContextBar
            run={activeRun}
            brief={syncedBrief}
            selectedRevision={synchronizedRevision}
            approving={approving}
            switchingRevision={switchingRevision}
            onSelectRevision={(rev) => void handleSelectRevision(rev)}
            onApproveRevision={() => void handleApproveRevision()}
            onOpenExportModal={handleOpenExportModal}
            onNewSearch={() => handleNewSearch(false)}
          />
        )}
      </div>

      <main
        id="main-content"
        tabIndex={-1}
        className="flex-1 max-w-[1440px] w-full mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-8 focus:outline-none"
      >
        {activeTab === "workspace" && (
          <div className="flex flex-col lg:flex-row items-start gap-6">
            <div className="flex-1 min-w-0 w-full">
              {/* Reviewer Landing: Immediate completed live brief + clear action to start fresh live run */}
              {showingReviewerSample && activeSample && (
                <>
                  <ReviewerShowcaseBar
                    samples={liveSamples}
                    selectedSampleId={activeSample.sample_id}
                    loadingSample={loadingSample}
                    reviewerInvite={auth.reviewer_invite ?? null}
                    pausedRun={pausedReviewerRun}
                    onSelectSample={(sid) => void loadLiveSample(sid)}
                    onStartFeaturedRun={() => handleNewSearch(false, "Engineer, Texas")}
                    onStartCustomRun={() => handleNewSearch(false, "")}
                    onResumePausedRun={(rid) => {
                      setReviewerComposeMode(false);
                      void loadRun(rid);
                    }}
                  />
                  <BriefView
                    run={null}
                    brief={activeSample.brief}
                    selectedRevision={activeSample.brief.metadata.revision_number}
                    selectedFactId={drawerOpen ? selectedFactId : null}
                    drawerOpen={drawerOpen}
                    sampleId={activeSample.sample_id}
                    onInspectFact={handleInspectFact}
                    onOpenAllEvidence={handleOpenAllEvidence}
                  />
                </>
              )}

              {/* State 1: Request Form */}
              {!activeRun && !showingReviewerSample && (
                <RequestForm
                  config={config}
                  preferences={preferences}
                  initialRequestText={draftRequestText}
                  defaultMode={isReviewer ? "live_research" : "offline_demo"}
                  isReviewer={isReviewer}
                  reviewerInvite={auth.reviewer_invite ?? null}
                  onBackToSample={
                    isReviewer && activeSample
                      ? () => {
                          setReviewerComposeMode(false);
                          setWorkspaceError(null);
                        }
                      : undefined
                  }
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
                !syncedBrief &&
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
              {activeRun && syncedBrief && (
                <BriefView
                  run={activeRun}
                  brief={syncedBrief}
                  selectedRevision={synchronizedRevision}
                  selectedFactId={drawerOpen ? selectedFactId : null}
                  drawerOpen={drawerOpen}
                  onInspectFact={handleInspectFact}
                  onOpenAllEvidence={handleOpenAllEvidence}
                />
              )}
            </div>

            {/* Signature Interaction: Evidence Drawer (for active run OR supplied live sample) */}
            {activeRun && syncedBrief && (
              <EvidenceDrawer
                runId={activeRun.run_id}
                revisionNumber={synchronizedRevision}
                currency={syncedBrief.compensation.currency}
                factId={selectedFactId}
                open={drawerOpen}
                onClose={handleCloseDrawer}
                onRevisionCreated={(newBrief) => void handleRevisionCreated(newBrief)}
              />
            )}
            {showingReviewerSample && activeSample && (
              <EvidenceDrawer
                runId={activeSample.brief.metadata.run_id}
                revisionNumber={activeSample.brief.metadata.revision_number}
                currency={activeSample.brief.compensation.currency}
                factId={selectedFactId}
                open={drawerOpen}
                sampleId={activeSample.sample_id}
                onClose={handleCloseDrawer}
                onRevisionCreated={() => {}}
              />
            )}
          </div>
        )}

        {activeTab === "library" && (
          <ResearchLibrary
            onOpenRun={(runId) => {
              setActiveTab("workspace");
              setActiveBrief(null);
              setDrawerOpen(false);
              setExportModalOpen(false);
              void loadRun(runId);
            }}
            onDuplicatedRun={(runId) => {
              setActiveTab("workspace");
              setActiveBrief(null);
              setDrawerOpen(false);
              setExportModalOpen(false);
              void loadRun(runId);
            }}
          />
        )}

        {activeTab === "compare" && <CompareBriefs />}

        {activeTab === "preferences" && !isReviewer && (
          <PreferencesPanel
            preferences={preferences}
            onUpdated={(updated) => setPreferences(updated)}
          />
        )}

        {activeTab === "diagnostics" && !isReviewer && <DiagnosticsPanel />}
      </main>

      {activeRun && syncedBrief && (
        <ExportModal
          runId={activeRun.run_id}
          revisionNumber={synchronizedRevision}
          open={exportModalOpen}
          onClose={handleCloseExportModal}
          onApproved={(approvedRev) => handleExportModalApproved(approvedRev)}
        />
      )}
    </div>
  );
}
