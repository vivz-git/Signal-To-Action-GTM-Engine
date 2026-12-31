import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ExternalLink,
  FileWarning,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { Link } from "react-router-dom";
import { formatApiError } from "../../api/client";
import { materializeActionsFromReport } from "../../api/endpoints";
import { queryKeys } from "../../api/queryKeys";
import type {
  ResearchReportOut,
  ResearchStructuredOutput,
} from "../../api/types";
import {
  formatConfidence,
  formatDateTime,
  formatLabel,
  isSafeHttpUrl,
} from "../../utils/format";
import { Badge, PriorityBadge } from "../../components/ui/Badge";
import { Card, CardHeader } from "../../components/ui/Card";
import { useToast } from "../../components/ui/ToastProvider";

function parseStructuredOutput(
  report: ResearchReportOut
): ResearchStructuredOutput | null {
  const raw = report.structured_output;
  if (!raw || typeof raw !== "object") return null;
  return {
    summary: typeof raw.summary === "string" ? raw.summary : report.summary,
    icp_relevance:
      typeof raw.icp_relevance === "string" ? raw.icp_relevance : report.icp_relevance,
    cited_signal_ids: Array.isArray(raw.cited_signal_ids)
      ? (raw.cited_signal_ids as string[])
      : report.cited_signal_ids,
    key_evidence: Array.isArray(raw.key_evidence)
      ? (raw.key_evidence as ResearchStructuredOutput["key_evidence"])
      : [],
    suggested_next_actions: Array.isArray(raw.suggested_next_actions)
      ? (raw.suggested_next_actions as ResearchStructuredOutput["suggested_next_actions"])
      : [],
    insufficient_evidence:
      typeof raw.insufficient_evidence === "boolean"
        ? raw.insufficient_evidence
        : report.insufficient_evidence,
    evidence_gaps: Array.isArray(raw.evidence_gaps)
      ? (raw.evidence_gaps as string[])
      : [],
  };
}

