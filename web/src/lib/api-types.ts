/*
 * AUTO-GENERATED FROM FASTAPI OPENAPI SCHEMA — DO NOT EDIT BY HAND.
 * Regenerate via: uv run python scripts/generate_openapi_ts.py
 */

export interface ApproveRevisionRequest {
  reviewer_note?: string | null;
}

export interface AuthLoginRequest {
  username: string;
  password: string;
}

export interface AuthSetupRequest {
  setup_code: string;
  username?: string;
  password: string;
}

export interface AuthStatusResponse {
  owner_initialized: boolean;
  authenticated: boolean;
  profile_id?: string | null;
  username?: string | null;
  csrf_token?: string | null;
  role?: "owner" | "reviewer" | null;
  is_owner?: boolean;
  reviewer_invite?: ReviewerInviteBudgetSummary | null;
}

export interface BriefComparisonResponse {
  left_run_id: string;
  left_revision: number;
  right_run_id: string;
  right_revision: number;
  left_summary: Record<string, unknown>;
  right_summary: Record<string, unknown>;
  compatibility_warnings: string[];
  metrics: CompareMetricDelta[];
  shared_skills: Record<string, unknown>[];
  caveat: string;
}

export interface BriefMetadata {
  schema_version: string;
  method_version: string;
  graph_version: string;
  prompt_version: string;
  model_id: string;
  taxonomy_version: string;
  provider_id?: string | null;
  provider_contract_version: string;
  calculator_version: string;
  renderer_version: string;
  run_id: string;
  revision_number: number;
  parent_revision_number?: number | null;
  mode: "offline_demo" | "live_research";
  audience?: "assessment_full" | "client_handoff";
  approval_status?: "unapproved" | "approved" | "invalidated";
  approved_at_utc?: string | null;
  generated_at_utc: string;
  snippet_expires_at_utc?: string | null;
  run_expires_at_utc?: string | null;
  evidence_expired?: boolean;
  provenance_fingerprint: string;
  provider_attribution: string;
  provider_attribution_url: string;
  replayable?: boolean;
}

export interface BriefScope {
  original_request: string;
  requested_role: string;
  effective_role: string;
  title_variants_searched: string[];
  requested_location: string;
  normalized_location: string;
  country_code: "in" | "us" | "gb" | "ca" | "au";
  seniority: string;
  work_mode: string;
  market_country_hint?: "in" | "us" | "gb" | "ca" | "au" | null;
  include_keywords?: string[];
  exclude_keywords?: string[];
  currency: "INR" | "USD" | "GBP" | "CAD" | "AUD";
  currency_source: "explicit_request" | "saved_preference" | "market_default";
  source_name: string;
  collected_at_utc: string;
  lookback_days_requested: number;
  lookback_days_effective: number;
  window_start_utc: string;
  window_end_utc: string;
  sort_order?: string;
}

export interface ClarifyingQuestion {
  question_id: string;
  field_name: "role_discipline" | "location_scope" | "currency" | "seniority" | "work_mode";
  prompt: string;
  rationale?: string;
  options: string[];
  allow_free_text?: boolean;
  required?: boolean;
}

export interface CompareMetricDelta {
  metric_name: string;
  left_display: string;
  right_display: string;
  delta_display?: string | null;
  comparable: boolean;
  suppression_reason?: string | null;
}

export interface CompensationRecommendation {
  available: boolean;
  currency: "INR" | "USD" | "GBP" | "CAD" | "AUD";
  period?: "annual";
  p25?: number | null;
  median?: number | null;
  p75?: number | null;
  comparable_count: number;
  directional_only?: boolean;
  evidence_key: string;
  explanation: string;
}

export interface CompensationStats {
  currency: "INR" | "USD" | "GBP" | "CAD" | "AUD";
  period?: "annual";
  relevant_count: number;
  disclosed_count: number;
  disclosure_rate: number;
  comparable_count: number;
  comparable_coverage: number;
  predicted_excluded_count: number;
  other_excluded_count: number;
  min_value?: number | null;
  p25?: number | null;
  median?: number | null;
  p75?: number | null;
  max_value?: number | null;
  descriptive_only?: boolean;
  unavailable_reason?: string | null;
  annualization_notes?: string[];
}

