"""Pure Python deterministic account scoring engine (v1).

No database queries, network calls, or AI calls are permitted in this module.
Identical inputs and evaluation timestamp always produce identical results.
"""

from __future__ import annotations

import math
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.schemas.settings import ICPProfileConfig, ScoringConfig

_ALNUM_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize a naive or offset-aware datetime to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _round_two_decimals(value: Decimal) -> float:
    """Round a Decimal to 2 decimal places using standard ROUND_HALF_UP, clamped to [0, 100]."""
    rounded = float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return max(0.0, min(100.0, rounded))


def normalize_industry_text(text: str) -> str:
    """Normalize industry text using lowercase alphanumeric tokens and single spaces."""
    return " ".join(_ALNUM_TOKEN_RE.findall(text.lower()))


def tokenize_industry(text: str) -> set[str]:
    """Return lowercase alphanumeric token set for overlap coefficient matching."""
    return set(_ALNUM_TOKEN_RE.findall(text.lower()))


@dataclass(frozen=True)
class AccountScoringInput:
    """Pure input attributes for account ICP scoring."""

    account_id: uuid.UUID
    company_name: str
    industry: str | None
    employee_count: int | None
    country: str | None


@dataclass(frozen=True)
class SignalScoringInput:
    """Pure input attributes for a single observed signal."""

    signal_id: uuid.UUID
    signal_type: str
    confidence: float
    observed_at: datetime


@dataclass(frozen=True)
class ScoredSignalContribution:
    """Explainable input and contribution breakdown for one snapshot signal."""

    signal_id: uuid.UUID
    signal_type: str
    confidence: float
    observed_at: datetime
    age_days: float
    included_in_signal_strength: bool
    freshness_multiplier: float | None
    uncapped_contribution: float
    contribution_to_signal_strength: float


@dataclass(frozen=True)
class ScoringResult:
    """Complete deterministic scoring output and snapshots."""

    total_score: float
    icp_fit_score: float
    signal_strength_score: float
    recency_score: float
    priority_tier: str
    formula_version: str
    weights_used: dict[str, float]
    reasons: list[str]
    config_snapshot: dict[str, Any]
    input_snapshot: dict[str, Any]
    evaluated_at: datetime


def _score_icp_fit(
    account: AccountScoringInput,
    icp: ICPProfileConfig,
) -> tuple[float, list[str]]:
    """Compute deterministic ICP fit score (0..100) and factor explanations."""
    reasons: list[str] = []

    # 1. Industry (0..40)
    industry_pts = 0.0
    if account.industry and account.industry.strip():
        norm_acc_ind = normalize_industry_text(account.industry)
        acc_tokens = tokenize_industry(account.industry)
        best_overlap = 0.0
        exact_match = False

        for target in icp.target_industries:
            norm_tgt = normalize_industry_text(target)
            if norm_acc_ind and norm_acc_ind == norm_tgt:
                exact_match = True
                break
            tgt_tokens = tokenize_industry(target)
            if acc_tokens and tgt_tokens:
                overlap = len(acc_tokens & tgt_tokens) / min(len(acc_tokens), len(tgt_tokens))
                best_overlap = max(best_overlap, overlap)

        if exact_match:
            industry_pts = 40.0
            reasons.append(f"Industry '{account.industry}' exactly matches target ICP (+40/40).")
        elif best_overlap >= 0.5:
            industry_pts = 20.0
            reasons.append(
                f"Industry '{account.industry}' partially matches target ICP "
                f"(token overlap {best_overlap:.2f} >= 0.50, +20/40)."
            )
        else:
            reasons.append(
                f"Industry '{account.industry}' does not match target ICP (+0/40)."
            )
    else:
        reasons.append("Industry is missing (+0/40).")

    # 2. Employee count (0..35)
    employee_pts = 0.0
    if account.employee_count is None:
        reasons.append("Employee count is missing (+0/35).")
    elif icp.min_employees <= account.employee_count <= icp.max_employees:
        employee_pts = 35.0
        reasons.append(
            f"Employee count {account.employee_count} is within target band "
            f"[{icp.min_employees}, {icp.max_employees}] (+35/35)."
        )
    else:
        near_min = math.floor(0.5 * icp.min_employees)
        near_max = 2 * icp.max_employees
        if near_min <= account.employee_count <= near_max:
            employee_pts = 18.0
            reasons.append(
                f"Employee count {account.employee_count} is within near-band "
                f"[{near_min}, {near_max}] (+18/35)."
            )
        elif account.employee_count > 0:
            employee_pts = 5.0
            reasons.append(
                f"Employee count {account.employee_count} is outside target and near bands (+5/35)."
            )
        else:
            reasons.append(f"Employee count {account.employee_count} is non-positive (+0/35).")

    # 3. Country (0..25)
    country_pts = 0.0
    target_countries = {c.strip().upper() for c in icp.target_countries}
    if account.country and account.country.strip().upper() in target_countries:
        country_pts = 25.0
        reasons.append(
            f"Country '{account.country.strip().upper()}' matches target countries (+25/25)."
        )
    elif account.country and account.country.strip():
        reasons.append(
            f"Country '{account.country.strip().upper()}' is outside target countries (+0/25)."
        )
    else:
        reasons.append("Country is missing (+0/25).")

    total_icp = min(100.0, industry_pts + employee_pts + country_pts)
    return total_icp, reasons


