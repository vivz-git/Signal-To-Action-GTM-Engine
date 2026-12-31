export type AccountStatus = "active" | "paused" | "archived" | string;

export type SignalType =
  | "job_posting"
  | "tech_stack_change"
  | "funding_event"
  | "leadership_change"
  | "expansion"
  | "compliance_initiative"
  | "product_launch"
  | "partnership";

export const SIGNAL_TYPES: readonly SignalType[] = [
  "job_posting",
  "tech_stack_change",
  "funding_event",
  "leadership_change",
  "expansion",
  "compliance_initiative",
  "product_launch",
  "partnership",
] as const;

export type ActionType =
  | "ae_discovery_prep"
  | "sdr_research_followup"
  | "nurture_monitor"
  | "human_evidence_review";

export const ACTION_TYPES: readonly ActionType[] = [
  "ae_discovery_prep",
  "sdr_research_followup",
  "nurture_monitor",
  "human_evidence_review",
] as const;

export type ActionPriority = "high" | "medium" | "low";
export type ReviewStatus = "pending_review" | "approved" | "dismissed";
export type ResearchJobStatus = "pending" | "running" | "completed" | "failed" | string;
export type ReportStatus = "completed" | "failed";

export type WebhookEventType =
  | "routing_action.created"
  | "routing_action.approved"
  | "routing_action.dismissed"
  | "routing_action.routed"
  | "routing_action.rerouted";

export const WEBHOOK_EVENT_TYPES: readonly WebhookEventType[] = [
  "routing_action.created",
  "routing_action.approved",
  "routing_action.dismissed",
  "routing_action.routed",
  "routing_action.rerouted",
] as const;

export interface HealthResponse {
  status: string;
  service: string;
  env: string;
  ai_provider: string;
}