export interface ConfidenceRecord {
  level: "High" | "Medium" | "Low";
  support_count: number;
  eligible_denominator: number;
  coverage_ratio: number;
  reason: string;
  capped_or_downgraded_reason?: string | null;
}

export interface CorrectionItem {
  posting_id: string;
  override_inclusion?: "included" | "excluded" | "uncertain" | null;
  override_skills_add?: string[];
  override_skills_remove?: string[];
  override_annual_pay?: number | null;
  override_pay_currency?: "INR" | "USD" | "GBP" | "CAD" | "AUD" | null;
  override_pay_exclude_reason?: string | null;
  source_reference: string;
  reason: string;
}

export interface CreateCorrectionRevisionRequest {
  base_revision_number: number;
  corrections: CorrectionItem[];
  analyst_note?: string | null;
}

export interface CreateReviewerInviteRequest {
  label?: string;
  max_live_runs?: number;
  ttl_hours?: number;
  max_sessions?: number;
}

export interface CreateReviewerInviteResponse {
  invite: ReviewerInviteItem;
  invite_url: string;
  reviewer_invites_enabled: boolean;
}

export interface CreateRunRequest {
  request_text?: string | null;
  role?: string | null;
  location?: string | null;
  market_country?: "in" | "us" | "gb" | "ca" | "au" | null;
  seniority?: "intern" | "junior" | "mid" | "senior" | "lead" | "staff" | "manager" | "any";
  work_mode?: "any" | "remote" | "hybrid" | "onsite";
  currency?: "INR" | "USD" | "GBP" | "CAD" | "AUD" | null;
  lookback_days?: number | null;
  include_keywords?: string[];
  exclude_keywords?: string[];
  review_plan_before_search?: boolean | null;
  mode?: "offline_demo" | "live_research";
  live_provider?: "adzuna" | "headcount_labs" | null;
  live_disclosure_acknowledged?: boolean;
  idempotency_key?: string | null;
  title?: string | null;
}

export interface DemandStats {
  relevant_count: number;
  posted_last_7_days: number;
  posted_last_30_days: number;
  valid_date_denominator: number;
  distinct_known_employers: number;
  missing_employer_count: number;
  top_employers?: EmployerSummary[];
  original_scope_relevant_count: number;
  expanded_scope_relevant_count: number;
}

export interface DiagnosticsResponse {
  generated_at_utc: string;
  database_ready: boolean;
  migration_head: string;
  worker_alive: boolean;
  worker_last_heartbeat_utc?: string | null;
  worker_active_jobs: number;
  queue_depth: number;
  oldest_queued_seconds?: number | null;
  free_disk_mb: number;
  total_runs: number;
  active_runs: number;
  stage_latency_ms_avg: Record<string, number>;
  retry_counts: Record<string, number>;
  schema_failure_count: number;
  source_coverage_summary: Record<string, number>;
  usage_summary: Record<string, unknown>;
  pricing_metadata: Record<string, unknown>;
  mode_config: Record<string, unknown>;
}

export interface DraftJDCompareRequest {
  draft_title: string;
  draft_text: string;
  offered_pay_min?: number | null;
  offered_pay_max?: number | null;
  offered_currency?: "INR" | "USD" | "GBP" | "CAD" | "AUD" | null;
  offered_period?: "annual" | "monthly" | "hourly";
}

export interface DraftJDComparisonResponse {
  run_id: string;
  revision_number: number;
  market_role: string;
  market_location: string;
  title_assessment: Record<string, unknown>;
  pay_assessment: Record<string, unknown>;
  skills_assessment: Record<string, unknown>;
  rewrite_checklist: string[];
  evidence_fact_ids: string[];
  caveat: string;
}

export interface DuplicateRunRequest {
  request_text?: string | null;
  role?: string | null;
  location?: string | null;
  market_country?: "in" | "us" | "gb" | "ca" | "au" | null;
  seniority?: "intern" | "junior" | "mid" | "senior" | "lead" | "staff" | "manager" | "any" | null;
  work_mode?: "any" | "remote" | "hybrid" | "onsite" | null;
  currency?: "INR" | "USD" | "GBP" | "CAD" | "AUD" | null;
  lookback_days?: number | null;
  include_keywords?: string[] | null;
  exclude_keywords?: string[] | null;
  review_plan_before_search?: boolean | null;
  mode?: "offline_demo" | "live_research" | null;
  live_provider?: "adzuna" | "headcount_labs" | null;
  live_disclosure_acknowledged?: boolean;
}

