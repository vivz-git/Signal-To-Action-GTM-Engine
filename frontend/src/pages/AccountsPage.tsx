import { useQuery } from "@tanstack/react-query";
import { Building2, Pencil, Plus, Search, Upload } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../api/client";
import { listAccounts } from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import type { AccountOut } from "../api/types";
import { AccountStatusBadge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { Pagination } from "../components/ui/Pagination";
import { AccountFormModal } from "../features/accounts/AccountFormModal";
import { AccountImportModal } from "../features/accounts/AccountImportModal";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import { formatDateOnly, formatNumber } from "../utils/format";

export function AccountsPage() {
  const [search, setSearch] = useState("");
  const [industry, setIndustry] = useState("");
  const [country, setCountry] = useState("");
  const [accountStatus, setAccountStatus] = useState("");
  const [minEmployees, setMinEmployees] = useState("");
  const [maxEmployees, setMaxEmployees] = useState("");
  const [sortBy, setSortBy] = useState<"created_at" | "company_name" | "employee_count">(
    "created_at"
  );
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const pageSize = 15;

  const [createOpen, setCreateOpen] = useState(false);
  const [editAccount, setEditAccount] = useState<AccountOut | null>(null);
  const [importOpen, setImportOpen] = useState(false);

  const debouncedSearch = useDebouncedValue(search, 250);
  const debouncedIndustry = useDebouncedValue(industry, 250);
  const debouncedCountry = useDebouncedValue(country, 250);

  const parsedMinEmp =
    minEmployees.trim() && Number(minEmployees) >= 1 ? Number(minEmployees) : undefined;
  const parsedMaxEmp =
    maxEmployees.trim() && Number(maxEmployees) >= 1 ? Number(maxEmployees) : undefined;

  const queryParams = {
    search: debouncedSearch.trim() || undefined,
    industry: debouncedIndustry.trim() || undefined,
    country: debouncedCountry.trim() || undefined,
    account_status: accountStatus || undefined,
    min_employees: parsedMinEmp,
    max_employees: parsedMaxEmp,
    sort_by: sortBy,
    sort_order: sortOrder,
    page,
    page_size: pageSize,
  };

  const accountsQuery = useQuery({
    queryKey: queryKeys.accounts.list(queryParams),
    queryFn: () => listAccounts(queryParams),
  });

  const resetFilters = () => {
    setSearch("");
    setIndustry("");
    setCountry("");
    setAccountStatus("");
    setMinEmployees("");
    setMaxEmployees("");
    setSortBy("created_at");
    setSortOrder("desc");
    setPage(1);
  };

  const hasFilters = Boolean(
    search || industry || country || accountStatus || minEmployees || maxEmployees
  );

  return (
    <div>
      <PageHeader
        title="Target Accounts"
        description="Normalized B2B account directory with firmographics, deterministic scoring, and CSV ingestion."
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
              Add Account
            </button>
          </>
        }
      />

      {/* Filter Bar */}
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
              placeholder="Search company, domain, industry…"
              aria-label="Search accounts"
              className="w-full rounded-md border border-slate-300 py-1.5 pl-9 pr-3 text-sm focus:border-slate-900 focus:outline-none"
            />
          </div>

          <input
            type="text"
            value={industry}
            onChange={(e) => {
              setIndustry(e.target.value);
              setPage(1);
            }}
            placeholder="Industry (e.g. FinTech)"
            aria-label="Filter by industry"
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
          />

          <input
            type="text"
            value={country}
            onChange={(e) => {
              setCountry(e.target.value);
              setPage(1);
            }}
            placeholder="Country (e.g. US)"
            aria-label="Filter by country"
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
          />

          <select
            value={accountStatus}
            onChange={(e) => {
              setAccountStatus(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by account status"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
          >
            <option value="">All statuses</option>
            <option value="active">active</option>
            <option value="paused">paused</option>
            <option value="archived">archived</option>
          </select>

          <div className="flex gap-2">
            <select
              value={`${sortBy}:${sortOrder}`}
              onChange={(e) => {
                const [by, order] = e.target.value.split(":") as [
                  "created_at" | "company_name" | "employee_count",
                  "asc" | "desc",
                ];
                setSortBy(by);
                setSortOrder(order);
                setPage(1);
              }}
              aria-label="Sort accounts"
              className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
            >
              <option value="created_at:desc">Newest first</option>
              <option value="created_at:asc">Oldest first</option>
              <option value="company_name:asc">Name A–Z</option>
              <option value="company_name:desc">Name Z–A</option>
              <option value="employee_count:desc">Largest team</option>
              <option value="employee_count:asc">Smallest team</option>
            </select>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <span>Employees:</span>
            <input
              type="number"
              min={1}
              value={minEmployees}
              onChange={(e) => {
                setMinEmployees(e.target.value);
                setPage(1);
              }}
              placeholder="Min"
              aria-label="Minimum employees"
              className="w-24 rounded-md border border-slate-300 px-2.5 py-1 text-xs"
            />
            <span>–</span>
            <input
              type="number"
              min={1}
              value={maxEmployees}
              onChange={(e) => {
                setMaxEmployees(e.target.value);
                setPage(1);
              }}
              placeholder="Max"
              aria-label="Maximum employees"
              className="w-24 rounded-md border border-slate-300 px-2.5 py-1 text-xs"
            />
          </div>
          {hasFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="text-xs font-medium text-blue-700 hover:underline"
            >
              Clear filters
            </button>
          )}
        </div>
      </Card>

      {/* Results Table */}
      {accountsQuery.isLoading ? (
        <LoadingState label="Loading accounts…" />
      ) : accountsQuery.isError ? (
        <ErrorBanner
          title="Failed to load accounts"
          message={formatApiError(accountsQuery.error)}
        />
      ) : accountsQuery.data && accountsQuery.data.items.length === 0 ? (
        <EmptyState
          icon={<Building2 className="h-5 w-5" />}
          title={hasFilters ? "No accounts match these filters" : "No target accounts yet"}
          description={
            hasFilters
              ? "Try clearing or broadening your search and filter criteria."
              : "Add an account manually or import a CSV file to populate your target list."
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
                Add First Account
              </button>
            )
          }
        />
      ) : accountsQuery.data ? (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-medium">Company</th>
                  <th className="px-4 py-3 font-medium">Industry</th>
                  <th className="px-4 py-3 font-medium">Employees</th>
                  <th className="px-4 py-3 font-medium">Country</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Signals</th>
                  <th className="px-4 py-3 font-medium">Contacts</th>
                  <th className="px-4 py-3 font-medium">Created</th>
                  <th className="px-4 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {accountsQuery.data.items.map((acc) => (
                  <tr key={acc.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3">
                      <Link
                        to={`/accounts/${acc.id}`}
                        className="font-semibold text-slate-900 hover:text-blue-700 hover:underline"
                      >
                        {acc.company_name}
                      </Link>
                      <p className="text-[11px] text-slate-500">{acc.normalized_domain}</p>
                    </td>
                    <td className="px-4 py-3 text-slate-700">{acc.industry ?? "—"}</td>
                    <td className="px-4 py-3 text-slate-700">
                      {formatNumber(acc.employee_count)}
                    </td>
                    <td className="px-4 py-3 text-slate-700">{acc.country ?? "—"}</td>
                    <td className="px-4 py-3">
                      <AccountStatusBadge status={acc.account_status} />
                    </td>
                    <td className="px-4 py-3 font-medium text-slate-900">
                      {acc.signal_count}
                    </td>
                    <td className="px-4 py-3 text-slate-700">{acc.contact_count}</td>
                    <td className="px-4 py-3 text-slate-500">
                      {formatDateOnly(acc.created_at)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setEditAccount(acc)}
                          className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-slate-700 hover:bg-slate-100"
                          title={`Edit ${acc.company_name}`}
                        >
                          <Pencil className="h-3 w-3" />
                          Edit
                        </button>
                        <Link
                          to={`/accounts/${acc.id}`}
                          className="rounded bg-slate-900 px-2.5 py-1 font-medium text-white hover:bg-slate-800"
                        >
                          Inspect
                        </Link>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={accountsQuery.data.page}
            totalPages={accountsQuery.data.total_pages}
            total={accountsQuery.data.total}
            pageSize={accountsQuery.data.page_size}
            onPageChange={setPage}
          />
        </Card>
      ) : null}

      <AccountFormModal
        open={createOpen || Boolean(editAccount)}
        onClose={() => {
          setCreateOpen(false);
          setEditAccount(null);
        }}
        account={editAccount}
      />

      <AccountImportModal open={importOpen} onClose={() => setImportOpen(false)} />
    </div>
  );
}