export function ResearchReportCard({
  report,
  companyName,
  showMaterializeButton = true,
}: {
  report: ResearchReportOut;
  companyName?: string;
  showMaterializeButton?: boolean;
}) {
  const queryClient = useQueryClient();
  const { notify } = useToast();
  const structured = parseStructuredOutput(report);
  const isFailed = report.status === "failed";

  const materializeMutation = useMutation({
    mutationFn: () => materializeActionsFromReport(report.account_id, report.id),
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.routingActions.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.webhookEvents.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({
        type: "success",
        title:
          res.created_count > 0
            ? "GTM actions queued for human review"
            : "GTM actions already materialized",
        description: `Created: ${res.created_count}, existing: ${res.existing_count}.`,
      });
    },
    onError: (err) => {
      notify({
        type: "error",
        title: "Failed to materialize actions",
        description: formatApiError(err),
      });
    },
  });

  return (
    <Card>
      <CardHeader
        title={
          companyName
            ? `Research Report · ${companyName}`
            : "AI Research Report"
        }
        description={`Generated ${formatDateTime(report.created_at)} · Provider: ${report.provider_name} (${report.model_name})`}
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={isFailed ? "danger" : "success"}>
              {isFailed ? "Failed" : "Completed"}
            </Badge>
            {report.insufficient_evidence && (
              <Badge variant="warning">
                <ShieldAlert className="h-3 w-3" />
                Human Review Required
              </Badge>
            )}
            {showMaterializeButton && !isFailed && (
              <button
                type="button"
                onClick={() => materializeMutation.mutate()}
                disabled={materializeMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {materializeMutation.isPending
                  ? "Queueing…"
                  : "Queue Suggested Actions"}
              </button>
            )}
          </div>
        }
      />

      <div className="space-y-5 p-5 text-sm">
        {isFailed && (
          <div className="flex items-start gap-2.5 rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
            <FileWarning className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            <div>
              <p className="font-semibold">Research generation failed</p>
              <p className="mt-0.5">{report.error_message ?? report.summary}</p>
            </div>
          </div>
        )}

        {report.insufficient_evidence && (
          <div className="flex items-start gap-2.5 rounded-md border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <div>
              <p className="font-semibold">
                Insufficient Evidence — Safeguard Active
              </p>
              <p className="mt-0.5 text-amber-800">
                Available buying signals did not meet freshness/confidence thresholds. Any
                materialized actions are restricted to{" "}
                <span className="font-mono font-medium">human_evidence_review</span> and
                cannot be routed to active sales outreach queues.
              </p>
            </div>
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Executive Summary
            </p>
            <p className="mt-1.5 text-sm leading-relaxed text-slate-800">
              {structured?.summary ?? report.summary}
            </p>
          </div>

          <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              ICP Relevance
            </p>
            <p className="mt-1.5 text-sm leading-relaxed text-slate-800">
              {structured?.icp_relevance ?? report.icp_relevance}
            </p>
          </div>
        </div>

        {/* Grounded Cited Evidence */}
        <div>
          <div className="mb-2 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-600">
              Cited Grounded Evidence ({structured?.key_evidence.length ?? 0})
            </h3>
            <span className="text-[11px] text-slate-500">
              Server-verified against stored signals
            </span>
          </div>
          {!structured || structured.key_evidence.length === 0 ? (
            <p className="rounded-md border border-dashed border-slate-200 px-4 py-3 text-xs text-slate-500">
              No grounded signal citations were attached to this report.
            </p>
          ) : (
            <div className="space-y-2.5">
              {structured.key_evidence.map((ev) => (
                <div
                  key={ev.signal_id}
                  className="rounded-md border border-slate-200 bg-white p-3.5 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Badge variant="navy">{formatLabel(ev.signal_type)}</Badge>
                      <span className="font-medium text-slate-700">
                        Confidence: {formatConfidence(ev.confidence)}
                      </span>
                      <span className="text-slate-400">·</span>
                      <span className="text-slate-500">
                        Observed {formatDateTime(ev.observed_at)}
                      </span>
                    </div>
                    {isSafeHttpUrl(ev.source_url) && (
                      <a
                        href={ev.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 font-medium text-blue-700 hover:underline"
                      >
                        Source <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                  <p className="mt-2 text-slate-800">{ev.evidence_excerpt}</p>
                  <p className="mt-1.5 rounded bg-slate-50 px-2.5 py-1.5 text-slate-600">
                    <strong className="font-medium text-slate-700">Relevance:</strong>{" "}
                    {ev.relevance_note}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Evidence Gaps */}
        {structured && structured.evidence_gaps.length > 0 && (
          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-600">
              Evidence Gaps ({structured.evidence_gaps.length})
            </h3>
            <ul className="space-y-1.5 rounded-md border border-amber-200 bg-amber-50/50 p-3 text-xs text-amber-950">
              {structured.evidence_gaps.map((gap, idx) => (
                <li key={idx} className="flex items-start gap-2">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-600" />
                  <span>{gap}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Suggested Next Actions */}
        {structured && structured.suggested_next_actions.length > 0 && (
          <div>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-600">
                Suggested Next Actions ({structured.suggested_next_actions.length})
              </h3>
              <Link
                to={`/actions?account_id=${report.account_id}`}
                className="inline-flex items-center gap-1 text-xs font-medium text-blue-700 hover:underline"
              >
                Open GTM Actions Queue <ArrowRight className="h-3 w-3" />
              </Link>
            </div>
            <div className="space-y-2">
              {structured.suggested_next_actions.map((action, idx) => (
                <div
                  key={`${action.action_type}-${idx}`}
                  className="flex flex-wrap items-start justify-between gap-3 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs"
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-semibold text-slate-900">
                        {action.action_type}
                      </span>
                      <PriorityBadge priority={action.priority} />
                    </div>
                    <p className="text-slate-700">{action.rationale}</p>
                  </div>
                  <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                    <CheckCircle2 className="h-3.5 w-3.5 text-slate-400" />
                    Advisory until human review
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}