export interface EmployerSummary {
  employer_name: string;
  posting_count: number;
  share_of_relevant: number;
  evidence_key: string;
}

export interface EvidenceFact {
  fact_id: string;
  label: string;
  dimension: "demand" | "compensation" | "skills" | "outlook" | "recommendation";
  formula: string;
  value_display: string;
  numeric_value?: number | null;
  unit?: string | null;
  supporting_posting_ids?: string[];
  eligible_posting_ids?: string[];
  excluded_explanations?: Record<string, string>;
  normalization_notes?: string[];
}

export interface EvidencePageResponse {
  run_id: string;
  revision_number: number;
  fact_id?: string | null;
  fact?: Record<string, unknown> | null;
  status_filter?: string | null;
  total_count: number;
  offset: number;
  limit: number;
  items: Record<string, unknown>[];
}

export interface EvidencePosting {
  posting_id: string;
  ref_code: string;
  provider: string;
  title: string;
  employer?: string | null;
  location?: string | null;
  created_at_utc?: string | null;
  first_seen_at_utc?: string | null;
  updated_at_utc?: string | null;
  redirect_url?: string | null;
  source_vendor?: string | null;
  source_posting_id?: string | null;
  source_attribution_text?: string | null;
  source_attribution_url?: string | null;
  inclusion_status: "included" | "excluded" | "uncertain" | "duplicate" | "unprocessed";
  inclusion_reason: string;
  query_variant?: string;
  query_round?: number;
  original_pay_display?: string | null;
  normalized_annual_pay?: number | null;
  pay_currency?: string | null;
  pay_normalization_method?: string | null;
  pay_status?: "comparable" | "disclosed_non_comparable" | "predicted_excluded" | "missing" | "excluded";
  pay_exclusion_reason?: string | null;
  extracted_skills?: string[];
  extraction_status?: string;
  supported_fact_ids?: string[];
  snippet_excerpt?: string | null;
  snippet_expired?: boolean;
  analyst_overridden?: boolean;
  analyst_override_note?: string | null;
}

export interface EvidenceStore {
  facts?: Record<string, EvidenceFact>;
  postings?: Record<string, EvidencePosting>;
}

export interface ExportPreviewResponse {
  run_id: string;
  revision_number: number;
  audience: "assessment_full" | "client_handoff";
  allowed: boolean;
  blocking_reason?: string | null;
  approval_status: string;
  mode: "offline_demo" | "live_research";
  attribution: string;
  redactions_applied: string[];
  warnings: string[];
}

export interface HTTPValidationError {
  detail?: ValidationError[];
}

export interface HiringOutlook {
  label: "Favourable" | "Competitive" | "Hard to fill";
  reason: string;
  confidence: "High" | "Medium" | "Low";
  is_planning_default?: boolean;
  suppressed_in_client_view?: boolean;
  supporting_fact_ids: string[];
}

export interface InsightItem {
  insight_id: string;
  dimension: "demand" | "compensation" | "skills";
  title: string;
  finding: string;
  confidence: "High" | "Medium" | "Low";
  confidence_detail: ConfidenceRecord;
  support_count: number;
  denominator: number;
  support_label?: string;
  top_skill_support_count?: number | null;
  analyzed_with_text_count?: number | null;
  evidence_key: string;
  caveat?: string | null;
}

export interface IntegrityCheckResult {
  passed: boolean;
  checked_at_utc: string;
  checks_run: string[];
  discrepancies?: string[];
  verified_counts?: Record<string, number>;
}

export interface LiveSampleDetailResponse {
  sample_id: string;
  label: string;
  request: Record<string, unknown>;
  qa: Record<string, unknown>[];
  brief: MarketBrief;
  integrity: IntegrityCheckResult;
}

