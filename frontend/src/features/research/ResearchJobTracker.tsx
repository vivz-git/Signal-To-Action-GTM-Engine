import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, Loader2, X, XCircle } from "lucide-react";
import { useEffect, useRef } from "react";
import { getAccountResearchJob } from "../../api/endpoints";
import { queryKeys } from "../../api/queryKeys";
import type { ResearchJobOut } from "../../api/types";
import { formatDateTime } from "../../utils/format";
import { JobStatusBadge } from "../../components/ui/Badge";

export function ResearchJobTracker({
  accountId,
  jobId,
  companyName,
  onDismiss,
  onSettled,
}: {
  accountId: string;
  jobId: string;
  companyName?: string;
  onDismiss?: () => void;
  onSettled?: (job: ResearchJobOut) => void;
}) {
  const queryClient = useQueryClient();
  const settledRef = useRef(false);

  const jobQuery = useQuery({
    queryKey: queryKeys.accounts.researchJob(accountId, jobId),
    queryFn: () => getAccountResearchJob(accountId, jobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "completed" || status === "failed") {
        return false;
      }
      return 2000;
    },
  });

  const job = jobQuery.data;

  useEffect(() => {
    if (!job || settledRef.current) return;
    if (job.status === "completed" || job.status === "failed") {
      settledRef.current = true;
      void queryClient.invalidateQueries({
        queryKey: queryKeys.accounts.detail(accountId),
      });
      void queryClient.invalidateQueries({
        queryKey: ["accounts", "detail", accountId, "reports"],
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.research.allReports });
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      onSettled?.(job);
    }
  }, [job, accountId, queryClient, onSettled]);

  const status = job?.status ?? "pending";
  const isTerminal = status === "completed" || status === "failed";

  return (
    <div className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-slate-200 bg-white p-4 text-xs shadow-sm">
      <div className="flex items-start gap-3">
        <div className="mt-0.5">
          {status === "completed" ? (
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
          ) : status === "failed" ? (
            <XCircle className="h-4 w-4 text-rose-600" />
          ) : status === "running" ? (
            <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
          ) : (
            <Clock className="h-4 w-4 text-amber-600" />
          )}
        </div>
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-slate-900">
              {companyName ? `Research Job · ${companyName}` : "Background Research Job"}
            </span>
            <JobStatusBadge status={status} />
            <span className="font-mono text-[11px] text-slate-400">
              {jobId.slice(0, 8)}
            </span>
          </div>
          {job ? (
            <p className="text-slate-600">
              Attempt {job.attempt_count}/{job.max_attempts} · Queued{" "}
              {formatDateTime(job.created_at)}
              {job.completed_at && ` · Finished ${formatDateTime(job.completed_at)}`}
              {!isTerminal && " · Polling PostgreSQL worker every 2s…"}
            </p>
          ) : (
            <p className="text-slate-500">Fetching job status…</p>
          )}
          {job?.error_message && (
            <p className="rounded bg-rose-50 px-2 py-1 text-rose-700">{job.error_message}</p>
          )}
          {job?.result_summary?.research_report_id && (
            <p className="text-emerald-700">
              Report generated ({job.result_summary.cited_signal_count ?? 0} cited signals
              {job.result_summary.insufficient_evidence
                ? ", insufficient evidence flagged"
                : ""}
              ).
            </p>
          )}
        </div>
      </div>

      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss job tracker"
          className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}
