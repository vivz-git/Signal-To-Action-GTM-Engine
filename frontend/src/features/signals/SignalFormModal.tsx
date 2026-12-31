import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { formatApiError } from "../../api/client";
import { createSignal, fetchAllAccountItems } from "../../api/endpoints";
import { queryKeys } from "../../api/queryKeys";
import { SIGNAL_TYPES, type SignalType } from "../../api/types";
import {
  formatLabel,
  toDatetimeLocalValue,
  toUtcIsoFromDatetimeLocal,
} from "../../utils/format";
import { ErrorBanner } from "../../components/ui/ErrorBanner";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/ToastProvider";

export function SignalFormModal({
  open,
  onClose,
  presetAccountId,
}: {
  open: boolean;
  onClose: () => void;
  presetAccountId?: string;
}) {
  const queryClient = useQueryClient();
  const { notify } = useToast();

  const accountsQuery = useQuery({
    queryKey: queryKeys.accounts.options,
    queryFn: fetchAllAccountItems,
    enabled: open && !presetAccountId,
  });

  const [accountId, setAccountId] = useState(presetAccountId ?? "");
  const [signalType, setSignalType] = useState<SignalType>("job_posting");
  const [observedAt, setObservedAt] = useState(() => toDatetimeLocalValue());
  const [sourceUrl, setSourceUrl] = useState("");
  const [evidenceExcerpt, setEvidenceExcerpt] = useState("");
  const [confidence, setConfidence] = useState("0.85");
  const [ingestionSource, setIngestionSource] = useState("manual");
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setAccountId(presetAccountId ?? "");
    setSignalType("job_posting");
    setObservedAt(toDatetimeLocalValue());
    setSourceUrl("");
    setEvidenceExcerpt("");
    setConfidence("0.85");
    setIngestionSource("manual");
    setValidationError(null);
  }, [open, presetAccountId]);

  const mutation = useMutation({
    mutationFn: () => {
      const confVal = Number(confidence);
      return createSignal({
        account_id: accountId,
        signal_type: signalType,
        observed_at: toUtcIsoFromDatetimeLocal(observedAt),
        source_url: sourceUrl.trim(),
        evidence_excerpt: evidenceExcerpt.trim(),
        confidence: confVal,
        ingestion_source: ingestionSource.trim() || "manual",
      });
    },
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.signals.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.accounts.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.accounts.detail(created.account_id),
      });
      notify({
        type: "success",
        title: "Buying signal recorded",
        description: `${formatLabel(created.signal_type)} for ${created.company_name ?? created.account_id}`,
      });
      onClose();
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setValidationError(null);

    if (!accountId) {
      setValidationError("Select a target account.");
      return;
    }
    try {
      const url = new URL(sourceUrl.trim());
      if (url.protocol !== "http:" && url.protocol !== "https:") {
        setValidationError("Source URL must begin with http:// or https://.");
        return;
      }
    } catch {
      setValidationError("Source URL must be a valid http:// or https:// URL.");
      return;
    }
    if (evidenceExcerpt.trim().length < 5) {
      setValidationError("Evidence excerpt must contain at least 5 characters.");
      return;
    }
    const confNum = Number(confidence);
    if (!Number.isFinite(confNum) || confNum < 0 || confNum > 1) {
      setValidationError("Confidence must be between 0.0 and 1.0.");
      return;
    }

    mutation.mutate();
  };

  const errMsg = validationError ?? (mutation.isError ? formatApiError(mutation.error) : null);

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Record Buying Signal"
      description="Ingest a validated buying signal associated with an existing account."
      maxWidthClass="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {errMsg && <ErrorBanner title="Validation or API error" message={errMsg} />}

        {!presetAccountId && (
          <div>
            <label htmlFor="sig-account" className="block text-xs font-medium text-slate-700">
              Account *
            </label>
            <select
              id="sig-account"
              required
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">Select an account…</option>
              {(accountsQuery.data ?? []).map((acc) => (
                <option key={acc.id} value={acc.id}>
                  {acc.company_name} ({acc.normalized_domain})
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="sig-type" className="block text-xs font-medium text-slate-700">
              Signal Type *
            </label>
            <select
              id="sig-type"
              value={signalType}
              onChange={(e) => setSignalType(e.target.value as SignalType)}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              {SIGNAL_TYPES.map((type) => (
                <option key={type} value={type}>
                  {formatLabel(type)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="sig-observed" className="block text-xs font-medium text-slate-700">
              Observed Date &amp; Time *
            </label>
            <input
              id="sig-observed"
              type="datetime-local"
              required
              value={observedAt}
              onChange={(e) => setObservedAt(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="sig-confidence" className="block text-xs font-medium text-slate-700">
              Confidence (0.0 – 1.0) *
            </label>
            <input
              id="sig-confidence"
              type="number"
              step="0.01"
              min="0"
              max="1"
              required
              value={confidence}
              onChange={(e) => setConfidence(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="sig-source" className="block text-xs font-medium text-slate-700">
              Ingestion Source
            </label>
            <input
              id="sig-source"
              type="text"
              value={ingestionSource}
              onChange={(e) => setIngestionSource(e.target.value)}
              placeholder="manual"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
        </div>

        <div>
          <label htmlFor="sig-url" className="block text-xs font-medium text-slate-700">
            Source URL *
          </label>
          <input
            id="sig-url"
            type="url"
            required
            value={sourceUrl}
            onChange={(e) => setSourceUrl(e.target.value)}
            placeholder="https://acme-cloud.example/careers/revops-lead"
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label htmlFor="sig-excerpt" className="block text-xs font-medium text-slate-700">
            Evidence Excerpt *
          </label>
          <textarea
            id="sig-excerpt"
            rows={3}
            required
            value={evidenceExcerpt}
            onChange={(e) => setEvidenceExcerpt(e.target.value)}
            placeholder="Hiring RevOps Systems Lead to unify outbound signal routing..."
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
        </div>

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={mutation.isPending}
            className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {mutation.isPending ? "Recording…" : "Record Signal"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