export interface LiveSampleSummary {
  sample_id: string;
  label: string;
  title: string;
  request_text: string;
  effective_role: string;
  normalized_location: string;
  country_code: string;
  live_provider?: "adzuna" | "headcount_labs" | null;
  source_name: string;
  collected_at_utc: string;
  relevant_count: number;
  comparable_pay_count: number;
  hiring_outlook: string;
  qa_count: number;
  summary: string;
}

export interface MarketBrief {
  status: "completed" | "partial" | "insufficient_evidence";
  metadata: BriefMetadata;
  scope: BriefScope;
  summary: string;
  insights: InsightItem[];
  demand: DemandStats;
  compensation: CompensationStats;
  skills: SkillsStats;
  recommendations: Recommendations;
  hiring_outlook: HiringOutlook;
  run_notes: RunNotes;
  evidence: EvidenceStore;
}

export interface PlanEdit {
  action?: "approve" | "edit_and_approve" | "cancel";
  primary_query?: string | null;
  title_variants?: string[] | null;
  location_display?: string | null;
  lookback_days?: number | null;
  target_relevant_postings?: number | null;
  max_provider_calls?: number | null;
  lock_lookback?: boolean | null;
  include_keywords?: string[] | null;
  exclude_keywords?: string[] | null;
}

export interface PreferenceSet {
  remember_currency?: boolean;
  default_currency?: "INR" | "USD" | "GBP" | "CAD" | "AUD" | null;
  remember_lookback_days?: boolean;
  default_lookback_days?: number | null;
  remember_review_plan?: boolean;
  review_plan_before_search?: boolean | null;
  updated_at_utc?: string | null;
}

export interface PreferenceUpdateRequest {
  remember_currency?: boolean;
  default_currency?: "INR" | "USD" | "GBP" | "CAD" | "AUD" | null;
  remember_lookback_days?: boolean;
  default_lookback_days?: number | null;
  remember_review_plan?: boolean;
  review_plan_before_search?: boolean | null;
}

export interface Recommendations {
  recommended_title?: string | null;
  title_rationale: string;
  title_evidence_key?: string | null;
  salary_band: CompensationRecommendation;
  top_skills?: SkillRecommendation[];
  skills_gap_explanation?: string | null;
  next_steps?: string[];
}

export interface RenameRunRequest {
  title?: string | null;
  pinned?: boolean | null;
}

export interface ResumeRunRequest {
  expected_version: number;
  interrupt_id: string;
  answers?: Record<string, string> | null;
  plan_edit?: PlanEdit | null;
  idempotency_key?: string | null;
}

export interface RetryRunRequest {
  expected_version: number;
  acknowledge_additional_cost?: boolean;
  idempotency_key?: string | null;
}

export interface ReviewerInviteBudgetSummary {
  invite_id: string;
  label: string;
  max_live_runs: number;
  live_runs_used: number;
  remaining_live_runs: number;
  expires_at_utc: string;
}

export interface ReviewerInviteItem {
  invite_id: string;
  label: string;
  status: "active" | "expired" | "revoked";
  max_live_runs: number;
  live_runs_used: number;
  remaining_live_runs: number;
  max_sessions: number;
  sessions_created: number;
  created_at_utc: string;
  expires_at_utc: string;
  revoked_at_utc?: string | null;
}

export interface RevisionSummary {
  revision_number: number;
  parent_revision_number?: number | null;
  approval_status: "unapproved" | "approved" | "invalidated";
  approved_at_utc?: string | null;
  created_at_utc: string;
  correction_count?: number;
  diff_summary?: string[];
}

export interface RunDetailResponse {
  run_id: string;
  parent_run_id?: string | null;
  title: string;
  request_text: string;
  constraints: Record<string, unknown>;
  mode: "offline_demo" | "live_research";
  live_provider?: "adzuna" | "headcount_labs" | null;
  status: "queued" | "running" | "awaiting_answers" | "awaiting_approval" | "completed" | "partial" | "insufficient_evidence" | "retryable_error" | "failed" | "cancelled" | "expired";
  pinned: boolean;
  version: number;
  current_stage: string;
  last_checkpoint_node?: string | null;
  pending_interrupt_id?: string | null;
  pending_interrupt_kind?: "clarification" | "plan_review" | null;
  pending_questions?: ClarifyingQuestion[];
  proposed_plan?: SearchPlan | null;
  qa_history?: Record<string, unknown>[];
  applied_preferences?: Record<string, unknown>;
  progress_events?: RunEventPayload[];
  error_code?: string | null;
  error_message?: string | null;
  recovery_action?: string | null;
  retry_cost_warning?: string | null;
  revisions?: RevisionSummary[];
  latest_brief?: MarketBrief | null;
  usage?: Record<string, unknown>;
  created_at_utc: string;
  updated_at_utc: string;
  expires_at_utc?: string | null;
}

