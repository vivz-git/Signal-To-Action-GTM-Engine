import { useQuery } from "@tanstack/react-query";
import { GitBranch, Search, ShieldAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { formatApiError } from "../api/client";
import { fetchAllAccountItems, listRoutingActions } from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import { ACTION_TYPES, type RoutingActionOut } from "../api/types";
import { ActionStateBadge, Badge, PriorityBadge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { Pagination } from "../components/ui/Pagination";
import { ActionDetailDrawer } from "../features/routing/ActionDetailDrawer";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import { formatDateTime } from "../utils/format";

export function ActionsPage() {
  const [searchParams, setSearchParams] = useSearchParams();

  const [reviewStatus, setReviewStatus] = useState(
    () => searchParams.get("review_status") ?? ""
  );
  const [priority, setPriority] = useState(() => searchParams.get("priority") ?? "");
  const [accountId, setAccountId] = useState(() => searchParams.get("account_id") ?? "");
  const [recommendedAction, setRecommendedAction] = useState("");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<"created_at" | "priority">("created_at");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const pageSize = 15;

  const [selectedAction, setSelectedAction] = useState<RoutingActionOut | null>(null);

  const debouncedSearch = useDebouncedValue(search, 250);

  const accountsQuery = useQuery({
    queryKey: queryKeys.accounts.options,
    queryFn: fetchAllAccountItems,
  });

  const accountMap = useMemo(() => {
    const map = new Map<string, { name: string; domain: string }>();
    for (const acc of accountsQuery.data ?? []) {
      map.set(acc.id, { name: acc.company_name, domain: acc.normalized_domain });
    }
    return map;
  }, [accountsQuery.data]);

  const queryParams = {
    review_status: reviewStatus || undefined,
    priority: priority || undefined,
    account_id: accountId || undefined,
    recommended_action: recommendedAction || undefined,
    search: debouncedSearch.trim() || undefined,
    sort_by: sortBy,
    sort_dir: sortDir,
    page,
    page_size: pageSize,
  };

  const actionsQuery = useQuery({
    queryKey: queryKeys.routingActions.list(queryParams),
    queryFn: () => listRoutingActions(queryParams),
  });

  const resetFilters = () => {
    setReviewStatus("");
    setPriority("");
    setAccountId("");
    setRecommendedAction("");
    setSearch("");
    setSortBy("created_at");
    setSortDir("desc");
    setPage(1);
    setSearchParams({});
  };

  const hasFilters = Boolean(
    reviewStatus || priority || accountId || recommendedAction || search
  );

  return (
    <div>
      <PageHeader
        title="GTM Actions Queue"
        description="Human-in-the-loop review and deterministic GTM routing with insufficient-evidence safeguards."
      />

      <Card className="mb-5 p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="relative lg:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search company, owner, rationale…"
              aria-label="Search GTM actions"
              className="w-full rounded-md border border-slate-300 py-1.5 pl-9 pr-3 text-sm"
            />
          </div>

          <select
            value={reviewStatus}
            onChange={(e) => {
              setReviewStatus(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by review status"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All review statuses</option>
            <option value="pending_review">Pending Review</option>
            <option value="approved">Approved</option>
            <option value="dismissed">Dismissed</option>
          </select>

          <select
            value={priority}
            onChange={(e) => {
              setPriority(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by priority"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All priorities</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>

          <select
            value={recommendedAction}
            onChange={(e) => {
              setRecommendedAction(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by action type"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All action types</option>
            {ACTION_TYPES.map((type) => (
              <option key={type} value={type}>
                {type}
              </option>
            ))}
          </select>

          <select
            value={`${sortBy}:${sortDir}`}
            onChange={(e) => {
              const [by, dir] = e.target.value.split(":") as [
                "created_at" | "priority",
                "asc" | "desc",
              ];
              setSortBy(by);
              setSortDir(dir);
              setPage(1);
            }}
            aria-label="Sort GTM actions"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="created_at:desc">Newest first</option>
            <option value="created_at:asc">Oldest first</option>
            <option value="priority:desc">Highest priority</option>
            <option value="priority:asc">Lowest priority</option>
          </select>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs">
          <select
            value={accountId}
            onChange={(e) => {
              setAccountId(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by account"
            className="w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs sm:w-72"
          >
            <option value="">All accounts</option>
            {(accountsQuery.data ?? []).map((acc) => (
              <option key={acc.id} value={acc.id}>
                {acc.company_name} ({acc.normalized_domain})
              </option>
            ))}
          </select>

          {hasFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="font-medium text-blue-700 hover:underline"
            >
              Clear filters
            </button>
          )}
        </div>
      </Card>

      {actionsQuery.isLoading ? (
        <LoadingState label="Loading GTM routing actions…" />
      ) : actionsQuery.isError ? (
        <ErrorBanner
          title="Failed to load GTM actions"
          message={formatApiError(actionsQuery.error)}
        />
      ) : actionsQuery.data && actionsQuery.data.items.length === 0 ? (
        <EmptyState
          icon={<GitBranch className="h-5 w-5" />}
          title={hasFilters ? "No actions match these filters" : "No GTM actions queued yet"}
          description={
            hasFilters
              ? "Try adjusting the status, priority, or account filters."
              : "Run AI Research on an account and queue suggested actions from a completed report."
          }
          action={
            hasFilters ? (
              <button
                type="button"
                onClick={resetFilters}
                className="rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Reset Filters
              </button>
            ) : (
              <Link
                to="/research"
                className="rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800"
              >
                Go to AI Research
              </Link>
            )
          }
        />
      ) : actionsQuery.data ? (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-medium">Account</th>
                  <th className="px-4 py-3 font-medium">Recommended Action</th>
                  <th className="px-4 py-3 font-medium">State</th>
                  <th className="px-4 py-3 font-medium">Priority</th>
                  <th className="px-4 py-3 font-medium">Owner / Queue</th>
                  <th className="px-4 py-3 font-medium">Safeguard</th>
                  <th className="px-4 py-3 font-medium">Created</th>
                  <th className="px-4 py-3 text-right font-medium">Inspect</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {actionsQuery.data.items.map((action) => {
                  const accountInfo = accountMap.get(action.account_id);
                  const safeguardTriggered = Boolean(
                    action.routing_explanation?.safeguard?.triggered
                  );

                  return (
                    <tr key={action.id} className="hover:bg-slate-50">
                      <td className="px-4 py-3">
                        <Link
                          to={`/accounts/${action.account_id}`}
                          className="font-semibold text-slate-900 hover:text-blue-700 hover:underline"
                        >
                          {accountInfo?.name ?? action.account_id.slice(0, 8)}
                        </Link>
                        {accountInfo?.domain && (
                          <p className="text-[11px] text-slate-500">{accountInfo.domain}</p>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-mono font-medium text-slate-900">
                          {action.recommended_action}
                        </p>
                        <p className="mt-0.5 line-clamp-1 max-w-xs text-slate-500">
                          {action.rationale}
                        </p>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <ActionStateBadge
                          reviewStatus={action.review_status}
                          routingQueue={action.routing_queue}
                        />
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <PriorityBadge priority={action.priority} />
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <p className="font-mono text-slate-900">{action.recommended_owner}</p>
                        <p className="text-[11px] text-slate-500">
                          {action.routing_queue ?? "Unrouted"}
                        </p>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        {safeguardTriggered ? (
                          <Badge variant="warning">
                            <ShieldAlert className="h-3 w-3" />
                            Safeguard
                          </Badge>
                        ) : action.routing_explanation?.override?.applied ? (
                          <Badge variant="info">Override</Badge>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap text-slate-500">
                        {formatDateTime(action.created_at)}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => setSelectedAction(action)}
                          className="rounded bg-slate-900 px-2.5 py-1 font-medium text-white hover:bg-slate-800"
                        >
                          {action.review_status === "pending_review"
                            ? "Review"
                            : action.review_status === "approved" && !action.routing_queue
                              ? "Route"
                              : "Details"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pagination
            page={actionsQuery.data.page}
            totalPages={actionsQuery.data.total_pages}
            total={actionsQuery.data.total}
            pageSize={actionsQuery.data.page_size}
            onPageChange={setPage}
          />
        </Card>
      ) : null}

      <ActionDetailDrawer
        action={selectedAction}
        companyName={
          selectedAction ? accountMap.get(selectedAction.account_id)?.name : undefined
        }
        onClose={() => setSelectedAction(null)}
        onUpdated={(updated) => setSelectedAction(updated)}
      />
    </div>
  );
}
