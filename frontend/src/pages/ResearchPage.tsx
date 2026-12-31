import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Play, Search, Sparkles } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { formatApiError } from "../api/client";
import {
  enqueueAccountResearch,
  fetchAllAccountItems,
  fetchAllResearchReports,
  type EnrichedResearchReport,
} from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import { Badge } from "../components/ui/Badge";
import { Card, CardHeader } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { useToast } from "../components/ui/ToastProvider";
import { ResearchJobTracker } from "../features/research/ResearchJobTracker";
import { ResearchReportCard } from "../features/research/ResearchReportCard";
import { useTrackedResearchJobs } from "../hooks/useResearchJobs";
import { formatDateTime } from "../utils/format";

export function ResearchPage() {
  const queryClient = useQueryClient();
  const { notify } = useToast();
  const { jobs, trackJob, removeJob } = useTrackedResearchJobs();

  const [selectedAccountId, setSelectedAccountId] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [filterAccountId, setFilterAccountId] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [filterEvidence, setFilterEvidence] = useState("");
  const [search, setSearch] = useState("");
  const [selectedReportId, setSelectedReportId] = useState<string | null>(null);

  const accountsQuery = useQuery({
    queryKey: queryKeys.accounts.options,
    queryFn: fetchAllAccountItems,
  });

  const reportsQuery = useQuery({
    queryKey: queryKeys.research.allReports,
    queryFn: fetchAllResearchReports,
  });

  const enqueueMutation = useMutation({
    mutationFn: () => {
      if (!selectedAccountId) {
        throw new Error("Select a target account first.");
      }
      const key =
        idempotencyKey.trim() ||
        `ui-${selectedAccountId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      return enqueueAccountResearch(selectedAccountId, key);
    },
    onSuccess: (job) => {
      const account = (accountsQuery.data ?? []).find((a) => a.id === job.account_id);
      trackJob(job, account?.company_name);
      setIdempotencyKey("");
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({
        type: "info",
        title: "AI Research job queued",
        description: `Job ${job.job_id.slice(0, 8)} (${job.status}) for ${account?.company_name ?? job.account_id}.`,
      });
    },
    onError: (err) => {
      notify({
        type: "error",
        title: "Failed to initiate research",
        description: formatApiError(err),
      });
    },
  });

  const handleEnqueue = (e: FormEvent) => {
    e.preventDefault();
    enqueueMutation.mutate();
  };

  const filteredReports = useMemo(() => {
    const all = reportsQuery.data ?? [];
    const term = search.trim().toLowerCase();
    return all.filter((entry) => {
      if (filterAccountId && entry.report.account_id !== filterAccountId) return false;
      if (filterStatus && entry.report.status !== filterStatus) return false;
      if (filterEvidence === "insufficient" && !entry.report.insufficient_evidence) {
        return false;
      }
      if (filterEvidence === "sufficient" && entry.report.insufficient_evidence) {
        return false;
      }
      if (term) {
        const haystack = [
          entry.company_name,
          entry.normalized_domain,
          entry.report.summary,
          entry.report.icp_relevance,
          entry.report.provider_name,
        ]
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(term)) return false;
      }
      return true;
    });
  }, [reportsQuery.data, filterAccountId, filterStatus, filterEvidence, search]);

  const activeEntry: EnrichedResearchReport | null = useMemo(() => {
    if (filteredReports.length === 0) return null;
    if (selectedReportId) {
      const match = filteredReports.find((r) => r.report.id === selectedReportId);
      if (match) return match;
    }
    return filteredReports[0];
  }, [filteredReports, selectedReportId]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="AI Research"
        description="Asynchronous evidence-grounded account intelligence powered by the configured provider (Mock by default)."
      />

      {/* Initiate Research */}
      <Card>
        <CardHeader
          title="Initiate Account Research"
          description="Enqueues a PostgreSQL-backed WorkflowRun processed asynchronously by the background worker."
        />
        <form
          onSubmit={handleEnqueue}
          className="flex flex-wrap items-end gap-3 p-5 text-xs"
        >
          <div className="min-w-[240px] flex-1">
            <label htmlFor="res-account" className="block font-medium text-slate-700">
              Target Account *
            </label>
            <select
              id="res-account"
              value={selectedAccountId}
              onChange={(e) => setSelectedAccountId(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">Select an account to research…</option>
              {(accountsQuery.data ?? []).map((acc) => (
                <option key={acc.id} value={acc.id}>
                  {acc.company_name} ({acc.normalized_domain}) — {acc.signal_count} signals
                </option>
              ))}
            </select>
          </div>

          <div className="w-full sm:w-64">
            <label htmlFor="res-idem" className="block font-medium text-slate-700">
              Idempotency Key (optional)
            </label>
            <input
              id="res-idem"
              type="text"
              value={idempotencyKey}
              onChange={(e) => setIdempotencyKey(e.target.value)}
              placeholder="Auto-generated if left blank"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>

          <button
            type="submit"
            disabled={!selectedAccountId || enqueueMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            {enqueueMutation.isPending ? "Enqueuing…" : "Start Research Job"}
          </button>
        </form>
      </Card>

      {/* Active / Recent Job Polling */}
      {jobs.length > 0 && (
        <div className="space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Tracked Background Jobs ({jobs.length})
          </h2>
          {jobs.map((job) => (
            <ResearchJobTracker
              key={job.job_id}
              accountId={job.account_id}
              jobId={job.job_id}
              companyName={job.company_name}
              onDismiss={() => removeJob(job.job_id)}
              onSettled={(settled) => {
                if (settled.result_summary?.research_report_id) {
                  setSelectedReportId(settled.result_summary.research_report_id);
                }
              }}
            />
          ))}
        </div>
      )}

      {/* Report Filters */}
      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search report summary, account…"
              aria-label="Search research reports"
              className="w-full rounded-md border border-slate-300 py-1.5 pl-9 pr-3 text-sm"
            />
          </div>

          <select
            value={filterAccountId}
            onChange={(e) => setFilterAccountId(e.target.value)}
            aria-label="Filter reports by account"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All accounts</option>
            {(accountsQuery.data ?? []).map((acc) => (
              <option key={acc.id} value={acc.id}>
                {acc.company_name}
              </option>
            ))}
          </select>

          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            aria-label="Filter reports by status"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All statuses</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
          </select>

          <select
            value={filterEvidence}
            onChange={(e) => setFilterEvidence(e.target.value)}
            aria-label="Filter reports by evidence sufficiency"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All evidence levels</option>
            <option value="sufficient">Sufficient Evidence</option>
            <option value="insufficient">Insufficient Evidence (Review Required)</option>
          </select>
        </div>
      </Card>

      {/* Reports Split View */}
      {reportsQuery.isLoading ? (
        <LoadingState label="Loading AI research reports…" />
      ) : reportsQuery.isError ? (
        <ErrorBanner
          title="Failed to load research reports"
          message={formatApiError(reportsQuery.error)}
        />
      ) : filteredReports.length === 0 ? (
        <EmptyState
          icon={<Sparkles className="h-5 w-5" />}
          title="No research reports found"
          description="Select an account above and run a background research job to generate a grounded AI report."
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Left Report Selector List */}
          <Card className="overflow-hidden lg:col-span-4">
            <CardHeader
              title={`Reports (${filteredReports.length})`}
              description="Select a report to inspect citations and actions."
            />
            <div className="max-h-[700px] divide-y divide-slate-100 overflow-y-auto">
              {filteredReports.map(({ report, company_name, normalized_domain }) => {
                const isSelected = activeEntry?.report.id === report.id;
                return (
                  <button
                    key={report.id}
                    type="button"
                    onClick={() => setSelectedReportId(report.id)}
                    className={`block w-full px-4 py-3.5 text-left text-xs transition-colors ${
                      isSelected ? "bg-slate-100" : "bg-white hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="font-semibold text-slate-900">{company_name}</span>
                      <Badge variant={report.status === "failed" ? "danger" : "success"}>
                        {report.status}
                      </Badge>
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-500">{normalized_domain}</p>
                    <p className="mt-1.5 line-clamp-2 text-slate-600">{report.summary}</p>
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                      <span>{formatDateTime(report.created_at)}</span>
                      {report.insufficient_evidence && (
                        <span className="inline-flex items-center gap-1 font-medium text-amber-700">
                          <AlertTriangle className="h-3 w-3" />
                          Human review
                        </span>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </Card>

          {/* Right Detailed Report Inspector */}
          <div className="lg:col-span-8">
            {activeEntry && (
              <ResearchReportCard
                report={activeEntry.report}
                companyName={activeEntry.company_name}
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
