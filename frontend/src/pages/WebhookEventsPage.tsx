import { useQuery } from "@tanstack/react-query";
import { Eye, Webhook } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../api/client";
import {
  fetchAllAccountItems,
  getWebhookEvent,
  listWebhookEvents,
} from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import { WEBHOOK_EVENT_TYPES } from "../api/types";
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

export function WebhookEventsPage() {
  const [eventType, setEventType] = useState("");
  const [aggregateType, setAggregateType] = useState("");
  const [aggregateId, setAggregateId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [page, setPage] = useState(1);
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const pageSize = 20;

  const debouncedAggType = useDebouncedValue(aggregateType, 250);
  const debouncedAggId = useDebouncedValue(aggregateId, 250);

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
    event_type: eventType || undefined,
    aggregate_type: debouncedAggType.trim() || undefined,
    aggregate_id: debouncedAggId.trim() || undefined,
    account_id: accountId || undefined,
    page,
    page_size: pageSize,
  };

  const eventsQuery = useQuery({
    queryKey: queryKeys.webhookEvents.list(queryParams),
    queryFn: () => listWebhookEvents(queryParams),
  });

  const detailQuery = useQuery({
    queryKey: queryKeys.webhookEvents.detail(selectedEventId ?? ""),
    queryFn: () => getWebhookEvent(selectedEventId ?? ""),
    enabled: Boolean(selectedEventId),
  });

  const hasFilters = Boolean(eventType || aggregateType || aggregateId || accountId);

  const resetFilters = () => {
    setEventType("");
    setAggregateType("");
    setAggregateId("");
    setAccountId("");
    setPage(1);
  };

  return (
    <div>
      <PageHeader
        title="Webhook Events Outbox"
        description="Read-only transactional outbox history emitted on routing action lifecycle transitions. Outbound HTTP delivery is disabled in this MVP."
      />

      <Card className="mb-5 p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <select
            value={eventType}
            onChange={(e) => {
              setEventType(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by event type"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All event types</option>
            {WEBHOOK_EVENT_TYPES.map((type) => (
              <option key={type} value={type}>
                {type}
              </option>
            ))}
          </select>

          <select
            value={accountId}
            onChange={(e) => {
              setAccountId(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by account"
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
            value={aggregateType}
            onChange={(e) => {
              setAggregateType(e.target.value);
              setPage(1);
            }}
            placeholder="Aggregate type (e.g. routing_action)"
            aria-label="Filter by aggregate type"
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm"
          />

          <input
            type="text"
            value={aggregateId}
            onChange={(e) => {
              setAggregateId(e.target.value);
              setPage(1);
            }}
            placeholder="Aggregate ID (UUID)"
            aria-label="Filter by aggregate ID"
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

      {eventsQuery.isLoading ? (
        <LoadingState label="Loading webhook outbox events…" />
      ) : eventsQuery.isError ? (
        <ErrorBanner
          title="Failed to load webhook events"
          message={formatApiError(eventsQuery.error)}
        />
      ) : eventsQuery.data && eventsQuery.data.items.length === 0 ? (
        <EmptyState
          icon={<Webhook className="h-5 w-5" />}
          title="No webhook events recorded"
          description="Events are written atomically when GTM routing actions are created, approved, dismissed, or routed."
        />
      ) : eventsQuery.data ? (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-medium">Event Type</th>
                  <th className="px-4 py-3 font-medium">Aggregate</th>
                  <th className="px-4 py-3 font-medium">Account</th>
                  <th className="px-4 py-3 font-medium">Version</th>
                  <th className="px-4 py-3 font-medium">Created At</th>
                  <th className="px-4 py-3 text-right font-medium">Payload</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {eventsQuery.data.items.map((evt) => (
                  <tr key={evt.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span className="font-mono font-semibold text-slate-900">
                        {evt.event_type}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant="neutral">{evt.aggregate_type}</Badge>
                      <p className="mt-1 font-mono text-[11px] text-slate-500">
                        {evt.aggregate_id}
                      </p>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      {evt.account_id ? (
                        <Link
                          to={`/accounts/${evt.account_id}`}
                          className="font-medium text-blue-700 hover:underline"
                        >
                          {accountNames.get(evt.account_id) ?? evt.account_id.slice(0, 8)}
                        </Link>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <Badge variant="navy">{evt.event_version}</Badge>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-600">
                      {formatDateTime(evt.created_at)}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => setSelectedEventId(evt.id)}
                        className="inline-flex items-center gap-1 rounded border border-slate-200 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Inspect JSON
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={eventsQuery.data.page}
            totalPages={eventsQuery.data.total_pages}
            total={eventsQuery.data.total}
            pageSize={eventsQuery.data.page_size}
            onPageChange={setPage}
          />
        </Card>
      ) : null}

      <Modal
        open={Boolean(selectedEventId)}
        onClose={() => setSelectedEventId(null)}
        title="Webhook Event Payload"
        description={
          detailQuery.data
            ? `${detailQuery.data.event_type} · ${detailQuery.data.event_version}`
            : "Loading event…"
        }
        maxWidthClass="max-w-2xl"
      >
        {detailQuery.isLoading ? (
          <LoadingState label="Loading event payload…" />
        ) : detailQuery.isError ? (
          <ErrorBanner message={formatApiError(detailQuery.error)} />
        ) : detailQuery.data ? (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-1 gap-3 rounded-md border border-slate-200 bg-slate-50 p-3 sm:grid-cols-2">
              <div>
                <span className="text-slate-500">Event ID</span>
                <p className="font-mono text-slate-900">{detailQuery.data.id}</p>
              </div>
              <div>
                <span className="text-slate-500">Timestamp</span>
                <p className="text-slate-900">
                  {formatDateTime(detailQuery.data.created_at)}
                </p>
              </div>
              <div className="sm:col-span-2">
                <span className="text-slate-500">Idempotency Key</span>
                <p className="font-mono text-slate-900">{detailQuery.data.idempotency_key}</p>
              </div>
            </div>
            <JsonViewer data={detailQuery.data.payload_json} title="payload_json" />
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
