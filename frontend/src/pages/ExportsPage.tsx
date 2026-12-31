import { useQuery } from "@tanstack/react-query";
import { Download, FileSpreadsheet } from "lucide-react";
import { useState } from "react";
import { formatApiError } from "../api/client";
import {
  exportAccountsCsv,
  exportResearchReportsCsv,
  exportRoutingActionsCsv,
  exportSignalsCsv,
  fetchAllAccountItems,
} from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import { ACTION_TYPES, SIGNAL_TYPES } from "../api/types";
import { Card, CardHeader } from "../components/ui/Card";
import { PageHeader } from "../components/ui/PageHeader";
import { useToast } from "../components/ui/ToastProvider";
import { formatLabel } from "../utils/format";

export function ExportsPage() {
  const { notify } = useToast();
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);

  const accountsQuery = useQuery({
    queryKey: queryKeys.accounts.options,
    queryFn: fetchAllAccountItems,
  });

  // Accounts filters
  const [accSearch, setAccSearch] = useState("");
  const [accIndustry, setAccIndustry] = useState("");
  const [accCountry, setAccCountry] = useState("");
  const [accStatus, setAccStatus] = useState("");

  // Signals filters
  const [sigAccountId, setSigAccountId] = useState("");
  const [sigType, setSigType] = useState("");
  const [sigMinConf, setSigMinConf] = useState("");
  const [sigSearch, setSigSearch] = useState("");

  // Reports filters
  const [repAccountId, setRepAccountId] = useState("");
  const [repStatus, setRepStatus] = useState<"" | "completed" | "failed">("");
  const [repInsufficient, setRepInsufficient] = useState<"" | "true" | "false">("");
  const [repSearch, setRepSearch] = useState("");

  // Routing Actions filters
  const [actReviewStatus, setActReviewStatus] = useState("");
  const [actPriority, setActPriority] = useState("");
  const [actAccountId, setActAccountId] = useState("");
  const [actType, setActType] = useState("");

  const runDownload = async (key: string, fn: () => Promise<string>) => {
    setDownloadingKey(key);
    try {
      const filename = await fn();
      notify({
        type: "success",
        title: "CSV export downloaded",
        description: `Saved ${filename} (formula-safe UTF-8 CSV).`,
      });
    } catch (err) {
      notify({
        type: "error",
        title: "CSV export failed",
        description: formatApiError(err),
      });
    } finally {
      setDownloadingKey(null);
    }
  };

  const accounts = accountsQuery.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="CSV Exports"
        description="Formula-safe UTF-8 CSV downloads directly from the backend export endpoints with optional filtering."
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* 1. Accounts Export */}
        <Card>
          <CardHeader
            title="Accounts Export"
            description="Includes normalized domain, firmographics, current score, priority tier, and signal/contact counts."
            action={<FileSpreadsheet className="h-4 w-4 text-slate-400" />}
          />
          <div className="space-y-4 p-5 text-xs">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <input
                type="text"
                value={accSearch}
                onChange={(e) => setAccSearch(e.target.value)}
                placeholder="Search company / domain…"
                aria-label="Accounts export search"
                className="rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
              <input
                type="text"
                value={accIndustry}
                onChange={(e) => setAccIndustry(e.target.value)}
                placeholder="Industry filter"
                aria-label="Accounts export industry"
                className="rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
              <input
                type="text"
                value={accCountry}
                onChange={(e) => setAccCountry(e.target.value)}
                placeholder="Country (e.g. US)"
                aria-label="Accounts export country"
                className="rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
              <select
                value={accStatus}
                onChange={(e) => setAccStatus(e.target.value)}
                aria-label="Accounts export status"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All statuses</option>
                <option value="active">active</option>
                <option value="paused">paused</option>
                <option value="archived">archived</option>
              </select>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                disabled={downloadingKey === "accounts"}
                onClick={() =>
                  void runDownload("accounts", () =>
                    exportAccountsCsv({
                      search: accSearch.trim() || undefined,
                      industry: accIndustry.trim() || undefined,
                      country: accCountry.trim() || undefined,
                      account_status: accStatus || undefined,
                    })
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {downloadingKey === "accounts"
                  ? "Downloading…"
                  : "Download accounts-export.csv"}
              </button>
            </div>
          </div>
        </Card>

        {/* 2. Signals Export */}
        <Card>
          <CardHeader
            title="Signals Export"
            description="Includes account identifiers, signal type, confidence, observed date, source URL, and evidence excerpt."
            action={<FileSpreadsheet className="h-4 w-4 text-slate-400" />}
          />
          <div className="space-y-4 p-5 text-xs">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <input
                type="text"
                value={sigSearch}
                onChange={(e) => setSigSearch(e.target.value)}
                placeholder="Search excerpt, URL, company…"
                aria-label="Signals export search"
                className="rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
              <select
                value={sigAccountId}
                onChange={(e) => setSigAccountId(e.target.value)}
                aria-label="Signals export account"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All accounts</option>
                {accounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    {acc.company_name}
                  </option>
                ))}
              </select>
              <select
                value={sigType}
                onChange={(e) => setSigType(e.target.value)}
                aria-label="Signals export type"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All signal types</option>
                {SIGNAL_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {formatLabel(t)}
                  </option>
                ))}
              </select>
              <select
                value={sigMinConf}
                onChange={(e) => setSigMinConf(e.target.value)}
                aria-label="Signals export confidence"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">Any confidence</option>
                <option value="0.5">Confidence ≥ 50%</option>
                <option value="0.7">Confidence ≥ 70%</option>
                <option value="0.85">Confidence ≥ 85%</option>
              </select>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                disabled={downloadingKey === "signals"}
                onClick={() =>
                  void runDownload("signals", () =>
                    exportSignalsCsv({
                      search: sigSearch.trim() || undefined,
                      account_id: sigAccountId || undefined,
                      signal_type: sigType || undefined,
                      min_confidence: sigMinConf ? Number(sigMinConf) : undefined,
                    })
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {downloadingKey === "signals"
                  ? "Downloading…"
                  : "Download signals-export.csv"}
              </button>
            </div>
          </div>
        </Card>

        {/* 3. Research Reports Export */}
        <Card>
          <CardHeader
            title="Research Reports Export"
            description="Includes summaries, ICP relevance, cited signal IDs, evidence gaps, and suggested actions."
            action={<FileSpreadsheet className="h-4 w-4 text-slate-400" />}
          />
          <div className="space-y-4 p-5 text-xs">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <input
                type="text"
                value={repSearch}
                onChange={(e) => setRepSearch(e.target.value)}
                placeholder="Search summary or company…"
                aria-label="Research reports export search"
                className="rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
              <select
                value={repAccountId}
                onChange={(e) => setRepAccountId(e.target.value)}
                aria-label="Research reports export account"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All accounts</option>
                {accounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    {acc.company_name}
                  </option>
                ))}
              </select>
              <select
                value={repStatus}
                onChange={(e) =>
                  setRepStatus(e.target.value as "" | "completed" | "failed")
                }
                aria-label="Research reports export status"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All statuses</option>
                <option value="completed">completed</option>
                <option value="failed">failed</option>
              </select>
              <select
                value={repInsufficient}
                onChange={(e) =>
                  setRepInsufficient(e.target.value as "" | "true" | "false")
                }
                aria-label="Research reports export evidence filter"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All evidence levels</option>
                <option value="false">Sufficient evidence only</option>
                <option value="true">Insufficient evidence only</option>
              </select>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                disabled={downloadingKey === "reports"}
                onClick={() =>
                  void runDownload("reports", () =>
                    exportResearchReportsCsv({
                      search: repSearch.trim() || undefined,
                      account_id: repAccountId || undefined,
                      status: repStatus || undefined,
                      insufficient_evidence:
                        repInsufficient === ""
                          ? undefined
                          : repInsufficient === "true",
                    })
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {downloadingKey === "reports"
                  ? "Downloading…"
                  : "Download research-reports-export.csv"}
              </button>
            </div>
          </div>
        </Card>

        {/* 4. Routing Actions Export */}
        <Card>
          <CardHeader
            title="Routing Actions Export"
            description="Includes review state, deterministic owner/queue, matched rule, safeguard flag, and full explanation."
            action={<FileSpreadsheet className="h-4 w-4 text-slate-400" />}
          />
          <div className="space-y-4 p-5 text-xs">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <select
                value={actReviewStatus}
                onChange={(e) => setActReviewStatus(e.target.value)}
                aria-label="Routing actions export review status"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All review statuses</option>
                <option value="pending_review">pending_review</option>
                <option value="approved">approved</option>
                <option value="dismissed">dismissed</option>
              </select>
              <select
                value={actPriority}
                onChange={(e) => setActPriority(e.target.value)}
                aria-label="Routing actions export priority"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All priorities</option>
                <option value="high">high</option>
                <option value="medium">medium</option>
                <option value="low">low</option>
              </select>
              <select
                value={actAccountId}
                onChange={(e) => setActAccountId(e.target.value)}
                aria-label="Routing actions export account"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All accounts</option>
                {accounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    {acc.company_name}
                  </option>
                ))}
              </select>
              <select
                value={actType}
                onChange={(e) => setActType(e.target.value)}
                aria-label="Routing actions export action type"
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">All action types</option>
                {ACTION_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                disabled={downloadingKey === "actions"}
                onClick={() =>
                  void runDownload("actions", () =>
                    exportRoutingActionsCsv({
                      review_status: actReviewStatus || undefined,
                      priority: actPriority || undefined,
                      account_id: actAccountId || undefined,
                      recommended_action: actType || undefined,
                    })
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {downloadingKey === "actions"
                  ? "Downloading…"
                  : "Download routing-actions-export.csv"}
              </button>
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
}
