import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  GitBranch,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../../api/client";
import {
  approveRoutingAction,
  dismissRoutingAction,
  routeRoutingAction,
} from "../../api/endpoints";
import { queryKeys } from "../../api/queryKeys";
import type { RoutingActionOut } from "../../api/types";
import { formatDateTime } from "../../utils/format";
import { ActionStateBadge, PriorityBadge } from "../../components/ui/Badge";
import { ErrorBanner } from "../../components/ui/ErrorBanner";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/ToastProvider";

export function ActionDetailDrawer({
  action,
  companyName,
  onClose,
  onUpdated,
}: {
  action: RoutingActionOut | null;
  companyName?: string;
  onClose: () => void;
  onUpdated?: (updated: RoutingActionOut) => void;
}) {
  const queryClient = useQueryClient();
  const { notify } = useToast();

  const [reviewedBy, setReviewedBy] = useState("operator");
  const [reviewNotes, setReviewNotes] = useState("");
  const [routedBy, setRoutedBy] = useState("operator");
  const [useOverride, setUseOverride] = useState(false);
  const [overrideOwner, setOverrideOwner] = useState("");
  const [overrideReason, setOverrideReason] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    setValidationError(null);
    setActionError(null);
    setReviewNotes("");
    setUseOverride(false);
    setOverrideOwner("");
    setOverrideReason("");
  }, [action?.id]);

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.routingActions.all });
    void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
    void queryClient.invalidateQueries({ queryKey: queryKeys.webhookEvents.all });
    void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
  };

  const approveMutation = useMutation({
    mutationFn: () => {
      if (!action) throw new Error("No action selected");
      return approveRoutingAction(action.id, {
        reviewed_by: reviewedBy.trim(),
        review_notes: reviewNotes.trim() || null,
      });
    },
    onSuccess: (updated) => {
      invalidateAll();
      onUpdated?.(updated);
      notify({
        type: "success",
        title: "Action approved",
        description: `${updated.recommended_action} is now ready for deterministic routing.`,
      });
    },
    onError: (err) => setActionError(formatApiError(err)),
  });

  const dismissMutation = useMutation({
    mutationFn: () => {
      if (!action) throw new Error("No action selected");
      return dismissRoutingAction(action.id, {
        reviewed_by: reviewedBy.trim(),
        review_notes: reviewNotes.trim() || null,
      });
    },
    onSuccess: (updated) => {
      invalidateAll();
      onUpdated?.(updated);
      notify({
        type: "info",
        title: "Action dismissed",
        description: `${updated.recommended_action} has been dismissed.`,
      });
    },
    onError: (err) => setActionError(formatApiError(err)),
  });

  const routeMutation = useMutation({
    mutationFn: () => {
      if (!action) throw new Error("No action selected");
      return routeRoutingAction(action.id, {
        routed_by: routedBy.trim() || "operator",
        override_owner: useOverride ? overrideOwner.trim() : null,
        override_reason: useOverride ? overrideReason.trim() : null,
      });
    },
    onSuccess: (updated) => {
      invalidateAll();
      onUpdated?.(updated);
      notify({
        type: "success",
        title: "Action deterministically routed",
        description: `Owner: ${updated.recommended_owner} · Queue: ${updated.routing_queue ?? "—"}`,
      });
    },
    onError: (err) => setActionError(formatApiError(err)),
  });

  if (!action) return null;

  const isPendingReview = action.review_status === "pending_review";
  const isApproved = action.review_status === "approved";
  const isDismissed = action.review_status === "dismissed";
  const exp = action.routing_explanation ?? {};
  const safeguardTriggered = Boolean(exp.safeguard?.triggered);

  const handleReviewSubmit = (decision: "approve" | "dismiss") => {
    setValidationError(null);
    setActionError(null);
    if (!reviewedBy.trim()) {
      setValidationError("Reviewer label (reviewed_by) is required.");
      return;
    }
    if (decision === "approve") {
      approveMutation.mutate();
    } else {
      dismissMutation.mutate();
    }
  };

  const handleRouteSubmit = (e: FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setActionError(null);
    if (!routedBy.trim()) {
      setValidationError("Operator label (routed_by) is required.");
      return;
    }
    if (useOverride) {
      if (!overrideOwner.trim()) {
        setValidationError("Override owner is required when manual override is enabled.");
        return;
      }
      if (!overrideReason.trim()) {
        setValidationError("Override reason is required when manual override is enabled.");
        return;
      }
    }
    routeMutation.mutate();
  };

  const isBusy =
    approveMutation.isPending || dismissMutation.isPending || routeMutation.isPending;

  return (
    <Modal
      open={Boolean(action)}
      onClose={onClose}
      title={`GTM Action · ${action.recommended_action}`}
      description={
        companyName
          ? `Account: ${companyName} (${action.account_id})`
          : `Account ID: ${action.account_id}`
      }
      maxWidthClass="max-w-2xl"
    >
      <div className="space-y-5 text-xs">
        {(validationError || actionError) && (
          <ErrorBanner
            title="Action operation blocked"
            message={validationError ?? actionError ?? ""}
          />
        )}

        {/* Top status strip */}
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3.5">
          <div className="flex flex-wrap items-center gap-2">
            <ActionStateBadge
              reviewStatus={action.review_status}
              routingQueue={action.routing_queue}
            />
            <PriorityBadge priority={action.priority} />
            <span className="text-slate-500">
              Created {formatDateTime(action.created_at)}
            </span>
          </div>
          <Link
            to={`/accounts/${action.account_id}`}
            onClick={onClose}
            className="font-medium text-blue-700 hover:underline"
          >
            View Account →
          </Link>
        </div>

        {/* Core Metadata */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="rounded-md border border-slate-200 p-3">
            <p className="text-slate-500">Assigned Owner</p>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-900">
              {action.recommended_owner}
            </p>
          </div>
          <div className="rounded-md border border-slate-200 p-3">
            <p className="text-slate-500">Routing Queue</p>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-900">
              {action.routing_queue ?? "Not routed yet"}
            </p>
          </div>
        </div>

        <div className="rounded-md border border-slate-200 p-3.5">
          <p className="font-semibold text-slate-700">AI Rationale</p>
          <p className="mt-1 text-sm leading-relaxed text-slate-800">{action.rationale}</p>
        </div>

        {/* Human Review Audit Details */}
        {!isPendingReview && (
          <div className="rounded-md border border-slate-200 bg-slate-50 p-3.5">
            <p className="font-semibold text-slate-700">Human Review Record</p>
            <div className="mt-1.5 grid grid-cols-1 gap-1 text-slate-600 sm:grid-cols-2">
              <p>
                <span className="font-medium text-slate-700">Reviewed by:</span>{" "}
                {action.reviewed_by ?? "—"}
              </p>
              <p>
                <span className="font-medium text-slate-700">Reviewed at:</span>{" "}
                {formatDateTime(action.reviewed_at)}
              </p>
            </div>
            {action.review_notes && (
              <p className="mt-2 rounded border border-slate-200 bg-white p-2 text-slate-700">
                {action.review_notes}
              </p>
            )}
          </div>
        )}

        {/* Routing Explanation & Safeguard Inspection */}
        {action.routing_queue && (
          <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                {safeguardTriggered ? (
                  <ShieldAlert className="h-4 w-4 text-amber-600" />
                ) : (
                  <ShieldCheck className="h-4 w-4 text-emerald-600" />
                )}
                Deterministic Routing Explanation
              </div>
              <span className="font-mono text-[11px] text-slate-500">
                Rule: {exp.matched_rule ?? "—"} ({exp.rule_version ?? "v1"})
              </span>
            </div>

            {exp.explanation && (
              <p className="leading-relaxed text-slate-800">{exp.explanation}</p>
            )}

            {safeguardTriggered && (
              <div className="rounded border border-amber-200 bg-amber-50 p-2.5 text-amber-900">
                <p className="font-semibold">Safeguard Triggered</p>
                <p className="mt-0.5">{exp.safeguard?.reason}</p>
              </div>
            )}

            {exp.override?.applied && (
              <div className="rounded border border-blue-200 bg-blue-50 p-2.5 text-blue-900">
                <p className="font-semibold">Manual Override Applied</p>
                <p className="mt-0.5">
                  Owner: <span className="font-mono">{exp.override.owner}</span> · Reason:{" "}
                  {exp.override.reason}
                </p>
              </div>
            )}

            {exp.inputs && (
              <div className="grid grid-cols-2 gap-2 rounded border border-slate-200 bg-white p-2.5 sm:grid-cols-4">
                <div>
                  <span className="text-slate-400">Employees</span>
                  <p className="font-medium text-slate-800">
                    {exp.inputs.employee_count ?? "Unknown"}
                  </p>
                </div>
                <div>
                  <span className="text-slate-400">Threshold</span>
                  <p className="font-medium text-slate-800">
                    {exp.inputs.enterprise_employee_threshold ?? "—"}
                  </p>
                </div>
                <div>
                  <span className="text-slate-400">Score Tier</span>
                  <p className="font-medium text-slate-800">
                    {exp.inputs.score_priority_tier ?? "Unavailable"}
                  </p>
                </div>
                <div>
                  <span className="text-slate-400">Insufficient Evidence</span>
                  <p className="font-medium text-slate-800">
                    {exp.inputs.insufficient_evidence === null ||
                    exp.inputs.insufficient_evidence === undefined
                      ? "N/A"
                      : String(exp.inputs.insufficient_evidence)}
                  </p>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Human Review Form (Pending only) */}
        {isPendingReview && (
          <div className="space-y-3 rounded-lg border border-amber-200 bg-amber-50/40 p-4">
            <div>
              <p className="font-semibold text-slate-900">
                Human Review Required Before Routing
              </p>
              <p className="mt-0.5 text-slate-600">
                Approve or dismiss this recommendation. Pending actions cannot be routed until
                approved.
              </p>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="review-actor" className="block font-medium text-slate-700">
                  Reviewer Label *
                </label>
                <input
                  id="review-actor"
                  type="text"
                  value={reviewedBy}
                  onChange={(e) => setReviewedBy(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="review-notes" className="block font-medium text-slate-700">
                  Review Notes
                </label>
                <input
                  id="review-notes"
                  type="text"
                  value={reviewNotes}
                  onChange={(e) => setReviewNotes(e.target.value)}
                  placeholder="Optional rationale for audit log"
                  className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                />
              </div>
            </div>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={isBusy}
                onClick={() => handleReviewSubmit("dismiss")}
                className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3.5 py-2 font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
              >
                <XCircle className="h-3.5 w-3.5 text-slate-500" />
                {dismissMutation.isPending ? "Dismissing…" : "Dismiss Action"}
              </button>
              <button
                type="button"
                disabled={isBusy}
                onClick={() => handleReviewSubmit("approve")}
                className="inline-flex items-center gap-1.5 rounded-md bg-emerald-700 px-3.5 py-2 font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                {approveMutation.isPending ? "Approving…" : "Approve Action"}
              </button>
            </div>
          </div>
        )}

        {/* Deterministic Routing Form (Approved only) */}
        {isApproved && (
          <form
            onSubmit={handleRouteSubmit}
            className="space-y-3 rounded-lg border border-blue-200 bg-blue-50/40 p-4"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="font-semibold text-slate-900">
                  {action.routing_queue
                    ? "Reroute Approved Action"
                    : "Deterministic Routing Execution"}
                </p>
                <p className="mt-0.5 text-slate-600">
                  Evaluates deterministic routing rules and enforces insufficient-evidence
                  safeguards server-side.
                </p>
              </div>
            </div>

            {action.recommended_action === "human_evidence_review" && (
              <div className="rounded border border-amber-200 bg-amber-50 p-2.5 text-amber-900">
                This action is flagged for human evidence review. Backend safeguards enforce
                routing to the configured evidence-review queue and reject sales owner overrides.
              </div>
            )}

            <div>
              <label htmlFor="route-actor" className="block font-medium text-slate-700">
                Routed By *
              </label>
              <input
                id="route-actor"
                type="text"
                value={routedBy}
                onChange={(e) => setRoutedBy(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm sm:w-64"
              />
            </div>

            <div className="rounded-md border border-slate-200 bg-white p-3">
              <label className="flex items-center gap-2 font-medium text-slate-700">
                <input
                  type="checkbox"
                  checked={useOverride}
                  onChange={(e) => setUseOverride(e.target.checked)}
                  className="rounded border-slate-300"
                />
                Apply manual owner override (requires reason; blocked on safeguarded actions)
              </label>
              {useOverride && (
                <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor="override-owner"
                      className="block font-medium text-slate-700"
                    >
                      Override Owner *
                    </label>
                    <input
                      id="override-owner"
                      type="text"
                      value={overrideOwner}
                      onChange={(e) => setOverrideOwner(e.target.value)}
                      placeholder="ae-strategic"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="override-reason"
                      className="block font-medium text-slate-700"
                    >
                      Override Reason *
                    </label>
                    <input
                      id="override-reason"
                      type="text"
                      value={overrideReason}
                      onChange={(e) => setOverrideReason(e.target.value)}
                      placeholder="Named strategic account coverage"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </div>
                </div>
              )}
            </div>

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={isBusy}
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <GitBranch className="h-3.5 w-3.5" />
                {routeMutation.isPending
                  ? "Routing…"
                  : action.routing_queue
                    ? "Re-run Deterministic Routing"
                    : "Run Deterministic Routing"}
              </button>
            </div>
          </form>
        )}

        {isDismissed && (
          <div className="rounded-md border border-slate-200 bg-slate-100 p-3 text-slate-600">
            This action was dismissed and cannot be routed.
          </div>
        )}
      </div>
    </Modal>
  );
}
