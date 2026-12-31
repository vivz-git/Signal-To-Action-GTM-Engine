export const queryKeys = {
  health: ["health"] as const,
  healthDb: ["health", "db"] as const,
  dashboard: ["dashboard"] as const,

  accounts: {
    all: ["accounts"] as const,
    list: (params: Record<string, unknown>) => ["accounts", "list", params] as const,
    options: ["accounts", "options"] as const,
    detail: (accountId: string) => ["accounts", "detail", accountId] as const,
    scores: (accountId: string, params: Record<string, unknown>) =>
      ["accounts", "detail", accountId, "scores", params] as const,
    reports: (accountId: string, params: Record<string, unknown>) =>
      ["accounts", "detail", accountId, "reports", params] as const,
    researchJob: (accountId: string, jobId: string) =>
      ["accounts", "detail", accountId, "research-job", jobId] as const,
  },

  research: {
    allReports: ["research", "all-reports"] as const,
  },

  signals: {
    all: ["signals"] as const,
    list: (params: Record<string, unknown>) => ["signals", "list", params] as const,
  },

  routingActions: {
    all: ["routing-actions"] as const,
    list: (params: Record<string, unknown>) => ["routing-actions", "list", params] as const,
    detail: (actionId: string) => ["routing-actions", "detail", actionId] as const,
  },

  webhookEvents: {
    all: ["webhook-events"] as const,
    list: (params: Record<string, unknown>) => ["webhook-events", "list", params] as const,
    detail: (eventId: string) => ["webhook-events", "detail", eventId] as const,
  },

  auditLogs: {
    all: ["audit-logs"] as const,
    list: (params: Record<string, unknown>) => ["audit-logs", "list", params] as const,
  },

  settings: {
    all: ["settings"] as const,
    icp: ["settings", "icp"] as const,
    scoring: ["settings", "scoring"] as const,
    routing: ["settings", "routing"] as const,
  },
} as const;
