import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Save } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { formatApiError } from "../api/client";
import {
  getIcpSettings,
  getRoutingSettings,
  getScoringSettings,
  updateIcpSettings,
  updateRoutingSettings,
  updateScoringSettings,
} from "../api/endpoints";
import { queryKeys } from "../api/queryKeys";
import {
  SIGNAL_TYPES,
  type ICPProfileConfig,
  type RoutingRulesConfig,
  type ScoringConfig,
} from "../api/types";
import { Card, CardHeader } from "../components/ui/Card";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { useToast } from "../components/ui/ToastProvider";
import { formatDateTime, formatLabel } from "../utils/format";

export function SettingsPage() {
  const queryClient = useQueryClient();
  const { notify } = useToast();

  const icpQuery = useQuery({
    queryKey: queryKeys.settings.icp,
    queryFn: getIcpSettings,
  });
  const scoringQuery = useQuery({
    queryKey: queryKeys.settings.scoring,
    queryFn: getScoringSettings,
  });
  const routingQuery = useQuery({
    queryKey: queryKeys.settings.routing,
    queryFn: getRoutingSettings,
  });

  // ICP form state
  const [industriesText, setIndustriesText] = useState("");
  const [countriesText, setCountriesText] = useState("");
  const [minEmployees, setMinEmployees] = useState("100");
  const [maxEmployees, setMaxEmployees] = useState("2000");
  const [icpError, setIcpError] = useState<string | null>(null);

  // Scoring form state
  const [scoringDraft, setScoringDraft] = useState<ScoringConfig | null>(null);
  const [scoringError, setScoringError] = useState<string | null>(null);

  // Routing form state
  const [routingDraft, setRoutingDraft] = useState<RoutingRulesConfig | null>(null);
  const [routingError, setRoutingError] = useState<string | null>(null);

  useEffect(() => {
    if (icpQuery.data) {
      setIndustriesText(icpQuery.data.config.target_industries.join(", "));
      setCountriesText(icpQuery.data.config.target_countries.join(", "));
      setMinEmployees(String(icpQuery.data.config.min_employees));
      setMaxEmployees(String(icpQuery.data.config.max_employees));
    }
  }, [icpQuery.data]);

  useEffect(() => {
    if (scoringQuery.data) {
      setScoringDraft(structuredClone(scoringQuery.data.config));
    }
  }, [scoringQuery.data]);

  useEffect(() => {
    if (routingQuery.data) {
      setRoutingDraft({ ...routingQuery.data.config });
    }
  }, [routingQuery.data]);

  const icpMutation = useMutation({
    mutationFn: (payload: ICPProfileConfig) => updateIcpSettings(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings.icp });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({ type: "success", title: "ICP configuration updated" });
    },
    onError: (err) => setIcpError(formatApiError(err)),
  });

  const scoringMutation = useMutation({
    mutationFn: (payload: ScoringConfig) => updateScoringSettings(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings.scoring });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({ type: "success", title: "Scoring configuration updated" });
    },
    onError: (err) => setScoringError(formatApiError(err)),
  });

  const routingMutation = useMutation({
    mutationFn: (payload: RoutingRulesConfig) => updateRoutingSettings(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings.routing });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({ type: "success", title: "Routing rules updated" });
    },
    onError: (err) => setRoutingError(formatApiError(err)),
  });

  const handleSaveIcp = (e: FormEvent) => {
    e.preventDefault();
    setIcpError(null);
    const industries = industriesText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const countries = countriesText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const min = Number(minEmployees);
    const max = Number(maxEmployees);

    if (industries.length === 0) {
      setIcpError("Provide at least one target industry.");
      return;
    }
    if (countries.length === 0) {
      setIcpError("Provide at least one target country code.");
      return;
    }
    if (!Number.isInteger(min) || min < 1 || !Number.isInteger(max) || max < min) {
      setIcpError("max_employees must be an integer >= min_employees (>= 1).");
      return;
    }

    icpMutation.mutate({
      target_industries: industries,
      min_employees: min,
      max_employees: max,
      target_countries: countries,
    });
  };

  const handleSaveScoring = (e: FormEvent) => {
    e.preventDefault();
    if (!scoringDraft) return;
    setScoringError(null);

    const wSum =
      scoringDraft.weights.icp_fit +
      scoringDraft.weights.signal_strength +
      scoringDraft.weights.recency;
    if (Math.abs(wSum - 1.0) > 1e-4) {
      setScoringError(
        `Top-level scoring weights must sum to 1.00 (currently ${wSum.toFixed(3)}).`
      );
      return;
    }

    const sigSum = Object.values(scoringDraft.signal_type_weights).reduce(
      (acc, v) => acc + v,
      0
    );
    if (Math.abs(sigSum - 100.0) > 1e-3) {
      setScoringError(
        `Signal type weights must sum to 100.0 (currently ${sigSum.toFixed(2)}).`
      );
      return;
    }

    if (scoringDraft.tier_thresholds.high <= scoringDraft.tier_thresholds.medium) {
      setScoringError("High tier threshold must be strictly greater than medium.");
      return;
    }
    if (scoringDraft.freshness_dampening.aging_days <= scoringDraft.freshness_dampening.fresh_days) {
      setScoringError("Aging days must be strictly greater than fresh days.");
      return;
    }
    if (scoringDraft.freshness_dampening.aging_days >= scoringDraft.lookback_days) {
      setScoringError("Aging days must be strictly less than lookback days.");
      return;
    }
    if (scoringDraft.stale_after_days > scoringDraft.lookback_days) {
      setScoringError("Stale after days cannot exceed lookback days.");
      return;
    }

    scoringMutation.mutate(scoringDraft);
  };

  const handleSaveRouting = (e: FormEvent) => {
    e.preventDefault();
    if (!routingDraft) return;
    setRoutingError(null);

    const salesOwners = new Set([
      routingDraft.enterprise_ae_owner.trim().toLowerCase(),
      routingDraft.midmarket_ae_owner.trim().toLowerCase(),
      routingDraft.sdr_owner.trim().toLowerCase(),
      routingDraft.nurture_owner.trim().toLowerCase(),
    ]);
    if (salesOwners.has(routingDraft.evidence_review_owner.trim().toLowerCase())) {
      setRoutingError(
        "Evidence review owner must remain distinct from sales owners (safeguard isolation)."
      );
      return;
    }

    const salesQueues = new Set([
      routingDraft.enterprise_ae_queue.trim().toLowerCase(),
      routingDraft.midmarket_ae_queue.trim().toLowerCase(),
      routingDraft.sdr_queue.trim().toLowerCase(),
      routingDraft.nurture_queue.trim().toLowerCase(),
    ]);
    if (salesQueues.has(routingDraft.evidence_review_queue.trim().toLowerCase())) {
      setRoutingError(
        "Evidence review queue must remain distinct from sales queues (safeguard isolation)."
      );
      return;
    }

    routingMutation.mutate(routingDraft);
  };

  if (icpQuery.isLoading || scoringQuery.isLoading || routingQuery.isLoading) {
    return <LoadingState label="Loading platform settings…" />;
  }

  const loadError = icpQuery.error || scoringQuery.error || routingQuery.error;
  if (loadError) {
    return (
      <ErrorBanner
        title="Failed to load settings"
        message={formatApiError(loadError)}
      />
    );
  }

  const weightSum = scoringDraft
    ? scoringDraft.weights.icp_fit +
      scoringDraft.weights.signal_strength +
      scoringDraft.weights.recency
    : 1;
  const signalWeightSum = scoringDraft
    ? Object.values(scoringDraft.signal_type_weights).reduce((a, b) => a + b, 0)
    : 100;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Platform Settings"
        description="Configure Ideal Customer Profile criteria, deterministic scoring weights, and deterministic routing rules."
      />

      {/* 1. ICP Configuration */}
      <Card>
        <CardHeader
          title="Ideal Customer Profile (ICP)"
          description={`Controls deterministic ICP fit scoring (0–100). Last updated: ${formatDateTime(icpQuery.data?.updated_at)}`}
        />
        <form onSubmit={handleSaveIcp} className="space-y-4 p-5 text-xs">
          {icpError && <ErrorBanner title="ICP validation error" message={icpError} />}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label htmlFor="icp-industries" className="block font-medium text-slate-700">
                Target Industries (comma-separated)
              </label>
              <input
                id="icp-industries"
                type="text"
                value={industriesText}
                onChange={(e) => setIndustriesText(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label htmlFor="icp-min-emp" className="block font-medium text-slate-700">
                Minimum Employees
              </label>
              <input
                id="icp-min-emp"
                type="number"
                min={1}
                value={minEmployees}
                onChange={(e) => setMinEmployees(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label htmlFor="icp-max-emp" className="block font-medium text-slate-700">
                Maximum Employees
              </label>
              <input
                id="icp-max-emp"
                type="number"
                min={1}
                value={maxEmployees}
                onChange={(e) => setMaxEmployees(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div className="sm:col-span-2">
              <label htmlFor="icp-countries" className="block font-medium text-slate-700">
                Target Countries (comma-separated ISO codes)
              </label>
              <input
                id="icp-countries"
                type="text"
                value={countriesText}
                onChange={(e) => setCountriesText(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>
          <div className="flex justify-end border-t border-slate-100 pt-3">
            <button
              type="submit"
              disabled={icpMutation.isPending}
              className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {icpMutation.isPending ? "Saving…" : "Save ICP Profile"}
            </button>
          </div>
        </form>
      </Card>

      {/* 2. Deterministic Scoring Configuration */}
      {scoringDraft && (
        <Card>
          <CardHeader
            title="Deterministic Scoring Configuration (v1)"
            description={`Last updated: ${formatDateTime(scoringQuery.data?.updated_at)}`}
          />
          <form onSubmit={handleSaveScoring} className="space-y-5 p-5 text-xs">
            {scoringError && (
              <ErrorBanner title="Scoring validation error" message={scoringError} />
            )}

            <div>
              <div className="mb-2 flex items-center justify-between">
                <p className="font-semibold text-slate-800">
                  Component Weights (must sum to 1.00)
                </p>
                <span
                  className={`font-mono font-medium ${
                    Math.abs(weightSum - 1.0) <= 1e-4
                      ? "text-emerald-700"
                      : "text-rose-700"
                  }`}
                >
                  Sum: {weightSum.toFixed(2)}
                </span>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                {(["icp_fit", "signal_strength", "recency"] as const).map((key) => (
                  <div key={key}>
                    <label
                      htmlFor={`weight-${key}`}
                      className="block font-medium text-slate-700"
                    >
                      {formatLabel(key)}
                    </label>
                    <input
                      id={`weight-${key}`}
                      type="number"
                      step="0.05"
                      min="0"
                      max="1"
                      value={scoringDraft.weights[key]}
                      onChange={(e) =>
                        setScoringDraft({
                          ...scoringDraft,
                          weights: {
                            ...scoringDraft.weights,
                            [key]: Number(e.target.value),
                          },
                        })
                      }
                      className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                    />
                  </div>
                ))}
              </div>
            </div>

            <div>
              <div className="mb-2 flex items-center justify-between">
                <p className="font-semibold text-slate-800">
                  Signal Type Weights (must sum to 100.0)
                </p>
                <span
                  className={`font-mono font-medium ${
                    Math.abs(signalWeightSum - 100.0) <= 1e-3
                      ? "text-emerald-700"
                      : "text-rose-700"
                  }`}
                >
                  Sum: {signalWeightSum.toFixed(1)}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {SIGNAL_TYPES.map((type) => (
                  <div key={type}>
                    <label
                      htmlFor={`sig-w-${type}`}
                      className="block font-medium text-slate-700"
                    >
                      {formatLabel(type)}
                    </label>
                    <input
                      id={`sig-w-${type}`}
                      type="number"
                      step="1"
                      min="0"
                      max="100"
                      value={scoringDraft.signal_type_weights[type] ?? 0}
                      onChange={(e) =>
                        setScoringDraft({
                          ...scoringDraft,
                          signal_type_weights: {
                            ...scoringDraft.signal_type_weights,
                            [type]: Number(e.target.value),
                          },
                        })
                      }
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </div>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div>
                <label htmlFor="sc-lookback" className="block font-medium text-slate-700">
                  Lookback Days
                </label>
                <input
                  id="sc-lookback"
                  type="number"
                  min={7}
                  max={730}
                  value={scoringDraft.lookback_days}
                  onChange={(e) =>
                    setScoringDraft({
                      ...scoringDraft,
                      lookback_days: Number(e.target.value),
                    })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="sc-stale" className="block font-medium text-slate-700">
                  Stale After Days
                </label>
                <input
                  id="sc-stale"
                  type="number"
                  min={1}
                  max={730}
                  value={scoringDraft.stale_after_days}
                  onChange={(e) =>
                    setScoringDraft({
                      ...scoringDraft,
                      stale_after_days: Number(e.target.value),
                    })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="sc-tier-high" className="block font-medium text-slate-700">
                  High Tier Cutoff
                </label>
                <input
                  id="sc-tier-high"
                  type="number"
                  step="1"
                  min={1}
                  max={100}
                  value={scoringDraft.tier_thresholds.high}
                  onChange={(e) =>
                    setScoringDraft({
                      ...scoringDraft,
                      tier_thresholds: {
                        ...scoringDraft.tier_thresholds,
                        high: Number(e.target.value),
                      },
                    })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="sc-tier-med" className="block font-medium text-slate-700">
                  Medium Tier Cutoff
                </label>
                <input
                  id="sc-tier-med"
                  type="number"
                  step="1"
                  min={0}
                  max={99}
                  value={scoringDraft.tier_thresholds.medium}
                  onChange={(e) =>
                    setScoringDraft({
                      ...scoringDraft,
                      tier_thresholds: {
                        ...scoringDraft.tier_thresholds,
                        medium: Number(e.target.value),
                      },
                    })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                />
              </div>
            </div>

            <div className="flex justify-end border-t border-slate-100 pt-3">
              <button
                type="submit"
                disabled={scoringMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {scoringMutation.isPending ? "Saving…" : "Save Scoring Config"}
              </button>
            </div>
          </form>
        </Card>
      )}

      {/* 3. Deterministic Routing Configuration */}
      {routingDraft && (
        <Card>
          <CardHeader
            title="Deterministic GTM Routing Rules (v1)"
            description={`Last updated: ${formatDateTime(routingQuery.data?.updated_at)}`}
          />
          <form onSubmit={handleSaveRouting} className="space-y-4 p-5 text-xs">
            {routingError && (
              <ErrorBanner title="Routing rules validation error" message={routingError} />
            )}

            <div className="sm:w-64">
              <label htmlFor="rt-threshold" className="block font-medium text-slate-700">
                Enterprise Employee Threshold
              </label>
              <input
                id="rt-threshold"
                type="number"
                min={1}
                value={routingDraft.enterprise_employee_threshold}
                onChange={(e) =>
                  setRoutingDraft({
                    ...routingDraft,
                    enterprise_employee_threshold: Number(e.target.value),
                  })
                }
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="rt-ent-owner" className="block font-medium text-slate-700">
                  Enterprise AE Owner
                </label>
                <input
                  id="rt-ent-owner"
                  type="text"
                  value={routingDraft.enterprise_ae_owner}
                  onChange={(e) =>
                    setRoutingDraft({ ...routingDraft, enterprise_ae_owner: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="rt-ent-queue" className="block font-medium text-slate-700">
                  Enterprise AE Queue
                </label>
                <input
                  id="rt-ent-queue"
                  type="text"
                  value={routingDraft.enterprise_ae_queue}
                  onChange={(e) =>
                    setRoutingDraft({ ...routingDraft, enterprise_ae_queue: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>

              <div>
                <label htmlFor="rt-mm-owner" className="block font-medium text-slate-700">
                  Mid-Market AE Owner
                </label>
                <input
                  id="rt-mm-owner"
                  type="text"
                  value={routingDraft.midmarket_ae_owner}
                  onChange={(e) =>
                    setRoutingDraft({ ...routingDraft, midmarket_ae_owner: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="rt-mm-queue" className="block font-medium text-slate-700">
                  Mid-Market AE Queue
                </label>
                <input
                  id="rt-mm-queue"
                  type="text"
                  value={routingDraft.midmarket_ae_queue}
                  onChange={(e) =>
                    setRoutingDraft({ ...routingDraft, midmarket_ae_queue: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>

              <div>
                <label htmlFor="rt-sdr-owner" className="block font-medium text-slate-700">
                  SDR Owner
                </label>
                <input
                  id="rt-sdr-owner"
                  type="text"
                  value={routingDraft.sdr_owner}
                  onChange={(e) =>
                    setRoutingDraft({ ...routingDraft, sdr_owner: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="rt-sdr-queue" className="block font-medium text-slate-700">
                  SDR Queue
                </label>
                <input
                  id="rt-sdr-queue"
                  type="text"
                  value={routingDraft.sdr_queue}
                  onChange={(e) =>
                    setRoutingDraft({ ...routingDraft, sdr_queue: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>

              <div>
                <label htmlFor="rt-nur-owner" className="block font-medium text-slate-700">
                  Nurture Owner
                </label>
                <input
                  id="rt-nur-owner"
                  type="text"
                  value={routingDraft.nurture_owner}
                  onChange={(e) =>
                    setRoutingDraft({ ...routingDraft, nurture_owner: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="rt-nur-queue" className="block font-medium text-slate-700">
                  Nurture Queue
                </label>
                <input
                  id="rt-nur-queue"
                  type="text"
                  value={routingDraft.nurture_queue}
                  onChange={(e) =>
                    setRoutingDraft({ ...routingDraft, nurture_queue: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>

              <div>
                <label htmlFor="rt-ev-owner" className="block font-medium text-slate-700">
                  Evidence Review Safeguard Owner
                </label>
                <input
                  id="rt-ev-owner"
                  type="text"
                  value={routingDraft.evidence_review_owner}
                  onChange={(e) =>
                    setRoutingDraft({
                      ...routingDraft,
                      evidence_review_owner: e.target.value,
                    })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="rt-ev-queue" className="block font-medium text-slate-700">
                  Evidence Review Safeguard Queue
                </label>
                <input
                  id="rt-ev-queue"
                  type="text"
                  value={routingDraft.evidence_review_queue}
                  onChange={(e) =>
                    setRoutingDraft({
                      ...routingDraft,
                      evidence_review_queue: e.target.value,
                    })
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                />
              </div>
            </div>

            <div className="flex justify-end border-t border-slate-100 pt-3">
              <button
                type="submit"
                disabled={routingMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {routingMutation.isPending ? "Saving…" : "Save Routing Rules"}
              </button>
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}