def _score_signals(
    signals: list[SignalScoringInput],
    scoring: ScoringConfig,
    evaluated_at_utc: datetime,
) -> tuple[
    float,
    float,
    list[ScoredSignalContribution],
    dict[str, Any] | None,
    list[str],
    list[str],
    list[str],
]:
    """Compute signal_strength_score, recency_score, signal contributions, and explanations."""
    reasons: list[str] = []
    excluded_future_ids: list[str] = []
    excluded_outside_lookback_ids: list[str] = []

    valid_non_future: list[tuple[SignalScoringInput, datetime, float]] = []
    in_lookback: list[tuple[SignalScoringInput, datetime, float, float]] = []

    fd = scoring.freshness_dampening
    for sig in signals:
        if not (0.0 <= sig.confidence <= 1.0):
            raise ValueError(f"Signal {sig.signal_id} confidence {sig.confidence} must be in [0, 1]")
        if sig.signal_type not in scoring.signal_type_weights:
            raise ValueError(f"Unsupported signal type {sig.signal_type!r} for scoring")

        obs_utc = _ensure_utc(sig.observed_at)
        age_days = (evaluated_at_utc - obs_utc).total_seconds() / 86400.0
        if age_days < 0.0:
            excluded_future_ids.append(str(sig.signal_id))
            continue

        valid_non_future.append((sig, obs_utc, age_days))
        if age_days > scoring.lookback_days:
            excluded_outside_lookback_ids.append(str(sig.signal_id))
            continue

        if age_days <= fd.fresh_days:
            mult = fd.fresh_multiplier
        elif age_days <= fd.aging_days:
            mult = fd.aging_multiplier
        else:
            mult = fd.older_in_window_multiplier

        in_lookback.append((sig, obs_utc, age_days, mult))

    # Group in-window signals by type and compute per-type capped contributions
    grouped: dict[str, list[tuple[SignalScoringInput, datetime, float, float]]] = defaultdict(list)
    for item in in_lookback:
        grouped[item[0].signal_type].append(item)

    contributions: list[ScoredSignalContribution] = []
    total_strength_dec = Decimal(0)

    for signal_type in sorted(grouped.keys()):
        items = grouped[signal_type]
        type_budget = Decimal(str(scoring.signal_type_weights[signal_type]))
        raw_factor_sum = sum(
            Decimal(str(sig.confidence)) * Decimal(str(mult)) for sig, _, _, mult in items
        )
        capped_factor = min(Decimal(1), raw_factor_sum)
        type_contribution = type_budget * capped_factor
        total_strength_dec += type_contribution

        for sig, obs_utc, age_days, mult in items:
            sig_factor = Decimal(str(sig.confidence)) * Decimal(str(mult))
            uncapped_contrib = type_budget * sig_factor
            if raw_factor_sum > Decimal(0):
                effective_contrib = type_contribution * (sig_factor / raw_factor_sum)
            else:
                effective_contrib = Decimal(0)

            contributions.append(
                ScoredSignalContribution(
                    signal_id=sig.signal_id,
                    signal_type=signal_type,
                    confidence=sig.confidence,
                    observed_at=obs_utc,
                    age_days=age_days,
                    included_in_signal_strength=True,
                    freshness_multiplier=mult,
                    uncapped_contribution=_round_two_decimals(uncapped_contrib),
                    contribution_to_signal_strength=_round_two_decimals(effective_contrib),
                )
            )

    signal_strength_score = _round_two_decimals(total_strength_dec)

    if not in_lookback:
        reasons.append(
            f"No valid signals within the {scoring.lookback_days}-day lookback window "
            "(Signal Strength: 0.00/100)."
        )
    else:
        type_summary = ", ".join(
            f"{stype} ({len(items)})" for stype, items in sorted(grouped.items())
        )
        reasons.append(
            f"{len(in_lookback)} signal(s) in {scoring.lookback_days}-day window "
            f"[{type_summary}] produced Signal Strength {signal_strength_score:.2f}/100."
        )

    if excluded_outside_lookback_ids:
        reasons.append(
            f"Excluded {len(excluded_outside_lookback_ids)} signal(s) older than "
            f"{scoring.lookback_days} days from Signal Strength."
        )
    if excluded_future_ids:
        reasons.append(
            f"Excluded {len(excluded_future_ids)} future-dated signal(s) observed after evaluation timestamp."
        )

    # Recency uses newest valid observed signal at or before evaluation timestamp
    recency_signal_meta: dict[str, Any] | None = None
    if not valid_non_future:
        recency_score = 0.0
        reasons.append("No valid observed signals at or before evaluation time (Recency: 0.00/100).")
    else:
        recency_sig, recency_obs_utc, recency_age = min(
            valid_non_future, key=lambda item: (item[2], str(item[0].signal_id))
        )
        recency_signal_meta = {
            "signal_id": str(recency_sig.signal_id),
            "observed_at": recency_obs_utc.isoformat(),
            "age_days": round(recency_age, 4),
        }
        if recency_sig.signal_id not in {c.signal_id for c in contributions}:
            contributions.append(
                ScoredSignalContribution(
                    signal_id=recency_sig.signal_id,
                    signal_type=recency_sig.signal_type,
                    confidence=recency_sig.confidence,
                    observed_at=recency_obs_utc,
                    age_days=recency_age,
                    included_in_signal_strength=False,
                    freshness_multiplier=None,
                    uncapped_contribution=0.0,
                    contribution_to_signal_strength=0.0,
                )
            )

        if recency_age <= 7.0:
            recency_score = 100.0
        elif recency_age <= 14.0:
            recency_score = 85.0
        elif recency_age <= 30.0:
            recency_score = 70.0
        elif recency_age <= 60.0:
            recency_score = 50.0
        elif recency_age <= 90.0:
            recency_score = 30.0
        else:
            recency_score = 10.0

        stale_label = " (stale)" if recency_age > scoring.stale_after_days else ""
        reasons.append(
            f"Newest valid signal observed {recency_age:.1f} day(s) ago{stale_label} "
            f"-> Recency {recency_score:.2f}/100."
        )

    # Sort snapshot entries and excluded ID lists deterministically.
    contributions.sort(key=lambda c: (-c.observed_at.timestamp(), str(c.signal_id)))
    excluded_future_ids.sort()
    excluded_outside_lookback_ids.sort()

    return (
        signal_strength_score,
        recency_score,
        contributions,
        recency_signal_meta,
        excluded_future_ids,
        excluded_outside_lookback_ids,
        reasons,
    )


