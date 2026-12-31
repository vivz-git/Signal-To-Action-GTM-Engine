import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  Building2,
  GitBranch,
  Radio,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import { Link } from "react-router-dom";
import { formatApiError } from "../api/client";
import { fetchDashboardSummary, seedDemoData } from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import { Badge, PriorityBadge } from "../components/ui/Badge";
import { Card, CardHeader, StatCard } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { useToast } from "../components/ui/ToastProvider";
import {
  formatConfidence,
  formatDateTime,
  formatLabel,
  formatNumber,
  formatScore,
} from "../utils/format";

export function DashboardPage() {
  const queryClient = useQueryClient();
  const { notify } = useToast();

  const summaryQuery = useQuery({
    queryKey: queryKeys.dashboard,
    queryFn: fetchDashboardSummary,
  });

  const seedMutation = useMutation({
    mutationFn: seedDemoData,
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.accounts.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.signals.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({
        type: "success",
        title: "Synthetic demo workspace loaded",
        description: `${res.accounts_created} accounts and ${res.signals_created} signals added.`,
      });
    },
    onError: (err) => {
      notify({
        type: "error",
        title: "Failed to load demo data",
        description: formatApiError(err),
      });
    },
  });

  const data = summaryQuery.data;

  return (
    <div>
      <PageHeader
        title="GTM Intelligence Overview"
        description="Live summary of target accounts, buying signals, grounded AI research, and human-reviewed GTM actions."
        actions={
          <div className="flex flex-wrap gap-2">
            <Link
              to="/accounts"
              className="rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Manage Accounts
            </Link>
            <Link
              to="/actions?review_status=pending_review"
              className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              Review Pending Actions
            </Link>
          </div>
        }
      />

      {summaryQuery.isLoading ? (
        <LoadingState label="Loading workspace metrics…" />
      ) : summaryQuery.isError ? (
        <ErrorBanner
          title="Could not load dashboard metrics"
          message={formatApiError(summaryQuery.error)}
          action={
            <button
              type="button"
              onClick={() => void summaryQuery.refetch()}
              className="rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-800 hover:bg-rose-50"
            >
              Retry
            </button>
          }
        />
      ) : data ? (
        <div className="space-y-6">
          {/* KPI Strip */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              label="Total Accounts"
              value={formatNumber(data.totalAccounts)}
              sublabel={`${data.scoredAccountsCount} scored · ${data.highPriorityAccounts.length} high priority`}
              icon={<Building2 className="h-4 w-4" />}
            />
            <StatCard
              label="Total Signals"
              value={formatNumber(data.totalSignals)}
              sublabel="Deduplicated observed events"
              icon={<Radio className="h-4 w-4" />}
              tone="info"
            />
            <StatCard
              label="Research Reports"
              value={formatNumber(data.totalReports)}
              sublabel={`${data.completedReportsCount} completed · ${data.failedReportsCount} failed`}
              icon={<Sparkles className="h-4 w-4" />}
              tone="success"
            />
            <StatCard
              label="Pending GTM Actions"
              value={formatNumber(data.pendingActionsCount)}
              sublabel="Awaiting human review"
              icon={<GitBranch className="h-4 w-4" />}
              tone={data.pendingActionsCount > 0 ? "warning" : "default"}
            />
          </div>

          {data.totalAccounts === 0 && (
            <EmptyState
              icon={<Building2 className="h-5 w-5" />}
              title="No accounts in your workspace yet"
              description="Seed the synthetic .example demo dataset or import your target accounts CSV to begin scoring and AI research."
              action={
                <div className="flex flex-wrap justify-center gap-2">
                  <button
                    type="button"
                    onClick={() => seedMutation.mutate()}
                    disabled={seedMutation.isPending}
                    className="rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    {seedMutation.isPending ? "Seeding…" : "Seed Synthetic Demo Data"}
                  </button>
                  <Link
                    to="/accounts"
                    className="rounded-md border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Go to Accounts
                  </Link>
                </div>
              }
            />
          )}

          {/* High-Priority Accounts + Workflow Links */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader
                title="High-Priority Accounts"
                description="Accounts currently scoring in the High priority tier."
                action={
                  <Link
                    to="/accounts"
                    className="inline-flex items-center gap-1 text-xs font-medium text-blue-700 hover:underline"
                  >
                    All Accounts <ArrowRight className="h-3 w-3" />
                  </Link>
                }
              />
              {data.highPriorityAccounts.length === 0 ? (
                <div className="p-6 text-xs text-slate-500">
                  {data.totalAccounts === 0
                    ? "Add or seed accounts to calculate deterministic priority scores."
                    : "No accounts are currently in the High priority tier. Open an account and run deterministic scoring."}
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200 text-xs">
                    <thead className="bg-slate-50 text-left text-slate-500">
                      <tr>
                        <th className="px-4 py-2.5 font-medium">Company</th>
                        <th className="px-4 py-2.5 font-medium">Industry</th>
                        <th className="px-4 py-2.5 font-medium">Score</th>
                        <th className="px-4 py-2.5 font-medium">Signals</th>
                        <th className="px-4 py-2.5 font-medium">Tier</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {data.highPriorityAccounts.slice(0, 6).map((acc) => (
                        <tr key={acc.id} className="hover:bg-slate-50">
                          <td className="px-4 py-3">
                            <Link
                              to={`/accounts/${acc.id}`}
                              className="font-medium text-slate-900 hover:text-blue-700 hover:underline"
                            >
                              {acc.company_name}
                            </Link>
                            <p className="text-[11px] text-slate-500">{acc.normalized_domain}</p>
                          </td>
                          <td className="px-4 py-3 text-slate-600">{acc.industry ?? "—"}</td>
                          <td className="px-4 py-3 font-semibold text-slate-900">
                            {formatScore(acc.current_score?.total_score)}
                          </td>
                          <td className="px-4 py-3 text-slate-600">{acc.signal_count}</td>
                          <td className="px-4 py-3">
                            <PriorityBadge
                              priority={acc.current_score?.priority_tier ?? "low"}
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <Card>
              <CardHeader
                title="Key GTM Workflows"
                description="Jump directly into core operational flows."
              />
              <div className="divide-y divide-slate-100 text-xs">
                {[
                  {
                    to: "/accounts",
                    title: "Ingest & Score Accounts",
                    desc: "Create accounts, import CSVs, and compute ICP scores.",
                    icon: Building2,
                  },
                  {
                    to: "/signals",
                    title: "Capture Buying Signals",
                    desc: "Log or upload SHA-256 deduplicated buying intent signals.",
                    icon: Radio,
                  },
                  {
                    to: "/research",
                    title: "Run Grounded AI Research",
                    desc: "Dispatch async research jobs and inspect evidence gaps.",
                    icon: Sparkles,
                  },
                  {
                    to: "/actions",
                    title: "Approve & Route Actions",
                    desc: "Review AI recommendations and execute deterministic routing.",
                    icon: TrendingUp,
                  },
                  {
                    to: "/exports",
                    title: "Export Formula-Safe CSVs",
                    desc: "Download accounts, signals, reports, and routing decisions.",
                    icon: GitBranch,
                  },
                ].map((item) => {
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.to}
                      to={item.to}
                      className="flex items-start gap-3 px-5 py-3.5 hover:bg-slate-50"
                    >
                      <Icon className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" />
                      <div className="min-w-0 flex-1">
                        <p className="font-medium text-slate-900">{item.title}</p>
                        <p className="mt-0.5 text-slate-500">{item.desc}</p>
                      </div>
                      <ArrowRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
                    </Link>
                  );
                })}
              </div>
            </Card>
          </div>

          {/* Recent Signals & Recent Activity */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader
                title="Recent Buying Signals"
                description="Latest observed account signals ordered by observation time."
                action={
                  <Link
                    to="/signals"
                    className="inline-flex items-center gap-1 text-xs font-medium text-blue-700 hover:underline"
                  >
                    All Signals <ArrowRight className="h-3 w-3" />
                  </Link>
                }
              />
              {data.recentSignals.length === 0 ? (
                <div className="p-6 text-xs text-slate-500">
                  No signals recorded yet.
                </div>
              ) : (
                <div className="divide-y divide-slate-100">
                  {data.recentSignals.map((sig) => (
                    <div key={sig.id} className="px-5 py-3.5 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <Link
                          to={`/accounts/${sig.account_id}`}
                          className="font-semibold text-slate-900 hover:text-blue-700 hover:underline"
                        >
                          {sig.company_name ?? sig.normalized_domain ?? sig.account_id}
                        </Link>
                        <div className="flex items-center gap-1.5">
                          <Badge variant="navy">{formatLabel(sig.signal_type)}</Badge>
                          <Badge variant="neutral">{formatConfidence(sig.confidence)}</Badge>
                        </div>
                      </div>
                      <p className="mt-1.5 line-clamp-2 text-slate-600">
                        {sig.evidence_excerpt}
                      </p>
                      <p className="mt-1 text-[11px] text-slate-400">
                        Observed {formatDateTime(sig.observed_at)} · Source:{" "}
                        {sig.ingestion_source}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <Card>
              <CardHeader
                title="Recent Audit Activity"
                description="Immutable operational trail across accounts, jobs, and routing."
                action={
                  <Link
                    to="/audit-log"
                    className="inline-flex items-center gap-1 text-xs font-medium text-blue-700 hover:underline"
                  >
                    Full Audit Log <ArrowRight className="h-3 w-3" />
                  </Link>
                }
              />
              {data.recentActivities.length === 0 ? (
                <div className="p-6 text-xs text-slate-500">
                  No audit events recorded yet.
                </div>
              ) : (
                <div className="divide-y divide-slate-100">
                  {data.recentActivities.map((entry) => (
                    <div
                      key={entry.id}
                      className="flex items-start justify-between gap-3 px-5 py-3 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono font-semibold text-slate-900">
                            {entry.event_type}
                          </span>
                          <Badge variant="neutral">{entry.entity_type}</Badge>
                        </div>
                        <p className="mt-0.5 text-slate-500">
                          Actor: <span className="font-medium text-slate-700">{entry.actor}</span>
                          {entry.account_id && (
                            <>
                              {" "}
                              ·{" "}
                              <Link
                                to={`/accounts/${entry.account_id}`}
                                className="text-blue-700 hover:underline"
                              >
                                View Account
                              </Link>
                            </>
                          )}
                        </p>
                      </div>
                      <span className="shrink-0 text-[11px] text-slate-400">
                        {formatDateTime(entry.created_at)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        </div>
      ) : null}
    </div>
  );
}
