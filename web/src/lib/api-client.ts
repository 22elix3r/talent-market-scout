import type {
  ApproveRevisionRequest,
  AuthLoginRequest,
  AuthSetupRequest,
  AuthStatusResponse,
  BriefComparisonResponse,
  CreateCorrectionRevisionRequest,
  CreateReviewerInviteRequest,
  CreateReviewerInviteResponse,
  CreateRunRequest,
  DiagnosticsResponse,
  DraftJDCompareRequest,
  DraftJDComparisonResponse,
  DuplicateRunRequest,
  EvidencePageResponse,
  ExportPreviewResponse,
  IntegrityCheckResult,
  LiveSampleDetailResponse,
  LiveSampleSummary,
  MarketBrief,
  PreferenceSet,
  PreferenceUpdateRequest,
  RenameRunRequest,
  ResumeRunRequest,
  RetryRunRequest,
  ReviewerInviteItem,
  RevisionSummary,
  RunDetailResponse,
  RunEventPayload,
  RunListResponse,
  RunSummaryResponse,
} from "./api-types";

interface ApiErrorBody {
  error_code?: string;
  message?: string;
  recovery_action?: string;
  correlation_id?: string;
}

export class ScoutApiError extends Error {
  status: number;
  errorCode: string;
  recoveryAction: string;
  correlationId: string;

  constructor(status: number, body: ApiErrorBody) {
    super(body.message || `Request failed with HTTP ${status}`);
    this.name = "ScoutApiError";
    this.status = status;
    this.errorCode = body.error_code || `http_${status}`;
    this.recoveryAction = body.recovery_action || "Review your input and try again.";
    this.correlationId = body.correlation_id || "";
  }
}

export type LiveJobsProviderId = "adzuna" | "headcount_labs";

export interface LiveProviderDestinationInfo {
  provider_id?: string;
  provider: string;
  endpoint: string;
  fields_sent: string[];
  attribution?: string;
  attribution_url?: string;
  rate_limits?: string;
  license_note?: string;
}

export interface LiveProviderConfigInfo {
  provider_id: LiveJobsProviderId;
  display_name: string;
  credentials_configured: boolean;
  ready: boolean;
  required_env_vars: string[];
  destination: LiveProviderDestinationInfo;
}

export interface PublicConfigResponse {
  default_mode: "offline_demo" | "live_research";
  reviewer_invites_enabled?: boolean;
  supported_markets: { code: string; name: string; default_currency: string }[];
  versions: Record<string, string>;
  retention: { snippet_days: number; run_days: number; pause_hours: number };
  modes: {
    offline_demo: {
      outbound_network: boolean;
      api_keys_required: boolean;
      description: string;
    };
    live_research: {
      enabled: boolean;
      credentials_configured: boolean;
      llm_credentials_configured?: boolean;
      ready: boolean;
      default_live_provider?: LiveJobsProviderId;
      llm_provider?: "gemini" | "anthropic" | "openai" | "groq";
      model_id: string;
      fallback_model_id?: string | null;
      llm_destination?: LiveProviderDestinationInfo;
      providers?: Partial<Record<LiveJobsProviderId, LiveProviderConfigInfo>>;
      destinations: LiveProviderDestinationInfo[];
      limits: {
        max_rows_per_run: number;
        max_model_calls_per_run: number;
        max_run_cost_usd: number;
        max_daily_cost_usd: number;
      };
    };
  };
}

let csrfTokenMemory: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfTokenMemory = token;
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const method = (init.method || "GET").toUpperCase();
  if (csrfTokenMemory && ["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    headers.set("X-Scout-CSRF", csrfTokenMemory);
  }

  const resp = await fetch(path, {
    ...init,
    credentials: "same-origin",
    headers,
  });

  if (!resp.ok) {
    let parsed: ApiErrorBody = {};
    try {
      parsed = (await resp.json()) as ApiErrorBody;
    } catch {
      parsed = { message: resp.statusText || `HTTP ${resp.status}` };
    }
    throw new ScoutApiError(resp.status, parsed);
  }

  return (await resp.json()) as T;
}

