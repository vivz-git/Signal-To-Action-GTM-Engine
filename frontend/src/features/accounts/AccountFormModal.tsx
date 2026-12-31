import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { formatApiError } from "../../api/client";
import { createAccount, updateAccount } from "../../api/endpoints";
import { queryKeys } from "../../api/queryKeys";
import type { AccountOut } from "../../api/types";
import { ErrorBanner } from "../../components/ui/ErrorBanner";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/ToastProvider";

interface AccountFormModalProps {
  open: boolean;
  onClose: () => void;
  account?: AccountOut | null;
}

export function AccountFormModal({ open, onClose, account }: AccountFormModalProps) {
  const isEdit = Boolean(account);
  const queryClient = useQueryClient();
  const { notify } = useToast();

  const [companyName, setCompanyName] = useState("");
  const [domain, setDomain] = useState("");
  const [industry, setIndustry] = useState("");
  const [employeeCount, setEmployeeCount] = useState("");
  const [country, setCountry] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [accountStatus, setAccountStatus] = useState("active");
  const [includeContact, setIncludeContact] = useState(false);
  const [contactName, setContactName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [contactTitle, setContactTitle] = useState("");
  const [contactDepartment, setContactDepartment] = useState("");
  const [contactSeniority, setContactSeniority] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setValidationError(null);
    if (account) {
      setCompanyName(account.company_name);
      setDomain(account.raw_domain);
      setIndustry(account.industry ?? "");
      setEmployeeCount(account.employee_count !== null ? String(account.employee_count) : "");
      setCountry(account.country ?? "");
      setWebsiteUrl(account.website_url ?? "");
      setAccountStatus(account.account_status);
      setIncludeContact(false);
    } else {
      setCompanyName("");
      setDomain("");
      setIndustry("");
      setEmployeeCount("");
      setCountry("");
      setWebsiteUrl("");
      setAccountStatus("active");
      setIncludeContact(false);
      setContactName("");
      setContactEmail("");
      setContactTitle("");
      setContactDepartment("");
      setContactSeniority("");
    }
  }, [open, account]);

  const mutation = useMutation({
    mutationFn: async () => {
      const emp = employeeCount.trim() ? Number(employeeCount.trim()) : null;
      if (account) {
        return updateAccount(account.id, {
          company_name: companyName.trim(),
          industry: industry.trim() || null,
          employee_count: emp,
          country: country.trim() || null,
          website_url: websiteUrl.trim() || null,
          account_status: accountStatus.trim() || "active",
        });
      }
      return createAccount({
        company_name: companyName.trim(),
        domain: domain.trim(),
        industry: industry.trim() || null,
        employee_count: emp,
        country: country.trim() || null,
        website_url: websiteUrl.trim() || null,
        account_status: accountStatus.trim() || "active",
        primary_contact:
          includeContact && contactName.trim()
            ? {
                full_name: contactName.trim(),
                email: contactEmail.trim() || null,
                title: contactTitle.trim() || null,
                department: contactDepartment.trim() || null,
                seniority: contactSeniority.trim() || null,
                is_primary: true,
              }
            : null,
      });
    },
    onSuccess: (saved) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.accounts.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      if (account) {
        void queryClient.invalidateQueries({
          queryKey: queryKeys.accounts.detail(account.id),
        });
      }
      notify({
        type: "success",
        title: isEdit ? "Account updated" : "Account created",
        description: `${saved.company_name} (${saved.normalized_domain})`,
      });
      onClose();
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setValidationError(null);

    if (!companyName.trim()) {
      setValidationError("Company name is required.");
      return;
    }
    if (!isEdit && !domain.trim()) {
      setValidationError("Domain is required.");
      return;
    }
    if (employeeCount.trim()) {
      const parsed = Number(employeeCount.trim());
      if (!Number.isInteger(parsed) || parsed < 1 || parsed > 10_000_000) {
        setValidationError("Employee count must be a whole number between 1 and 10,000,000.");
        return;
      }
    }
    if (websiteUrl.trim()) {
      try {
        const url = new URL(websiteUrl.trim());
        if (url.protocol !== "http:" && url.protocol !== "https:") {
          setValidationError("Website URL must begin with http:// or https://.");
          return;
        }
      } catch {
        setValidationError("Website URL must be a valid URL.");
        return;
      }
    }
    if (!isEdit && includeContact && !contactName.trim()) {
      setValidationError("Contact full name is required when adding a primary contact.");
      return;
    }

    mutation.mutate();
  };

  const errorMessage =
    validationError ?? (mutation.isError ? formatApiError(mutation.error) : null);

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={isEdit ? `Edit ${account?.company_name}` : "Add Target Account"}
      description={
        isEdit
          ? "Update account firmographics or status."
          : "Domain is normalized automatically and deduplicated across the workspace."
      }
      maxWidthClass="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {errorMessage && <ErrorBanner title="Validation or API error" message={errorMessage} />}

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="acc-company-name" className="block text-xs font-medium text-slate-700">
              Company Name *
            </label>
            <input
              id="acc-company-name"
              type="text"
              required
              value={companyName}
              onChange={(e) => setCompanyName(e.target.value)}
              placeholder="Acme Cloud Systems"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="acc-domain" className="block text-xs font-medium text-slate-700">
              Domain {!isEdit && "*"}
            </label>
            <input
              id="acc-domain"
              type="text"
              required={!isEdit}
              disabled={isEdit}
              value={domain}
              onChange={(e) => setDomain(e.target.value)}
              placeholder="acme-cloud.example"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none disabled:bg-slate-100 disabled:text-slate-500"
            />
          </div>

          <div>
            <label htmlFor="acc-industry" className="block text-xs font-medium text-slate-700">
              Industry
            </label>
            <input
              id="acc-industry"
              type="text"
              value={industry}
              onChange={(e) => setIndustry(e.target.value)}
              placeholder="B2B SaaS"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="acc-employees" className="block text-xs font-medium text-slate-700">
              Employee Count
            </label>
            <input
              id="acc-employees"
              type="number"
              min={1}
              max={10000000}
              value={employeeCount}
              onChange={(e) => setEmployeeCount(e.target.value)}
              placeholder="420"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="acc-country" className="block text-xs font-medium text-slate-700">
              Country Code
            </label>
            <input
              id="acc-country"
              type="text"
              value={country}
              onChange={(e) => setCountry(e.target.value)}
              placeholder="US"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="acc-status" className="block text-xs font-medium text-slate-700">
              Account Status
            </label>
            <select
              id="acc-status"
              value={accountStatus}
              onChange={(e) => setAccountStatus(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
            >
              <option value="active">active</option>
              <option value="paused">paused</option>
              <option value="archived">archived</option>
            </select>
          </div>
        </div>

        <div>
          <label htmlFor="acc-website" className="block text-xs font-medium text-slate-700">
            Website URL
          </label>
          <input
            id="acc-website"
            type="url"
            value={websiteUrl}
            onChange={(e) => setWebsiteUrl(e.target.value)}
            placeholder="https://acme-cloud.example"
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
          />
        </div>

        {!isEdit && (
          <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={includeContact}
                onChange={(e) => setIncludeContact(e.target.checked)}
                className="rounded border-slate-300"
              />
              Add primary contact
            </label>
            {includeContact && (
              <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="contact-name" className="block text-xs font-medium text-slate-700">
                    Full Name *
                  </label>
                  <input
                    id="contact-name"
                    type="text"
                    value={contactName}
                    onChange={(e) => setContactName(e.target.value)}
                    placeholder="Jordan Vance"
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label htmlFor="contact-email" className="block text-xs font-medium text-slate-700">
                    Email
                  </label>
                  <input
                    id="contact-email"
                    type="email"
                    value={contactEmail}
                    onChange={(e) => setContactEmail(e.target.value)}
                    placeholder="jordan@acme-cloud.example"
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label htmlFor="contact-title" className="block text-xs font-medium text-slate-700">
                    Title
                  </label>
                  <input
                    id="contact-title"
                    type="text"
                    value={contactTitle}
                    onChange={(e) => setContactTitle(e.target.value)}
                    placeholder="VP of Revenue Operations"
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label htmlFor="contact-dept" className="block text-xs font-medium text-slate-700">
                    Department / Seniority
                  </label>
                  <div className="mt-1 grid grid-cols-2 gap-2">
                    <input
                      id="contact-dept"
                      type="text"
                      value={contactDepartment}
                      onChange={(e) => setContactDepartment(e.target.value)}
                      placeholder="RevOps"
                      aria-label="Department"
                      className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                    />
                    <input
                      type="text"
                      value={contactSeniority}
                      onChange={(e) => setContactSeniority(e.target.value)}
                      placeholder="VP"
                      aria-label="Seniority"
                      className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                    />
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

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
            {mutation.isPending ? "Saving…" : isEdit ? "Save Changes" : "Create Account"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