export interface DbHealthResponse {
  status: string;
  database: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface ImportRowError {
  row_number: number;
  field: string | null;
  identifier: string | null;
  error: string;
}

export interface ContactInput {
  full_name: string;
  email?: string | null;
  title?: string | null;
  department?: string | null;
  seniority?: string | null;
  is_primary?: boolean;
}

export interface ContactOut {
  id: string;
  account_id: string;
  full_name: string;
  email: string | null;
  title: string | null;
  department: string | null;
  seniority: string | null;
  is_primary: boolean;
  created_at: string;
}

export interface AccountCreate {
  company_name: string;
  domain: string;
  industry?: string | null;
  employee_count?: number | null;
  country?: string | null;
  website_url?: string | null;
  account_status?: string;
  metadata_json?: Record<string, unknown>;
  primary_contact?: ContactInput | null;
}

export interface AccountUpdate {
  company_name?: string;
  industry?: string | null;
  employee_count?: number | null;
  country?: string | null;
  website_url?: string | null;
  account_status?: string;
  metadata_json?: Record<string, unknown>;
}

export interface AccountOut {
  id: string;
  company_name: string;
  raw_domain: string;
  normalized_domain: string;
  industry: string | null;
  employee_count: number | null;
  country: string | null;
  website_url: string | null;
  account_status: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface AccountListItemOut extends AccountOut {
  signal_count: number;
  contact_count: number;
}

export interface AccountScoreOut {
  id: string;
  account_id: string;
  total_score: number;
  icp_fit_score: number;
  signal_strength_score: number;
  recency_score: number;
  priority_tier: "high" | "medium" | "low" | string;
  weights_used: Record<string, number>;
  reasons: string[];
  formula_version: string;
  config_snapshot: Record<string, unknown>;
  input_snapshot: Record<string, unknown>;
  is_current: boolean;
  scored_at: string;
}

export interface SignalCreate {
  account_id?: string | null;
  domain?: string | null;
  signal_type: SignalType;
  observed_at: string;
  source_url: string;
  evidence_excerpt: string;
  confidence: number;
  ingestion_source?: string;
  raw_payload?: Record<string, unknown>;
}

export interface SignalOut {
  id: string;
  account_id: string;
  company_name: string | null;
  normalized_domain: string | null;
  signal_type: string;
  observed_at: string;
  source_url: string;
  evidence_excerpt: string;
  confidence: number;
  ingestion_source: string;
  dedupe_hash: string;
  raw_payload: Record<string, unknown>;
  created_at: string;
}

export interface GroundedEvidenceItem {
  signal_id: string;
  signal_type: string;
  observed_at: string;
  source_url: string;
  confidence: number;
  evidence_excerpt: string;
  relevance_note: string;
}

export interface SuggestedNextAction {
  action_type: ActionType;
  rationale: string;
  priority: ActionPriority;
}

export interface ResearchStructuredOutput {
  summary: string;
  icp_relevance: string;
  cited_signal_ids: string[];
  key_evidence: GroundedEvidenceItem[];
  suggested_next_actions: SuggestedNextAction[];
  insufficient_evidence: boolean;
  evidence_gaps: string[];
}

export interface ResearchReportOut {
  id: string;
  account_id: string;
  provider_name: string;
  model_name: string;
  summary: string;
  icp_relevance: string;
  structured_output: ResearchStructuredOutput | Record<string, unknown>;
  cited_signal_ids: string[];
  insufficient_evidence: boolean;
  status: ReportStatus | string;
  error_message: string | null;
  created_at: string;
}

export interface ResearchJobResultSummary {
  research_report_id: string | null;
  failed_report_id: string | null;
  provider_name: string | null;
  model_name: string | null;
  insufficient_evidence: boolean | null;
  cited_signal_count: number | null;
}

export interface ResearchJobOut {
  job_id: string;
  account_id: string;
  workflow_type: string;
  status: ResearchJobStatus;
  attempt_count: number;
  max_attempts: number;
  total_items: number;
  processed_items: number;
  failed_items: number;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
  result_summary: ResearchJobResultSummary | null;
}

export interface AccountDetailOut extends AccountOut {
  contacts: ContactOut[];
  recent_signals: SignalOut[];
  signal_count: number;
  current_score: AccountScoreOut | null;
  latest_report: ResearchReportOut | null;
}

export interface AccountImportResult {
  total_rows: number;
  created_count: number;
  updated_count: number;
  skipped_duplicate_count: number;
  error_count: number;
  errors: ImportRowError[];
  duplicates: ImportRowError[];
  created_account_ids: string[];
}

export interface SignalImportResult {
  total_rows: number;
  created_count: number;
  skipped_duplicate_count: number;
  error_count: number;
  errors: ImportRowError[];
  duplicates: ImportRowError[];
  created_signal_ids: string[];
}

export interface DemoSeedResult {
  accounts_created: number;
  accounts_existing: number;
  contacts_created: number;
  signals_created: number;
  signals_skipped_duplicate: number;
}

export interface RoutingExplanationSnapshot {
  assigned_owner?: string;
  routing_queue?: string;
  rule_owner?: string;
  rule_queue?: string;
  matched_rule?: string;
  rule_version?: string;
  recommended_action?: string;
  source_report_missing?: boolean;
  source_report_unavailable?: boolean;
  source_report_unavailable_reason?: string | null;
  source_report_status?: string | null;
  unknown_employee_fallback?: boolean;
  inputs?: {
    employee_count?: number | null;
    enterprise_employee_threshold?: number;
    score_priority_tier?: string | null;
    score_total?: number | null;
    insufficient_evidence?: boolean | null;
    research_report_id?: string | null;
    research_report_status?: string | null;
  };
  safeguard?: {
    triggered?: boolean;
    reason?: string | null;
  };
  override?: {
    applied?: boolean;
    owner?: string | null;
    reason?: string | null;
  };
  rerouted?: boolean;
  routed_by?: string;
  routed_at?: string;
  explanation?: string;
}

export interface RoutingActionOut {
  id: string;
  account_id: string;
  research_report_id: string | null;
  recommended_owner: string;
  recommended_action: string;
  priority: ActionPriority | string;
  routing_queue: string | null;
  routing_explanation: RoutingExplanationSnapshot;
  rationale: string;
  review_status: ReviewStatus | string;
  reviewed_by: string | null;
  review_notes: string | null;
  reviewed_at: string | null;
  dispatch_status: string;
  dispatched_at: string | null;
  idempotency_key: string | null;
  created_at: string;
}

export interface RoutingActionReviewRequest {
  reviewed_by: string;
  review_notes?: string | null;
}

export interface RoutingActionRouteRequest {
  routed_by: string;
  override_owner?: string | null;
  override_reason?: string | null;
}

export interface RoutingActionMaterializeResult {
  research_report_id: string;
  account_id: string;
  created_count: number;
  existing_count: number;
  actions: RoutingActionOut[];
}

export interface ICPProfileConfig {
  target_industries: string[];
  min_employees: number;
  max_employees: number;
  target_countries: string[];
}

export interface ICPProfileResponse {
  config: ICPProfileConfig;
  updated_at: string | null;
}

export interface ScoringWeightsConfig {
  icp_fit: number;
  signal_strength: number;
  recency: number;
}

export interface TierThresholdsConfig {
  high: number;
  medium: number;
}

export interface FreshnessDampeningConfig {
  fresh_days: number;
  aging_days: number;
  fresh_multiplier: number;
  aging_multiplier: number;
  older_in_window_multiplier: number;
}

export interface ScoringConfig {
  formula_version: "v1";
  weights: ScoringWeightsConfig;
  signal_type_weights: Record<string, number>;
  lookback_days: number;
  stale_after_days: number;
  freshness_dampening: FreshnessDampeningConfig;
  tier_thresholds: TierThresholdsConfig;
}

export interface ScoringConfigResponse {
  config: ScoringConfig;
  updated_at: string | null;
}

export interface RoutingRulesConfig {
  rule_version: "v1";
  enterprise_employee_threshold: number;
  enterprise_ae_owner: string;
  enterprise_ae_queue: string;
  midmarket_ae_owner: string;
  midmarket_ae_queue: string;
  sdr_owner: string;
  sdr_queue: string;
  nurture_owner: string;
  nurture_queue: string;
  evidence_review_owner: string;
  evidence_review_queue: string;
}

export interface RoutingRulesResponse {
  config: RoutingRulesConfig;
  updated_at: string | null;
}

export interface WebhookEventOut {
  id: string;
  event_type: WebhookEventType | string;
  event_version: string;
  aggregate_type: string;
  aggregate_id: string;
  account_id: string | null;
  payload_json: Record<string, unknown>;
  idempotency_key: string;
  created_at: string;
}

export interface AuditLogOut {
  id: string;
  workflow_run_id: string | null;
  account_id: string | null;
  actor: string;
  event_type: string;
  entity_type: string;
  entity_id: string;
  details: Record<string, unknown>;
  created_at: string;
}