export const scoutApi = {
  getConfig: () => apiFetch<PublicConfigResponse>("/api/v1/config"),
  getAuthStatus: () => apiFetch<AuthStatusResponse>("/api/v1/auth/status"),
  setupOwner: (body: AuthSetupRequest) =>
    apiFetch<AuthStatusResponse>("/api/v1/auth/setup", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  login: (body: AuthLoginRequest) =>
    apiFetch<AuthStatusResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  logout: () => apiFetch<{ logged_out: boolean }>("/api/v1/auth/logout", { method: "POST" }),

  createRun: (body: CreateRunRequest) =>
    apiFetch<RunDetailResponse>("/api/v1/runs", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listRuns: (params: {
    q?: string;
    status?: string;
    mode?: string;
    country?: string;
    limit?: number;
    cursor?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.status) qs.set("status", params.status);
    if (params.mode) qs.set("mode", params.mode);
    if (params.country) qs.set("country", params.country);
    if (params.limit) qs.set("limit", String(params.limit));
    if (params.cursor) qs.set("cursor", params.cursor);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<RunListResponse>(`/api/v1/runs${suffix}`);
  },
  getRun: (runId: string) => apiFetch<RunDetailResponse>(`/api/v1/runs/${encodeURIComponent(runId)}`),
  pollEvents: (runId: string, afterSeq: number) =>
    apiFetch<RunEventPayload[]>(
      `/api/v1/runs/${encodeURIComponent(runId)}/events/poll?after_seq=${afterSeq}`
    ),
  resumeRun: (runId: string, body: ResumeRunRequest) =>
    apiFetch<RunDetailResponse>(`/api/v1/runs/${encodeURIComponent(runId)}/resume`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  cancelRun: (runId: string) =>
    apiFetch<RunDetailResponse>(`/api/v1/runs/${encodeURIComponent(runId)}/cancel`, {
      method: "POST",
    }),
  retryRun: (runId: string, body: RetryRunRequest) =>
    apiFetch<RunDetailResponse>(`/api/v1/runs/${encodeURIComponent(runId)}/retry`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  duplicateRun: (runId: string, body: DuplicateRunRequest) =>
    apiFetch<RunDetailResponse>(`/api/v1/runs/${encodeURIComponent(runId)}/duplicate`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateRunMeta: (runId: string, body: RenameRunRequest) =>
    apiFetch<RunSummaryResponse>(`/api/v1/runs/${encodeURIComponent(runId)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  getDeletePreview: (runId: string) =>
    apiFetch<{
      run_id: string;
      title: string;
      observations_to_remove: number;
      revisions_to_remove: number;
      checkpoints_to_purge: boolean;
      note: string;
    }>(`/api/v1/runs/${encodeURIComponent(runId)}/delete-preview`),
  deleteRun: (runId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/v1/runs/${encodeURIComponent(runId)}`, {
      method: "DELETE",
    }),

  getRevision: (runId: string, rev: number) =>
    apiFetch<MarketBrief>(`/api/v1/runs/${encodeURIComponent(runId)}/revisions/${rev}`),
  verifyIntegrity: (runId: string, rev: number) =>
    apiFetch<IntegrityCheckResult>(
      `/api/v1/runs/${encodeURIComponent(runId)}/revisions/${rev}/integrity`
    ),
  compareDraftJd: (runId: string, rev: number, body: DraftJDCompareRequest) =>
    apiFetch<DraftJDComparisonResponse>(
      `/api/v1/runs/${encodeURIComponent(runId)}/revisions/${rev}/compare-draft-jd`,
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    ),
  getEvidence: (
    runId: string,
    rev: number,
    params: { factId?: string; status?: string; offset?: number; limit?: number }
  ) => {
    const qs = new URLSearchParams();
    if (params.factId) qs.set("fact_id", params.factId);
    if (params.status) qs.set("status", params.status);
    if (params.offset !== undefined) qs.set("offset", String(params.offset));
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    return apiFetch<EvidencePageResponse>(
      `/api/v1/runs/${encodeURIComponent(runId)}/revisions/${rev}/evidence?${qs.toString()}`
    );
  },
  createCorrectionRevision: (runId: string, body: CreateCorrectionRevisionRequest) =>
    apiFetch<MarketBrief>(`/api/v1/runs/${encodeURIComponent(runId)}/revisions`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  approveRevision: (runId: string, rev: number, body: ApproveRevisionRequest) =>
    apiFetch<RevisionSummary>(
      `/api/v1/runs/${encodeURIComponent(runId)}/revisions/${rev}/approve`,
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    ),
  getExportPreview: (
    runId: string,
    rev: number,
    audience: "assessment_full" | "client_handoff"
  ) =>
    apiFetch<ExportPreviewResponse>(
      `/api/v1/runs/${encodeURIComponent(runId)}/revisions/${rev}/export/preview?audience=${audience}`
    ),
  exportUrl: (
    runId: string,
    rev: number,
    audience: "assessment_full" | "client_handoff",
    format: "json" | "markdown" | "pdf"
  ) =>
    `/api/v1/runs/${encodeURIComponent(runId)}/revisions/${rev}/export?audience=${audience}&format=${format}`,
  fetchExportText: async (
    runId: string,
    rev: number,
    audience: "assessment_full" | "client_handoff",
    format: "json" | "markdown"
  ): Promise<string> => {
    const resp = await fetch(scoutApi.exportUrl(runId, rev, audience, format), {
      credentials: "same-origin",
    });
    if (!resp.ok) {
      let parsed: ApiErrorBody = {};
      try {
        parsed = (await resp.json()) as ApiErrorBody;
      } catch {
        parsed = { message: resp.statusText };
      }
      throw new ScoutApiError(resp.status, parsed);
    }
    return resp.text();
  },

  compareBriefs: (leftRunId: string, leftRev: number, rightRunId: string, rightRev: number) =>
    apiFetch<BriefComparisonResponse>(
      `/api/v1/compare?left_run_id=${encodeURIComponent(leftRunId)}&left_rev=${leftRev}&right_run_id=${encodeURIComponent(rightRunId)}&right_rev=${rightRev}`
    ),

  getPreferences: () => apiFetch<PreferenceSet>("/api/v1/preferences"),
  updatePreferences: (body: PreferenceUpdateRequest) =>
    apiFetch<PreferenceSet>("/api/v1/preferences", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  resetPreferences: () => apiFetch<PreferenceSet>("/api/v1/preferences", { method: "DELETE" }),

  getDiagnostics: () => apiFetch<DiagnosticsResponse>("/api/v1/diagnostics"),

  // Owner-managed hosted reviewer invitations
  listReviewerInvites: () => apiFetch<ReviewerInviteItem[]>("/api/v1/owner/invites"),
  createReviewerInvite: (body: CreateReviewerInviteRequest) =>
    apiFetch<CreateReviewerInviteResponse>("/api/v1/owner/invites", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeReviewerInvite: (inviteId: string) =>
    apiFetch<ReviewerInviteItem>(
      `/api/v1/owner/invites/${encodeURIComponent(inviteId)}/revoke`,
      { method: "POST" }
    ),

  // Supplied genuine live sample briefs (read-only)
  listLiveSamples: () => apiFetch<LiveSampleSummary[]>("/api/v1/samples/live"),
  getLiveSample: (sampleId: string) =>
    apiFetch<LiveSampleDetailResponse>(`/api/v1/samples/live/${encodeURIComponent(sampleId)}`),
  getLiveSampleEvidence: (
    sampleId: string,
    params: { factId?: string; status?: string; offset?: number; limit?: number }
  ) => {
    const qs = new URLSearchParams();
    if (params.factId) qs.set("fact_id", params.factId);
    if (params.status) qs.set("status", params.status);
    if (params.offset !== undefined) qs.set("offset", String(params.offset));
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    return apiFetch<EvidencePageResponse>(
      `/api/v1/samples/live/${encodeURIComponent(sampleId)}/evidence?${qs.toString()}`
    );
  },
  verifyLiveSampleIntegrity: (sampleId: string) =>
    apiFetch<IntegrityCheckResult>(
      `/api/v1/samples/live/${encodeURIComponent(sampleId)}/integrity`
    ),
  compareLiveSampleDraftJd: (sampleId: string, body: DraftJDCompareRequest) =>
    apiFetch<DraftJDComparisonResponse>(
      `/api/v1/samples/live/${encodeURIComponent(sampleId)}/compare-draft-jd`,
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    ),
  liveSampleExportUrl: (sampleId: string, format: "json" | "markdown" | "pdf") =>
    `/api/v1/samples/live/${encodeURIComponent(sampleId)}/export?format=${format}`,
};