export interface RunEventPayload {
  seq: number;
  run_id: string;
  stage: string;
  message: string;
  detail?: Record<string, unknown>;
  created_at_utc: string;
}

export interface RunListResponse {
  items: RunSummaryResponse[];
  next_cursor?: string | null;
  total_matching: number;
}

export interface RunNotes {
  qa_history?: Record<string, unknown>[];
  approved_plan_edits?: string[];
  raw_rows_fetched: number;
  invalid_rows_dropped: number;
  duplicate_rows_collapsed: number;
  unique_candidates: number;
  relevant_count: number;
  excluded_count: number;
  uncertain_count: number;
  unprocessed_count: number;
  exclusion_breakdown?: Record<string, number>;
  expansions_performed?: string[];
  expansion_count: number;
  pages_fetched: number;
  failed_pages: number;
  partial_search?: boolean;
  assumptions?: string[];
  warnings?: string[];
  method_version: string;
  analyst_notes?: string[];
  client_redaction_applied?: boolean;
  execution_trace?: string[];
  search_attempts?: Record<string, unknown>[];
  provider_quota_telemetry?: Record<string, unknown> | null;
}

export interface RunSummaryResponse {
  run_id: string;
  parent_run_id?: string | null;
  title: string;
  request_text: string;
  effective_role?: string | null;
  normalized_location?: string | null;
  country_code?: string | null;
  mode: "offline_demo" | "live_research";
  live_provider?: "adzuna" | "headcount_labs" | null;
  status: "queued" | "running" | "awaiting_answers" | "awaiting_approval" | "completed" | "partial" | "insufficient_evidence" | "retryable_error" | "failed" | "cancelled" | "expired";
  pinned?: boolean;
  version: number;
  current_stage: string;
  latest_revision_number?: number | null;
  relevant_count?: number | null;
  hiring_outlook?: string | null;
  created_at_utc: string;
  updated_at_utc: string;
  expires_at_utc?: string | null;
}

export interface SearchPlan {
  primary_query: string;
  title_variants: string[];
  country_code: "in" | "us" | "gb" | "ca" | "au";
  location_display: string;
  location_query: string;
  location_locked?: boolean;
  lookback_days?: number;
  max_lookback_days?: number;
  lookback_locked?: boolean;
  target_relevant_postings?: number;
  page_size?: number;
  max_pages_per_round?: number;
  max_expansions?: number;
  max_provider_calls?: number;
  seniority?: "intern" | "junior" | "mid" | "senior" | "lead" | "staff" | "manager" | "any";
  work_mode?: "any" | "remote" | "hybrid" | "onsite";
  currency?: "INR" | "USD" | "GBP" | "CAD" | "AUD";
  include_keywords?: string[];
  exclude_keywords?: string[];
  permitted_expansions?: string[];
  estimated_call_budget?: number;
  approved?: boolean;
  user_edits_applied?: string[];
}

export interface SkillRecommendation {
  canonical_skill: string;
  posting_count: number;
  eligible_denominator: number;
  share: number;
  confidence: "High" | "Medium" | "Low";
  evidence_key: string;
}

export interface SkillSummaryRow {
  canonical_skill: string;
  posting_count: number;
  eligible_denominator: number;
  share: number;
  confidence: "High" | "Medium" | "Low";
  evidence_key: string;
}

export interface SkillsStats {
  relevant_count: number;
  analyzed_with_text_count: number;
  text_coverage: number;
  snippet_lower_bound_note: string;
  ranked_skills?: SkillSummaryRow[];
}

export interface ValidationError {
  loc: (string | number)[];
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
}
