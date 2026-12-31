import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileSpreadsheet, Upload } from "lucide-react";
import { useState, type FormEvent } from "react";
import { formatApiError } from "../../api/client";
import { importAccountsCsv } from "../../api/endpoints";
import { queryKeys } from "../../api/queryKeys";
import type { AccountImportResult } from "../../api/types";
import { ErrorBanner } from "../../components/ui/ErrorBanner";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/ToastProvider";

export function AccountImportModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const { notify } = useToast();

  const [file, setFile] = useState<File | null>(null);
  const [duplicateStrategy, setDuplicateStrategy] = useState<"skip" | "update">("skip");
  const [result, setResult] = useState<AccountImportResult | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  const handleClose = () => {
    setFile(null);
    setResult(null);
    setValidationError(null);
    onClose();
  };

  const mutation = useMutation({
    mutationFn: () => {
      if (!file) throw new Error("Please select a CSV file.");
      return importAccountsCsv(file, duplicateStrategy);
    },
    onSuccess: (res) => {
      setResult(res);
      void queryClient.invalidateQueries({ queryKey: queryKeys.accounts.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({
        type: res.error_count > 0 ? "info" : "success",
        title: "Accounts CSV processed",
        description: `Created ${res.created_count}, updated ${res.updated_count}, skipped ${res.skipped_duplicate_count}, errors ${res.error_count}.`,
      });
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    if (!file) {
      setValidationError("Select a .csv file to upload.");
      return;
    }
    mutation.mutate();
  };

  const errMsg = validationError ?? (mutation.isError ? formatApiError(mutation.error) : null);

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Import Accounts CSV"
      description="Required columns: company_name, domain. Optional: industry, employee_count, country, website_url, contact_*."
      maxWidthClass="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {errMsg && <ErrorBanner title="CSV import failed" message={errMsg} />}

        <div>
          <label htmlFor="accounts-csv-file" className="block text-xs font-medium text-slate-700">
            CSV File
          </label>
          <div className="mt-1 flex items-center gap-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-4">
            <FileSpreadsheet className="h-5 w-5 shrink-0 text-slate-400" />
            <input
              id="accounts-csv-file"
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setResult(null);
                setValidationError(null);
              }}
              className="block w-full text-xs text-slate-600 file:mr-3 file:rounded-md file:border file:border-slate-200 file:bg-white file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-slate-700 hover:file:bg-slate-100"
            />
          </div>
        </div>

        <div>
          <label htmlFor="duplicate-strategy" className="block text-xs font-medium text-slate-700">
            Duplicate Domain Handling
          </label>
          <select
            id="duplicate-strategy"
            value={duplicateStrategy}
            onChange={(e) => setDuplicateStrategy(e.target.value as "skip" | "update")}
            className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <option value="skip">Skip existing accounts (default)</option>
            <option value="update">Update matching existing accounts</option>
          </select>
        </div>

        {result && (
          <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
            <div className="flex items-center gap-2 font-semibold text-slate-900">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              Import Summary ({result.total_rows} rows)
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div className="rounded border border-slate-200 bg-white p-2">
                <p className="text-slate-500">Created</p>
                <p className="text-base font-semibold text-emerald-700">{result.created_count}</p>
              </div>
              <div className="rounded border border-slate-200 bg-white p-2">
                <p className="text-slate-500">Updated</p>
                <p className="text-base font-semibold text-blue-700">{result.updated_count}</p>
              </div>
              <div className="rounded border border-slate-200 bg-white p-2">
                <p className="text-slate-500">Duplicates</p>
                <p className="text-base font-semibold text-amber-700">
                  {result.skipped_duplicate_count}
                </p>
              </div>
              <div className="rounded border border-slate-200 bg-white p-2">
                <p className="text-slate-500">Errors</p>
                <p className="text-base font-semibold text-rose-700">{result.error_count}</p>
              </div>
            </div>

            {result.errors.length > 0 && (
              <div>
                <p className="mb-1 font-medium text-rose-800">Row Errors</p>
                <ul className="max-h-32 space-y-1 overflow-y-auto rounded border border-rose-200 bg-white p-2 text-rose-700">
                  {result.errors.map((rowErr, idx) => (
                    <li key={`${rowErr.row_number}-${idx}`}>
                      Row {rowErr.row_number}
                      {rowErr.identifier ? ` (${rowErr.identifier})` : ""}: {rowErr.error}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {result.duplicates.length > 0 && (
              <div>
                <p className="mb-1 font-medium text-amber-800">Skipped Duplicates</p>
                <ul className="max-h-28 space-y-1 overflow-y-auto rounded border border-amber-200 bg-white p-2 text-amber-800">
                  {result.duplicates.map((dup, idx) => (
                    <li key={`${dup.row_number}-${idx}`}>
                      Row {dup.row_number}
                      {dup.identifier ? ` (${dup.identifier})` : ""}: {dup.error}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
          <button
            type="button"
            onClick={handleClose}
            className="rounded-md border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Close
          </button>
          <button
            type="submit"
            disabled={mutation.isPending || !file}
            className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Upload className="h-3.5 w-3.5" />
            {mutation.isPending ? "Importing…" : "Upload & Import"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