def score_account(
    *,
    account: AccountScoringInput,
    signals: list[SignalScoringInput],
    icp_config: ICPProfileConfig,
    scoring_config: ScoringConfig,
    evaluated_at: datetime,
) -> ScoringResult:
    """Pure deterministic account scoring calculation (formula v1)."""
    evaluated_at_utc = _ensure_utc(evaluated_at)

    icp_fit_raw, icp_reasons = _score_icp_fit(account, icp_config)
    icp_fit_score = _round_two_decimals(Decimal(str(icp_fit_raw)))

    (
        signal_strength_score,
        recency_score,
        contributions,
        recency_signal_meta,
        excluded_future_ids,
        excluded_outside_lookback_ids,
        signal_reasons,
    ) = _score_signals(signals, scoring_config, evaluated_at_utc)

    w = scoring_config.weights
    total_dec = (
        Decimal(str(w.icp_fit)) * Decimal(str(icp_fit_score))
        + Decimal(str(w.signal_strength)) * Decimal(str(signal_strength_score))
        + Decimal(str(w.recency)) * Decimal(str(recency_score))
    )
    total_score = _round_two_decimals(total_dec)

    if total_score >= scoring_config.tier_thresholds.high:
        priority_tier = "High"
    elif total_score >= scoring_config.tier_thresholds.medium:
        priority_tier = "Medium"
    else:
        priority_tier = "Low"

    reasons = [
        *icp_reasons,
        *signal_reasons,
        (
            f"Weighted total {total_score:.2f}/100 "
            f"(ICP {icp_fit_score:.2f}*{w.icp_fit:.2f} + "
            f"Signal {signal_strength_score:.2f}*{w.signal_strength:.2f} + "
            f"Recency {recency_score:.2f}*{w.recency:.2f}) -> Tier: {priority_tier}."
        ),
        "Scores reflect deterministic ICP and signal alignment for prioritization, not proof of purchase intent.",
    ]

    weights_used = {
        "icp_fit": w.icp_fit,
        "signal_strength": w.signal_strength,
        "recency": w.recency,
    }
    config_snapshot = {
        "icp_profile": icp_config.model_dump(mode="json"),
        "scoring_config": scoring_config.model_dump(mode="json"),
    }
    input_snapshot = {
        "evaluated_at": evaluated_at_utc.isoformat(),
        "account": {
            "industry": account.industry,
            "employee_count": account.employee_count,
            "country": account.country,
        },
        "relevant_signal_ids": [str(c.signal_id) for c in contributions],
        "recency_signal": recency_signal_meta,
        "signals": [
            {
                "signal_id": str(c.signal_id),
                "signal_type": c.signal_type,
                "confidence": c.confidence,
                "observed_at": c.observed_at.isoformat(),
                "age_days": round(c.age_days, 4),
                "included_in_signal_strength": c.included_in_signal_strength,
                "applied_freshness_multiplier": c.freshness_multiplier,
                "uncapped_contribution": c.uncapped_contribution,
                "contribution_to_signal_strength": c.contribution_to_signal_strength,
            }
            for c in contributions
        ],
        "excluded_future_signal_ids": excluded_future_ids,
        "excluded_outside_lookback_signal_ids": excluded_outside_lookback_ids,
    }

    return ScoringResult(
        total_score=total_score,
        icp_fit_score=icp_fit_score,
        signal_strength_score=signal_strength_score,
        recency_score=recency_score,
        priority_tier=priority_tier,
        formula_version=scoring_config.formula_version,
        weights_used=weights_used,
        reasons=reasons,
        config_snapshot=config_snapshot,
        input_snapshot=input_snapshot,
        evaluated_at=evaluated_at_utc,
    )
