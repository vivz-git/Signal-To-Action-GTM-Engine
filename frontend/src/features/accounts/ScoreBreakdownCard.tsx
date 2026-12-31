import { Gauge, History } from "lucide-react";
import { useState } from "react";
import type { AccountScoreOut } from "../../api/types";
import { formatDateTime, formatScore } from "../../utils/format";
import { PriorityBadge } from "../../components/ui/Badge";
import { Card, CardHeader } from "../../components/ui/Card";

export function ScoreBreakdownCard({
  currentScore,
  scoreHistory,
  onRecalculate,
  isRecalculating,
}: {
  currentScore: AccountScoreOut | null;
  scoreHistory: AccountScoreOut[];
  onRecalculate: () => void;
  isRecalculating: boolean;
}) {
  const [showHistory, setShowHistory] = useState(false);

  return (
    <Card>
      <CardHeader
        title="Deterministic Account Score"
        description="Explainable rule-based scoring from ICP fit, signal strength, and recency."
        action={
          <div className="flex items-center gap-2">
            {scoreHistory.length > 1 && (
              <button
                type="button"
                onClick={() => setShowHistory((v) => !v)}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <History className="h-3.5 w-3.5" />
                {showHistory ? "Hide History" : `History (${scoreHistory.length})`}
              </button>
            )}
            <button
              type="button"
              onClick={onRecalculate}
              disabled={isRecalculating}
              className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Gauge className="h-3.5 w-3.5" />
              {isRecalculating
                ? "Scoring…"
                : currentScore
                  ? "Recalculate Score"
                  : "Calculate Score"}
            </button>
          </div>
        }
      />

      <div className="p-5">
        {!currentScore ? (
          <div className="rounded-md border border-dashed border-slate-300 bg-slate-50 p-4 text-xs text-slate-600">
            This account has not been scored yet. Run deterministic scoring to compute its ICP
            fit, signal strength, recency score, and priority tier.
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-slate-200 bg-slate-50 p-4">
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Total Score
                </p>
                <div className="mt-1 flex items-baseline gap-2.5">
                  <span className="text-3xl font-semibold text-slate-900">
                    {formatScore(currentScore.total_score)}
                  </span>
                  <span className="text-xs text-slate-500">/ 100</span>
                  <PriorityBadge priority={currentScore.priority_tier} />
                </div>
              </div>
              <div className="text-right text-xs text-slate-500">
                <p>Formula {currentScore.formula_version}</p>
                <p className="mt-0.5">Scored {formatDateTime(currentScore.scored_at)}</p>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-md border border-slate-200 p-3">
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>ICP Fit</span>
                  <span>
                    w={((currentScore.weights_used.icp_fit ?? 0) * 100).toFixed(0)}%
                  </span>
                </div>
                <p className="mt-1 text-lg font-semibold text-slate-900">
                  {formatScore(currentScore.icp_fit_score)}
                </p>
              </div>
              <div className="rounded-md border border-slate-200 p-3">
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>Signal Strength</span>
                  <span>
                    w={((currentScore.weights_used.signal_strength ?? 0) * 100).toFixed(0)}%
                  </span>
                </div>
                <p className="mt-1 text-lg font-semibold text-slate-900">
                  {formatScore(currentScore.signal_strength_score)}
                </p>
              </div>
              <div className="rounded-md border border-slate-200 p-3">
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>Recency</span>
                  <span>
                    w={((currentScore.weights_used.recency ?? 0) * 100).toFixed(0)}%
                  </span>
                </div>
                <p className="mt-1 text-lg font-semibold text-slate-900">
                  {formatScore(currentScore.recency_score)}
                </p>
              </div>
            </div>

            {currentScore.reasons.length > 0 && (
              <div>
                <p className="mb-1.5 text-xs font-semibold text-slate-700">
                  Score Reasons
                </p>
                <ul className="space-y-1 text-xs text-slate-600">
                  {currentScore.reasons.map((reason, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-slate-400" />
                      <span>{reason}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {showHistory && scoreHistory.length > 0 && (
              <div className="border-t border-slate-200 pt-4">
                <p className="mb-2 text-xs font-semibold text-slate-700">Score Snapshots</p>
                <div className="overflow-x-auto rounded border border-slate-200">
                  <table className="min-w-full divide-y divide-slate-200 text-xs">
                    <thead className="bg-slate-50 text-left text-slate-500">
                      <tr>
                        <th className="px-3 py-2 font-medium">Scored At</th>
                        <th className="px-3 py-2 font-medium">Total</th>
                        <th className="px-3 py-2 font-medium">Tier</th>
                        <th className="px-3 py-2 font-medium">ICP / Signal / Recency</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {scoreHistory.map((snap) => (
                        <tr key={snap.id}>
                          <td className="px-3 py-2 text-slate-700">
                            {formatDateTime(snap.scored_at)}
                            {snap.is_current && (
                              <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                                current
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 font-semibold text-slate-900">
                            {formatScore(snap.total_score)}
                          </td>
                          <td className="px-3 py-2">
                            <PriorityBadge priority={snap.priority_tier} />
                          </td>
                          <td className="px-3 py-2 text-slate-600">
                            {formatScore(snap.icp_fit_score)} /{" "}
                            {formatScore(snap.signal_strength_score)} /{" "}
                            {formatScore(snap.recency_score)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
