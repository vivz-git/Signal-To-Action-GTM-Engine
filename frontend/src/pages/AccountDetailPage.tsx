import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ExternalLink,
  Mail,
  Pencil,
  Plus,
  Sparkles,
  User,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { formatApiError } from "../api/client";
import {
  enqueueAccountResearch,
  getAccountDetail,
  listAccountReports,
  listAccountScores,
  scoreAccount,
} from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import { AccountFormModal } from "../features/accounts/AccountFormModal";
import { ScoreBreakdownCard } from "../features/accounts/ScoreBreakdownCard";
import { ResearchJobTracker } from "../features/research/ResearchJobTracker";
import { ResearchReportCard } from "../features/research/ResearchReportCard";
import { SignalFormModal } from "../features/signals/SignalFormModal";
import { useTrackedResearchJobs } from "../hooks/useResearchJobs";
import { AccountStatusBadge, Badge } from "../components/ui/Badge";
import { Card, CardHeader } from "../components/ui/Card";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { useToast } from "../components/ui/ToastProvider";
import {
  formatConfidence,
  formatDateTime,
  formatLabel,
  formatNumber,
  isSafeHttpUrl,
} from "../utils/format";

export function AccountDetailPage() {
  const { accountId = "" } = useParams<{ accountId: string }>();
  const queryClient = useQueryClient();
  const { notify } = useToast();
  const { jobs, trackJob, removeJob } = useTrackedResearchJobs();

  const [editOpen, setEditOpen] = useState(false);
  const [addSignalOpen, setAddSignalOpen] = useState(false);

  const detailQuery = useQuery({
    queryKey: queryKeys.accounts.detail(accountId),
    queryFn: () => getAccountDetail(accountId),
    enabled: Boolean(accountId),
  });

  const scoresQuery = useQuery({
    queryKey: queryKeys.accounts.scores(accountId, { page: 1, page_size: 10 }),
    queryFn: () => listAccountScores(accountId, 1, 10),
    enabled: Boolean(accountId),
  });

  const reportsQuery = useQuery({
    queryKey: queryKeys.accounts.reports(accountId, { page: 1, page_size: 10 }),
    queryFn: () => listAccountReports(accountId, 1, 10),
    enabled: Boolean(accountId),
  });

  const scoreMutation = useMutation({
    mutationFn: () => scoreAccount(accountId),
    onSuccess: (score) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.accounts.detail(accountId) });
      void queryClient.invalidateQueries({
        queryKey: ["accounts", "detail", accountId, "scores"],
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({
        type: "success",
        title: "Account scored",
        description: `Total Score: ${score.total_score.toFixed(1)} (${score.priority_tier.toUpperCase()} tier)`,
      });
    },
    onError: (err) => {
      notify({
        type: "error",
        title: "Scoring failed",
        description: formatApiError(err),
      });
    },
  });

  const researchMutation = useMutation({
    mutationFn: () => {
      const idemKey = `ui-${accountId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      return enqueueAccountResearch(accountId, idemKey);
    },
    onSuccess: (job) => {
      trackJob(job, detailQuery.data?.company_name);
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({
        type: "info",
        title: "AI Research job queued",
        description: `Job ${job.job_id.slice(0, 8)} is ${job.status}. Tracking progress automatically.`,
      });
    },
    onError: (err) => {
      notify({
        type: "error",
        title: "Failed to enqueue AI research",
        description: formatApiError(err),
      });
    },
  });

  const accountJobs = jobs.filter((j) => j.account_id === accountId);

  if (detailQuery.isLoading) {
    return <LoadingState label="Loading account workspace…" />;
  }

  if (detailQuery.isError) {
    return (
      <ErrorBanner
        title="Unable to load account"
        message={formatApiError(detailQuery.error)}
        action={
          <Link
            to="/accounts"
            className="rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-800 hover:bg-rose-50"
          >
            Back to Accounts
          </Link>
        }
      />
    );
  }

  const account = detailQuery.data;
  if (!account) return null;

  const reports = reportsQuery.data?.items ?? (account.latest_report ? [account.latest_report] : []);

  return (
    <div className="space-y-6">
      <PageHeader
        title={account.company_name}
        description={`${account.normalized_domain} · ${account.industry ?? "Industry unspecified"} · ${formatNumber(account.employee_count)} employees · ${account.country ?? "Country unspecified"}`}
        breadcrumbs={[
          { label: "Accounts", to: "/accounts" },
          { label: account.company_name },
        ]}
        actions={
          <>
            <button
              type="button"
              onClick={() => setEditOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Pencil className="h-3.5 w-3.5" />
              Edit Account
            </button>
            <button
              type="button"
              onClick={() => setAddSignalOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Signal
            </button>
            <button
              type="button"
              onClick={() => researchMutation.mutate()}
              disabled={researchMutation.isPending}
              className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {researchMutation.isPending ? "Queueing Research…" : "Start AI Research"}
            </button>
          </>
        }
      />

      {/* Active Research Job Trackers */}
      {accountJobs.length > 0 && (
        <div className="space-y-2">
          {accountJobs.map((job) => (
            <ResearchJobTracker
              key={job.job_id}
              accountId={job.account_id}
              jobId={job.job_id}
              companyName={account.company_name}
              onDismiss={() => removeJob(job.job_id)}
            />
          ))}
        </div>
      )}

      {/* Firmographics Summary + Contacts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title="Account Profile"
            action={<AccountStatusBadge status={account.account_status} />}
          />
          <div className="grid grid-cols-2 gap-4 p-5 text-xs sm:grid-cols-3">
            <div>
              <p className="text-slate-500">Normalized Domain</p>
              <p className="mt-1 font-mono font-medium text-slate-900">
                {account.normalized_domain}
              </p>
            </div>
            <div>
              <p className="text-slate-500">Website</p>
              {isSafeHttpUrl(account.website_url) ? (
                <a
                  href={account.website_url ?? undefined}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1 inline-flex items-center gap-1 font-medium text-blue-700 hover:underline"
                >
                  Visit site <ExternalLink className="h-3 w-3" />
                </a>
              ) : (
                <p className="mt-1 text-slate-700">—</p>
              )}
            </div>
            <div>
              <p className="text-slate-500">Industry</p>
              <p className="mt-1 font-medium text-slate-900">{account.industry ?? "—"}</p>
            </div>
            <div>
              <p className="text-slate-500">Employees</p>
              <p className="mt-1 font-medium text-slate-900">
                {formatNumber(account.employee_count)}
              </p>
            </div>
            <div>
              <p className="text-slate-500">Country</p>
              <p className="mt-1 font-medium text-slate-900">{account.country ?? "—"}</p>
            </div>
            <div>
              <p className="text-slate-500">Total Signals</p>
              <p className="mt-1 font-medium text-slate-900">{account.signal_count}</p>
            </div>
          </div>
        </Card>

        <Card>
          <CardHeader
            title={`Contacts (${account.contacts.length})`}
            description="Primary and secondary stakeholders."
          />
          {account.contacts.length === 0 ? (
            <div className="p-5 text-xs text-slate-500">No contacts attached to this account.</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {account.contacts.map((contact) => (
                <div key={contact.id} className="p-4 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-slate-900">
                      <User className="h-3.5 w-3.5 text-slate-400" />
                      {contact.full_name}
                    </span>
                    {contact.is_primary && <Badge variant="info">Primary</Badge>}
                  </div>
                  {(contact.title || contact.department || contact.seniority) && (
                    <p className="mt-1 text-slate-600">
                      {[contact.title, contact.department, contact.seniority]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  )}
                  {contact.email && (
                    <p className="mt-1 inline-flex items-center gap-1 text-slate-500">
                      <Mail className="h-3 w-3" />
                      {contact.email}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Deterministic Score */}
      <ScoreBreakdownCard
        currentScore={account.current_score}
        scoreHistory={scoresQuery.data?.items ?? []}
        onRecalculate={() => scoreMutation.mutate()}
        isRecalculating={scoreMutation.isPending}
      />

      {/* Signals */}
      <Card>
        <CardHeader
          title={`Buying Signals (${account.signal_count})`}
          description="Deduplicated buying intent signals observed for this account."
          action={
            <button
              type="button"
              onClick={() => setAddSignalOpen(true)}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Signal
            </button>
          }
        />
        {account.recent_signals.length === 0 ? (
          <div className="p-5 text-xs text-slate-500">
            No buying signals recorded for this account yet.
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {account.recent_signals.map((sig) => (
              <div key={sig.id} className="p-4 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Badge variant="navy">{formatLabel(sig.signal_type)}</Badge>
                    <span className="font-medium text-slate-700">
                      Confidence: {formatConfidence(sig.confidence)}
                    </span>
                    <span className="text-slate-400">·</span>
                    <span className="text-slate-500">
                      Observed {formatDateTime(sig.observed_at)}
                    </span>
                  </div>
                  {isSafeHttpUrl(sig.source_url) && (
                    <a
                      href={sig.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-medium text-blue-700 hover:underline"
                    >
                      Source <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
                <p className="mt-2 text-sm text-slate-800">{sig.evidence_excerpt}</p>
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* AI Research Reports */}
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900">
            AI Research Reports ({reports.length})
          </h2>
          <Link to="/research" className="text-xs font-medium text-blue-700 hover:underline">
            Open AI Research Hub →
          </Link>
        </div>
        {reports.length === 0 ? (
          <Card className="p-6 text-xs text-slate-500">
            No research reports generated for this account yet. Click{" "}
            <strong className="font-medium text-slate-700">Start AI Research</strong> above
            to enqueue a background worker job.
          </Card>
        ) : (
          reports.map((report) => (
            <ResearchReportCard
              key={report.id}
              report={report}
              companyName={account.company_name}
            />
          ))
        )}
      </div>

      <AccountFormModal
        open={editOpen}
        onClose={() => setEditOpen(false)}
        account={account}
      />

      <SignalFormModal
        open={addSignalOpen}
        onClose={() => setAddSignalOpen(false)}
        presetAccountId={account.id}
      />
    </div>
  );
}
