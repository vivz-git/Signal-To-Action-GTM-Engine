import { downloadFile, requestJson, type QueryParams } from "./client";
import type {
  AccountCreate,
  AccountDetailOut,
  AccountImportResult,
  AccountListItemOut,
  AccountOut,
  AccountScoreOut,
  AccountUpdate,
  AuditLogOut,
  DbHealthResponse,
  DemoSeedResult,
  HealthResponse,
  ICPProfileConfig,
  ICPProfileResponse,
  PaginatedResponse,
  ResearchJobOut,
  ResearchReportOut,
  RoutingActionMaterializeResult,
  RoutingActionOut,
  RoutingActionReviewRequest,
  RoutingActionRouteRequest,
  RoutingRulesConfig,
  RoutingRulesResponse,
  ScoringConfig,
  ScoringConfigResponse,
  SignalCreate,
  SignalImportResult,
  SignalOut,
  WebhookEventOut,
} from "./types";

export interface ListAccountsParams {
  search?: string;
  industry?: string;
  country?: string;
  account_status?: string;
  min_employees?: number;
  max_employees?: number;
  sort_by?: "created_at" | "company_name" | "employee_count";
  sort_order?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

export interface ListSignalsParams {
  search?: string;
  account_id?: string;
  signal_type?: string;
  min_confidence?: number;
  observed_from?: string;
  observed_to?: string;
  ingestion_source?: string;
  page?: number;
  page_size?: number;
}

export interface ListRoutingActionsParams {
  review_status?: string;
  priority?: string;
  account_id?: string;
  recommended_action?: string;
  search?: string;
  sort_by?: "created_at" | "priority";
  sort_dir?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

export interface ListWebhookEventsParams {
  event_type?: string;
  aggregate_type?: string;
  aggregate_id?: string;
  account_id?: string;
  page?: number;
  page_size?: number;
}

export interface ListAuditLogsParams {
  account_id?: string;
  event_type?: string;
  entity_type?: string;
  page?: number;
  page_size?: number;
}

export interface ExportResearchReportsParams {
  account_id?: string;
  status?: "completed" | "failed";
  insufficient_evidence?: boolean;
  provider_name?: string;
  search?: string;
}

export interface ExportRoutingActionsParams {
  review_status?: string;
  priority?: string;
  account_id?: string;
  recommended_action?: string;
  recommended_owner?: string;
  routing_queue?: string;
  search?: string;
}

export interface EnrichedResearchReport {
  report: ResearchReportOut;
  company_name: string;
  normalized_domain: string;
}

export interface DashboardSummaryData {
  totalAccounts: number;
  totalSignals: number;
  totalReports: number;
  completedReportsCount: number;
  failedReportsCount: number;
  pendingActionsCount: number;
  highPriorityAccounts: AccountDetailOut[];
  scoredAccountsCount: number;
  recentSignals: SignalOut[];
  recentActivities: AuditLogOut[];
}

function toQueryParams(obj: object): QueryParams {
  return obj as QueryParams;
}

async function mapInBatches<T, R>(
  items: T[],
  batchSize: number,
  fn: (item: T) => Promise<R>
): Promise<R[]> {
  const results: R[] = [];
  for (let i = 0; i < items.length; i += batchSize) {
    const chunk = items.slice(i, i + batchSize);
    const chunkResults = await Promise.all(chunk.map(fn));
    results.push(...chunkResults);
  }
  return results;
}

export async function fetchAllAccountItems(): Promise<AccountListItemOut[]> {
  const firstPage = await listAccounts({ page: 1, page_size: 100, sort_by: "company_name", sort_order: "asc" });
  if (firstPage.total_pages <= 1) {
    return firstPage.items;
  }
  const pageNumbers: number[] = [];
  for (let p = 2; p <= firstPage.total_pages; p += 1) {
    pageNumbers.push(p);
  }
  const restPages = await mapInBatches(pageNumbers, 4, (page) =>
    listAccounts({ page, page_size: 100, sort_by: "company_name", sort_order: "asc" })
  );
  return [firstPage.items, ...restPages.map((p) => p.items)].flat();
}

async function fetchAllReportsForAccount(
  accountId: string
): Promise<ResearchReportOut[]> {
  const firstPage = await listAccountReports(accountId, 1, 100);
  if (firstPage.total_pages <= 1) {
    return firstPage.items;
  }
  const pageNumbers: number[] = [];
  for (let p = 2; p <= firstPage.total_pages; p += 1) {
    pageNumbers.push(p);
  }
  const rest = await mapInBatches(pageNumbers, 4, (page) =>
    listAccountReports(accountId, page, 100)
  );
  return [firstPage.items, ...rest.map((r) => r.items)].flat();
}

export async function fetchAllResearchReports(): Promise<EnrichedResearchReport[]> {
  const accounts = await fetchAllAccountItems();
  if (accounts.length === 0) return [];

  const reportLists = await mapInBatches(accounts, 6, async (acc) => {
    const reports = await fetchAllReportsForAccount(acc.id);
    return reports.map((report) => ({
      report,
      company_name: acc.company_name,
      normalized_domain: acc.normalized_domain,
    }));
  });

  return reportLists
    .flat()
    .sort(
      (a, b) =>
        new Date(b.report.created_at).getTime() - new Date(a.report.created_at).getTime()
    );
}

export async function fetchDashboardSummary(): Promise<DashboardSummaryData> {
  const [accountsPage, signalsPage, pendingActionsPage, recentSignalsPage, auditLogsPage] =
    await Promise.all([
      listAccounts({ page: 1, page_size: 100, sort_by: "created_at", sort_order: "desc" }),
      listSignals({ page: 1, page_size: 1 }),
      listRoutingActions({ review_status: "pending_review", page: 1, page_size: 1 }),
      listSignals({ page: 1, page_size: 5 }),
      listAuditLogs({ page: 1, page_size: 8 }),
    ]);

  let allAccounts = accountsPage.items;
  if (accountsPage.total_pages > 1) {
    const extraPages: number[] = [];
    for (let p = 2; p <= accountsPage.total_pages; p += 1) {
      extraPages.push(p);
    }
    const rest = await mapInBatches(extraPages, 4, (page) =>
      listAccounts({ page, page_size: 100, sort_by: "created_at", sort_order: "desc" })
    );
    allAccounts = [...allAccounts, ...rest.flatMap((r) => r.items)];
  }

  const [accountDetails, reportPages] = await Promise.all([
    mapInBatches(allAccounts, 6, (acc) => getAccountDetail(acc.id)),
    mapInBatches(allAccounts, 6, (acc) => fetchAllReportsForAccount(acc.id)),
  ]);

  const allReports = reportPages.flat();
  const completedReportsCount = allReports.filter((r) => r.status === "completed").length;
  const failedReportsCount = allReports.filter((r) => r.status === "failed").length;

  const scoredAccounts = accountDetails.filter((d) => d.current_score !== null);
  const highPriorityAccounts = scoredAccounts
    .filter((d) => d.current_score?.priority_tier.toLowerCase() === "high")
    .sort((a, b) => (b.current_score?.total_score ?? 0) - (a.current_score?.total_score ?? 0));

  return {
    totalAccounts: accountsPage.total,
    totalSignals: signalsPage.total,
    totalReports: allReports.length,
    completedReportsCount,
    failedReportsCount,
    pendingActionsCount: pendingActionsPage.total,
    highPriorityAccounts,
    scoredAccountsCount: scoredAccounts.length,
    recentSignals: recentSignalsPage.items,
    recentActivities: auditLogsPage.items,
  };
}

// Health
export function getHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health");
}

export function getDbHealth(): Promise<DbHealthResponse> {
  return requestJson<DbHealthResponse>("/health/db");
}

// Demo Seed
export function seedDemoData(): Promise<DemoSeedResult> {
  return requestJson<DemoSeedResult>("/api/demo/seed", { method: "POST" });
}

// Accounts
export function listAccounts(
  params: ListAccountsParams = {}
): Promise<PaginatedResponse<AccountListItemOut>> {
  return requestJson<PaginatedResponse<AccountListItemOut>>("/api/accounts", {
    params: toQueryParams(params),
  });
}

export function createAccount(payload: AccountCreate): Promise<AccountOut> {
  return requestJson<AccountOut>("/api/accounts", {
    method: "POST",
    body: payload,
  });
}

export function importAccountsCsv(
  file: File,
  duplicateStrategy: "skip" | "update" = "skip"
): Promise<AccountImportResult> {
  const formData = new FormData();
  formData.append("file", file);
  return requestJson<AccountImportResult>("/api/accounts/import", {
    method: "POST",
    params: { duplicate_strategy: duplicateStrategy },
    body: formData,
  });
}

export function getAccountDetail(accountId: string): Promise<AccountDetailOut> {
  return requestJson<AccountDetailOut>(`/api/accounts/${accountId}`);
}

export function updateAccount(
  accountId: string,
  payload: AccountUpdate
): Promise<AccountOut> {
  return requestJson<AccountOut>(`/api/accounts/${accountId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function scoreAccount(accountId: string): Promise<AccountScoreOut> {
  return requestJson<AccountScoreOut>(`/api/accounts/${accountId}/score`, {
    method: "POST",
  });
}

export function listAccountScores(
  accountId: string,
  page = 1,
  pageSize = 20
): Promise<PaginatedResponse<AccountScoreOut>> {
  return requestJson<PaginatedResponse<AccountScoreOut>>(
    `/api/accounts/${accountId}/scores`,
    { params: { page, page_size: pageSize } }
  );
}

// Research
export function enqueueAccountResearch(
  accountId: string,
  idempotencyKey?: string
): Promise<ResearchJobOut> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return requestJson<ResearchJobOut>(`/api/accounts/${accountId}/research`, {
    method: "POST",
    headers,
  });
}

export function getAccountResearchJob(
  accountId: string,
  jobId: string
): Promise<ResearchJobOut> {
  return requestJson<ResearchJobOut>(
    `/api/accounts/${accountId}/research/jobs/${jobId}`
  );
}

export function listAccountReports(
  accountId: string,
  page = 1,
  pageSize = 20
): Promise<PaginatedResponse<ResearchReportOut>> {
  return requestJson<PaginatedResponse<ResearchReportOut>>(
    `/api/accounts/${accountId}/reports`,
    { params: { page, page_size: pageSize } }
  );
}

export function materializeActionsFromReport(
  accountId: string,
  researchReportId?: string
): Promise<RoutingActionMaterializeResult> {
  return requestJson<RoutingActionMaterializeResult>(
    `/api/accounts/${accountId}/routing-actions/from-report`,
    {
      method: "POST",
      body: researchReportId ? { research_report_id: researchReportId } : {},
    }
  );
}

// Signals
export function listSignals(
  params: ListSignalsParams = {}
): Promise<PaginatedResponse<SignalOut>> {
  return requestJson<PaginatedResponse<SignalOut>>("/api/signals", {
    params: toQueryParams(params),
  });
}

export function createSignal(payload: SignalCreate): Promise<SignalOut> {
  return requestJson<SignalOut>("/api/signals", {
    method: "POST",
    body: payload,
  });
}

export function importSignalsCsv(file: File): Promise<SignalImportResult> {
  const formData = new FormData();
  formData.append("file", file);
  return requestJson<SignalImportResult>("/api/signals/import", {
    method: "POST",
    body: formData,
  });
}

// Routing Actions
export function listRoutingActions(
  params: ListRoutingActionsParams = {}
): Promise<PaginatedResponse<RoutingActionOut>> {
  return requestJson<PaginatedResponse<RoutingActionOut>>("/api/routing-actions", {
    params: toQueryParams(params),
  });
}

export function getRoutingAction(actionId: string): Promise<RoutingActionOut> {
  return requestJson<RoutingActionOut>(`/api/routing-actions/${actionId}`);
}

export function approveRoutingAction(
  actionId: string,
  payload: RoutingActionReviewRequest
): Promise<RoutingActionOut> {
  return requestJson<RoutingActionOut>(`/api/routing-actions/${actionId}/approve`, {
    method: "POST",
    body: payload,
  });
}

export function dismissRoutingAction(
  actionId: string,
  payload: RoutingActionReviewRequest
): Promise<RoutingActionOut> {
  return requestJson<RoutingActionOut>(`/api/routing-actions/${actionId}/dismiss`, {
    method: "POST",
    body: payload,
  });
}

export function routeRoutingAction(
  actionId: string,
  payload: RoutingActionRouteRequest
): Promise<RoutingActionOut> {
  return requestJson<RoutingActionOut>(`/api/routing-actions/${actionId}/route`, {
    method: "POST",
    body: payload,
  });
}

// Exports
export function exportAccountsCsv(params: ListAccountsParams = {}): Promise<string> {
  const { search, industry, country, account_status, min_employees, max_employees } = params;
  return downloadFile("/api/exports/accounts.csv", "accounts-export.csv", {
    search,
    industry,
    country,
    account_status,
    min_employees,
    max_employees,
  });
}

export function exportSignalsCsv(params: ListSignalsParams = {}): Promise<string> {
  const {
    search,
    account_id,
    signal_type,
    min_confidence,
    observed_from,
    observed_to,
    ingestion_source,
  } = params;
  return downloadFile("/api/exports/signals.csv", "signals-export.csv", {
    search,
    account_id,
    signal_type,
    min_confidence,
    observed_from,
    observed_to,
    ingestion_source,
  });
}

export function exportResearchReportsCsv(
  params: ExportResearchReportsParams = {}
): Promise<string> {
  return downloadFile(
    "/api/exports/research-reports.csv",
    "research-reports-export.csv",
    toQueryParams(params)
  );
}

export function exportRoutingActionsCsv(
  params: ExportRoutingActionsParams = {}
): Promise<string> {
  return downloadFile(
    "/api/exports/routing-actions.csv",
    "routing-actions-export.csv",
    toQueryParams(params)
  );
}

// Webhook Events
export function listWebhookEvents(
  params: ListWebhookEventsParams = {}
): Promise<PaginatedResponse<WebhookEventOut>> {
  return requestJson<PaginatedResponse<WebhookEventOut>>("/api/webhook-events", {
    params: toQueryParams(params),
  });
}

export function getWebhookEvent(eventId: string): Promise<WebhookEventOut> {
  return requestJson<WebhookEventOut>(`/api/webhook-events/${eventId}`);
}

// Audit Logs
export function listAuditLogs(
  params: ListAuditLogsParams = {}
): Promise<PaginatedResponse<AuditLogOut>> {
  return requestJson<PaginatedResponse<AuditLogOut>>("/api/audit-logs", {
    params: toQueryParams(params),
  });
}

// Settings
export function getIcpSettings(): Promise<ICPProfileResponse> {
  return requestJson<ICPProfileResponse>("/api/settings/icp");
}

export function updateIcpSettings(payload: ICPProfileConfig): Promise<ICPProfileResponse> {
  return requestJson<ICPProfileResponse>("/api/settings/icp", {
    method: "PUT",
    body: payload,
  });
}

export function getScoringSettings(): Promise<ScoringConfigResponse> {
  return requestJson<ScoringConfigResponse>("/api/settings/scoring");
}

export function updateScoringSettings(
  payload: ScoringConfig
): Promise<ScoringConfigResponse> {
  return requestJson<ScoringConfigResponse>("/api/settings/scoring", {
    method: "PUT",
    body: payload,
  });
}

export function getRoutingSettings(): Promise<RoutingRulesResponse> {
  return requestJson<RoutingRulesResponse>("/api/settings/routing");
}

export function updateRoutingSettings(
  payload: RoutingRulesConfig
): Promise<RoutingRulesResponse> {
  return requestJson<RoutingRulesResponse>("/api/settings/routing", {
    method: "PUT",
    body: payload,
  });
}
