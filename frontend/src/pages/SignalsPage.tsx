import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Plus, Radio, Search, Upload } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../api/client";
import { fetchAllAccountItems, listSignals } from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import { SIGNAL_TYPES } from "../api/types";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { Pagination } from "../components/ui/Pagination";
import { SignalFormModal } from "../features/signals/SignalFormModal";
import { SignalImportModal } from "../features/signals/SignalImportModal";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import {
  formatConfidence,
  formatDateTime,
  formatLabel,
  isSafeHttpUrl,
} from "../utils/format";

export function SignalsPage() {
  const [search, setSearch] = useState("");
  const [accountId, setAccountId] = useState("");
  const [signalType, setSignalType] = useState("");
  const [minConfidence, setMinConfidence] = useState("");
  const [observedFrom, setObservedFrom] = useState("");
  const [observedTo, setObservedTo] = useState("");
  const [ingestionSource, setIngestionSource] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 15;

  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  const debouncedSearch = useDebouncedValue(search, 250);
  const debouncedSource = useDebouncedValue(ingestionSource, 250);

  const accountsQuery = useQuery({
    queryKey: queryKeys.accounts.options,
    queryFn: fetchAllAccountItems,
  });

  const parsedConfidence =
    minConfidence !== "" && Number.isFinite(Number(minConfidence))
      ? Number(minConfidence)
      : undefined;

  const queryParams = {
    search: debouncedSearch.trim() || undefined,
    account_id: accountId || undefined,
    signal_type: signalType || undefined,
    min_confidence: parsedConfidence,
    observed_from: observedFrom ? new Date(`${observedFrom}T00:00:00Z`).toISOString() : undefined,
    observed_to: observedTo ? new Date(`${observedTo}T23:59:59Z`).toISOString() : undefined,
    ingestion_source: debouncedSource.trim() || undefined,
    page,
    page_size: pageSize,
  };

  const signalsQuery = useQuery({
    queryKey: queryKeys.signals.list(queryParams),
    queryFn: () => listSignals(queryParams),
  });

  const resetFilters = () => {
    setSearch("");
    setAccountId("");
    setSignalType("");
    setMinConfidence("");
    setObservedFrom("");
    setObservedTo("");
    setIngestionSource("");
    setPage(1);
  };

  const hasFilters = Boolean(
    search ||
      accountId ||
      signalType ||
      minConfidence ||
      observedFrom ||
      observedTo ||
      ingestionSource
  );

  return (
    <div>
      <PageHeader
        title="Buying Signals"
        description="Observed buying intent signals with source citations, confidence scores, and SHA-256 deduplication."
        actions={
          <>
            <button
              type="button"
              onClick={() => setImportOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Upload className="h-3.5 w-3.5" />
              Import CSV
            </button>
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800"
            >
              <Plus className="h-3.5 w-3.5" />
              Record Signal
            </button>
          </>
        }
      />

      <Card className="mb-5 p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search excerpt, URL, company…"
              aria-label="Search signals"
              className="w-full rounded-md border border-slate-300 py-1.5 pl-9 pr-3 text-sm focus:border-slate-900 focus:outline-none"
            />
          </div>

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
                {acc.company_name} ({acc.normalized_domain})
              </option>
            ))}
          </select>

          <select
            value={signalType}
            onChange={(e) => {
              setSignalType(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by signal type"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All signal types</option>
            {SIGNAL_TYPES.map((type) => (
              <option key={type} value={type}>
                {formatLabel(type)}
              </option>
            ))}
          </select>

          <select
            value={minConfidence}
            onChange={(e) => {
              setMinConfidence(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by minimum confidence"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">Any confidence</option>
            <option value="0.5">Confidence ≥ 50%</option>
            <option value="0.7">Confidence ≥ 70%</option>
            <option value="0.85">Confidence ≥ 85%</option>
          </select>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-600">
          <div className="flex flex-wrap items-center gap-2">
            <span>Observed from:</span>
            <input
              type="date"
              value={observedFrom}
              onChange={(e) => {
                setObservedFrom(e.target.value);
                setPage(1);
              }}
              aria-label="Observed from date"
              className="rounded-md border border-slate-300 px-2.5 py-1"
            />
            <span>to</span>
            <input
              type="date"
              value={observedTo}
              onChange={(e) => {
                setObservedTo(e.target.value);
                setPage(1);
              }}
              aria-label="Observed to date"
              className="rounded-md border border-slate-300 px-2.5 py-1"
            />
            <input
              type="text"
              value={ingestionSource}
              onChange={(e) => {
                setIngestionSource(e.target.value);
                setPage(1);
              }}
              placeholder="Source (manual, csv, synthetic_demo)"
              aria-label="Filter by ingestion source"
              className="w-56 rounded-md border border-slate-300 px-2.5 py-1"
            />
          </div>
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

      {signalsQuery.isLoading ? (
        <LoadingState label="Loading buying signals…" />
      ) : signalsQuery.isError ? (
        <ErrorBanner
          title="Failed to load signals"
          message={formatApiError(signalsQuery.error)}
        />
      ) : signalsQuery.data && signalsQuery.data.items.length === 0 ? (
        <EmptyState
          icon={<Radio className="h-5 w-5" />}
          title={hasFilters ? "No signals match these filters" : "No signals recorded yet"}
          description={
            hasFilters
              ? "Try relaxing your date, confidence, or search filters."
              : "Record a signal manually or upload a signals CSV."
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
              <button
                type="button"
                onClick={() => setCreateOpen(true)}
                className="rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800"
              >
                Record First Signal
              </button>
            )
          }
        />
      ) : signalsQuery.data ? (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-medium">Account</th>
                  <th className="px-4 py-3 font-medium">Type</th>
                  <th className="px-4 py-3 font-medium">Evidence Excerpt &amp; Source</th>
                  <th className="px-4 py-3 font-medium">Confidence</th>
                  <th className="px-4 py-3 font-medium">Observed At</th>
                  <th className="px-4 py-3 font-medium">Ingestion</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {signalsQuery.data.items.map((sig) => (
                  <tr key={sig.id} className="align-top hover:bg-slate-50">
                    <td className="px-4 py-3 whitespace-nowrap">
                      <Link
                        to={`/accounts/${sig.account_id}`}
                        className="font-semibold text-slate-900 hover:text-blue-700 hover:underline"
                      >
                        {sig.company_name ?? sig.account_id.slice(0, 8)}
                      </Link>
                      {sig.normalized_domain && (
                        <p className="text-[11px] text-slate-500">{sig.normalized_domain}</p>
                      )}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <Badge variant="navy">{formatLabel(sig.signal_type)}</Badge>
                    </td>
                    <td className="max-w-md px-4 py-3 text-slate-700">
                      <p className="leading-relaxed">{sig.evidence_excerpt}</p>
                      {isSafeHttpUrl(sig.source_url) && (
                        <a
                          href={sig.source_url}
                          target="_blank"
                          rel="noreferrer"
                          className="mt-1 inline-flex items-center gap-1 text-[11px] font-medium text-blue-700 hover:underline"
                        >
                          {sig.source_url} <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap font-semibold text-slate-900">
                      {formatConfidence(sig.confidence)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-600">
                      {formatDateTime(sig.observed_at)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-500">
                      {sig.ingestion_source}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={signalsQuery.data.page}
            totalPages={signalsQuery.data.total_pages}
            total={signalsQuery.data.total}
            pageSize={signalsQuery.data.page_size}
            onPageChange={setPage}
          />
        </Card>
      ) : null}

      <SignalFormModal open={createOpen} onClose={() => setCreateOpen(false)} />
      <SignalImportModal open={importOpen} onClose={() => setImportOpen(false)} />
    </div>
  );
}
