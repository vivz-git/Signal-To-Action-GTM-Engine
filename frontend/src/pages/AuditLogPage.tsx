import { useQuery } from "@tanstack/react-query";
import { Eye, ScrollText } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../api/client";
import { fetchAllAccountItems, listAuditLogs } from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import type { AuditLogOut } from "../api/types";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { JsonViewer } from "../components/ui/JsonViewer";
import { LoadingState } from "../components/ui/LoadingState";
import { Modal } from "../components/ui/Modal";
import { PageHeader } from "../components/ui/PageHeader";
import { Pagination } from "../components/ui/Pagination";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import { formatDateTime } from "../utils/format";

export function AuditLogPage() {
  const [accountId, setAccountId] = useState("");
  const [eventType, setEventType] = useState("");
  const [entityType, setEntityType] = useState("");
  const [page, setPage] = useState(1);
  const [selectedEntry, setSelectedEntry] = useState<AuditLogOut | null>(null);
  const pageSize = 25;

  const debouncedEventType = useDebouncedValue(eventType, 250);
  const debouncedEntityType = useDebouncedValue(entityType, 250);

  const accountsQuery = useQuery({
    queryKey: queryKeys.accounts.options,
    queryFn: fetchAllAccountItems,
  });

  const accountNames = useMemo(() => {
    const map = new Map<string, string>();
    for (const acc of accountsQuery.data ?? []) {
      map.set(acc.id, acc.company_name);
    }
    return map;
  }, [accountsQuery.data]);

  const queryParams = {
    account_id: accountId || undefined,
    event_type: debouncedEventType.trim() || undefined,
    entity_type: debouncedEntityType.trim() || undefined,
    page,
    page_size: pageSize,
  };

  const logsQuery = useQuery({
    queryKey: queryKeys.auditLogs.list(queryParams),
    queryFn: () => listAuditLogs(queryParams),
  });

  const hasFilters = Boolean(accountId || eventType || entityType);

  const resetFilters = () => {
    setAccountId("");
    setEventType("");
    setEntityType("");
    setPage(1);
  };

  return (
    <div>
      <PageHeader
        title="Audit Log"
        description="Immutable operational log of ingestion, scoring, AI research jobs, human reviews, routing, and configuration changes."
      />

      <Card className="mb-5 p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <select
            value={accountId}
            onChange={(e) => {
              setAccountId(e.target.value);
              setPage(1);
            }}
            aria-label="Filter audit logs by account"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All accounts</option>
            {(accountsQuery.data ?? []).map((acc) => (
              <option key={acc.id} value={acc.id}>
                {acc.company_name}
              </option>
            ))}
          </select>

          <input
            type="text"
            value={eventType}
            onChange={(e) => {
              setEventType(e.target.value);
              setPage(1);
            }}
            placeholder="Exact event type (e.g. account_created)"
            aria-label="Filter by event type"
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm"
          />

          <input
            type="text"
            value={entityType}
            onChange={(e) => {
              setEntityType(e.target.value);
              setPage(1);
            }}
            placeholder="Entity type (e.g. account, routing_action)"
            aria-label="Filter by entity type"
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        {hasFilters && (
          <div className="mt-3 flex justify-end">
            <button
              type="button"
              onClick={resetFilters}
              className="text-xs font-medium text-blue-700 hover:underline"
            >
              Clear filters
            </button>
          </div>
        )}
      </Card>

      {logsQuery.isLoading ? (
        <LoadingState label="Loading audit log entries…" />
      ) : logsQuery.isError ? (
        <ErrorBanner
          title="Failed to load audit logs"
          message={formatApiError(logsQuery.error)}
        />
      ) : logsQuery.data && logsQuery.data.items.length === 0 ? (
        <EmptyState
          icon={<ScrollText className="h-5 w-5" />}
          title="No audit events found"
          description="Audit events are automatically recorded whenever workspace data or settings change."
        />
      ) : logsQuery.data ? (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-medium">Timestamp</th>
                  <th className="px-4 py-3 font-medium">Event Type</th>
                  <th className="px-4 py-3 font-medium">Actor</th>
                  <th className="px-4 py-3 font-medium">Entity</th>
                  <th className="px-4 py-3 font-medium">Account</th>
                  <th className="px-4 py-3 text-right font-medium">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {logsQuery.data.items.map((entry) => (
                  <tr key={entry.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 whitespace-nowrap text-slate-600">
                      {formatDateTime(entry.created_at)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span className="font-mono font-semibold text-slate-900">
                        {entry.event_type}
                      </span>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-700">
                      {entry.actor}
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant="neutral">{entry.entity_type}</Badge>
                      <p className="mt-1 font-mono text-[11px] text-slate-500">
                        {entry.entity_id}
                      </p>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      {entry.account_id ? (
                        <Link
                          to={`/accounts/${entry.account_id}`}
                          className="font-medium text-blue-700 hover:underline"
                        >
                          {accountNames.get(entry.account_id) ?? entry.account_id.slice(0, 8)}
                        </Link>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => setSelectedEntry(entry)}
                        className="inline-flex items-center gap-1 rounded border border-slate-200 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={logsQuery.data.page}
            totalPages={logsQuery.data.total_pages}
            total={logsQuery.data.total}
            pageSize={logsQuery.data.page_size}
            onPageChange={setPage}
          />
        </Card>
      ) : null}

      <Modal
        open={Boolean(selectedEntry)}
        onClose={() => setSelectedEntry(null)}
        title="Audit Log Event Details"
        description={
          selectedEntry
            ? `${selectedEntry.event_type} · ${formatDateTime(selectedEntry.created_at)}`
            : ""
        }
        maxWidthClass="max-w-2xl"
      >
        {selectedEntry && (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-1 gap-3 rounded-md border border-slate-200 bg-slate-50 p-3 sm:grid-cols-2">
              <div>
                <span className="text-slate-500">Audit ID</span>
                <p className="font-mono text-slate-900">{selectedEntry.id}</p>
              </div>
              <div>
                <span className="text-slate-500">Actor</span>
                <p className="font-medium text-slate-900">{selectedEntry.actor}</p>
              </div>
              <div>
                <span className="text-slate-500">Entity</span>
                <p className="font-mono text-slate-900">
                  {selectedEntry.entity_type} ({selectedEntry.entity_id})
                </p>
              </div>
              <div>
                <span className="text-slate-500">Workflow Run ID</span>
                <p className="font-mono text-slate-900">
                  {selectedEntry.workflow_run_id ?? "—"}
                </p>
              </div>
            </div>
            <JsonViewer data={selectedEntry.details} title="details" />
          </div>
        )}
      </Modal>
    </div>
  );
}
