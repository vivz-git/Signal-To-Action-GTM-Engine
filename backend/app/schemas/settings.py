"""Validated configuration schemas for ICP matching and deterministic scoring."""

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.signals import ALLOWED_SIGNAL_TYPES

DEFAULT_TARGET_INDUSTRIES: list[str] = [
    "b2b saas",
    "fintech",
    "cybersecurity",
    "data infrastructure",
    "devtools",
    "healthcare saas",
]
DEFAULT_TARGET_COUNTRIES: list[str] = ["US", "CA", "UK", "DE"]

DEFAULT_SIGNAL_TYPE_WEIGHTS: dict[str, float] = {
    "funding_event": 20.0,
    "leadership_change": 16.0,
    "expansion": 15.0,
    "job_posting": 14.0,
    "tech_stack_change": 13.0,
    "compliance_initiative": 10.0,
    "product_launch": 7.0,
    "partnership": 5.0,
}


class ICPProfileConfig(BaseModel):
    """Configurable Ideal Customer Profile criteria and documented deterministic rules.

    Deterministic matching rules (used by v1 scoring):
    - Industry (0..40 pts): case-insensitive exact match against ``target_industries``
      scores 40; deterministic partial token/substring match against ``target_industries``
      scores 20; missing or unmatched industry scores 0.
    - Employee count (0..35 pts): inside ``[min_employees, max_employees]`` scores 35;
      within near-band ``[floor(0.5 * min_employees), 2 * max_employees]`` scores 18;
      other positive counts score 5; missing (None) scores 0.
    - Country (0..25 pts): case-insensitive exact match against ``target_countries``
      scores 25; missing or outside scores 0.
    """

    target_industries: list[str] = Field(
        default_factory=lambda: list(DEFAULT_TARGET_INDUSTRIES),
        min_length=1,
    )
    min_employees: int = Field(default=100, ge=1, le=10_000_000)
    max_employees: int = Field(default=2000, ge=1, le=10_000_000)
    target_countries: list[str] = Field(
        default_factory=lambda: list(DEFAULT_TARGET_COUNTRIES),
        min_length=1,
    )

    @field_validator("target_industries")
    @classmethod
    def normalize_industries(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in values:
            norm = " ".join(item.split()).lower()
            if not norm:
                raise ValueError("target_industries cannot contain blank values")
            if norm not in seen:
                seen.add(norm)
                cleaned.append(norm)
        if not cleaned:
            raise ValueError("target_industries must contain at least one entry")
        return cleaned

    @field_validator("target_countries")
    @classmethod
    def normalize_countries(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in values:
            norm = " ".join(item.split()).upper()
            if not norm:
                raise ValueError("target_countries cannot contain blank values")
            if norm not in seen:
                seen.add(norm)
                cleaned.append(norm)
        if not cleaned:
            raise ValueError("target_countries must contain at least one entry")
        return cleaned

    @model_validator(mode="after")
    def validate_employee_band(self) -> ICPProfileConfig:
        if self.max_employees < self.min_employees:
            raise ValueError("max_employees must be greater than or equal to min_employees")
        return self


class ScoringWeightsConfig(BaseModel):
    """Top-level component weights for the 0-100 account score (normalized to sum to 1.0)."""

    icp_fit: float = Field(default=0.40, ge=0.0, le=1.0)
    signal_strength: float = Field(default=0.40, ge=0.0, le=1.0)
    recency: float = Field(default=0.20, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_and_normalize_weight_sum(self) -> ScoringWeightsConfig:
        for name, val in (
            ("icp_fit", self.icp_fit),
            ("signal_strength", self.signal_strength),
            ("recency", self.recency),
        ):
            if not math.isfinite(val):
                raise ValueError(f"Weight {name} must be finite")

        total = sum(Decimal(str(v)) for v in (self.icp_fit, self.signal_strength, self.recency))
        if abs(total - Decimal("1.0")) > Decimal("1e-6"):
            raise ValueError(
                f"Scoring weights (icp_fit + signal_strength + recency) must sum to 1.0 (got {total})"
            )

        # Only adjust the largest weight if exact Decimal sum != 1.0 (or float sum > 1.0).
        if total != Decimal("1.0") or (self.icp_fit + self.signal_strength + self.recency) > 1.0:
            weights = {
                "icp_fit": self.icp_fit,
                "signal_strength": self.signal_strength,
                "recency": self.recency,
            }
            largest_key = max(weights, key=lambda k: weights[k])
            other_dec = sum(
                (Decimal(str(v)) for k, v in weights.items() if k != largest_key),
                start=Decimal(0),
            )
            adjusted_dec = Decimal("1.0") - other_dec
            if adjusted_dec < Decimal(0) or adjusted_dec > Decimal(1):
                raise ValueError("Normalized weight out of [0.0, 1.0] range")
            setattr(self, largest_key, float(adjusted_dec))
        return self


class TierThresholdsConfig(BaseModel):
    """Score cutoffs for High / Medium / Low priority tiers."""

    high: float = Field(default=75.0, gt=0.0, le=100.0)
    medium: float = Field(default=45.0, ge=0.0, lt=100.0)

    @model_validator(mode="after")
    def validate_threshold_order(self) -> TierThresholdsConfig:
        if self.high <= self.medium:
            raise ValueError("high tier threshold must be strictly greater than medium")
        return self


class FreshnessDampeningConfig(BaseModel):
    """Signal-strength age dampening inside the active lookback window.

    Intentional overlap note:
    - ``signal_strength`` applies per-signal freshness dampening so older signals within
      ``lookback_days`` contribute less cumulative strength (1.0 -> 0.70 -> 0.35), while
      signals older than ``lookback_days`` are excluded from signal strength.
    - The separate ``recency`` component evaluates how recently the account showed *any*
      buying signal so stale accounts are clearly separated from actively moving accounts.
    """

    fresh_days: int = Field(default=30, ge=1, le=365)
    aging_days: int = Field(default=90, ge=2, le=730)
    fresh_multiplier: float = Field(default=1.0, gt=0.0, le=1.0)
    aging_multiplier: float = Field(default=0.70, gt=0.0, le=1.0)
    older_in_window_multiplier: float = Field(default=0.35, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_buckets(self) -> FreshnessDampeningConfig:
        if self.aging_days <= self.fresh_days:
            raise ValueError("aging_days must be strictly greater than fresh_days")
        if not (
            self.fresh_multiplier >= self.aging_multiplier >= self.older_in_window_multiplier
        ):
            raise ValueError(
                "Dampening multipliers must be non-increasing: "
                "fresh_multiplier >= aging_multiplier >= older_in_window_multiplier"
            )
        return self


class ScoringConfig(BaseModel):
    """Complete deterministic scoring configuration (v1).

    Signal-strength normalization rules:
    - ``signal_type_weights`` assigns an explicit budget share per allowed signal type
      and must sum to 100.0 across all allowed signal types.
    - Each signal's contribution is ``weight[type] * confidence * freshness_multiplier``,
      with total contribution per ``signal_type`` capped at ``weight[type]``.
    - Because per-type contributions are capped and weights sum to 100.0,
      ``signal_strength_score`` is bounded naturally in ``[0.0, 100.0]`` without a
      separate diversity bonus in v1.
    """

    formula_version: Literal["v1"] = "v1"
    weights: ScoringWeightsConfig = Field(default_factory=ScoringWeightsConfig)
    signal_type_weights: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_SIGNAL_TYPE_WEIGHTS)
    )
    lookback_days: int = Field(default=180, ge=7, le=730)
    stale_after_days: int = Field(default=90, ge=1, le=730)
    freshness_dampening: FreshnessDampeningConfig = Field(default_factory=FreshnessDampeningConfig)
    tier_thresholds: TierThresholdsConfig = Field(default_factory=TierThresholdsConfig)

    @field_validator("signal_type_weights")
    @classmethod
    def validate_signal_type_weights(cls, raw_weights: dict[str, float]) -> dict[str, float]:
        normalized: dict[str, float] = {}
        for key, value in raw_weights.items():
            norm_key = key.strip().lower()
            if norm_key not in ALLOWED_SIGNAL_TYPES:
                raise ValueError(f"Unsupported signal type in signal_type_weights: {key!r}")
            if not math.isfinite(value) or value < 0.0:
                raise ValueError(
                    f"Signal type weight for {norm_key!r} must be a non-negative finite number"
                )
            normalized[norm_key] = float(value)

        missing = sorted(ALLOWED_SIGNAL_TYPES - set(normalized.keys()))
        if missing:
            raise ValueError(
                f"signal_type_weights must define all allowed signal types; missing: {', '.join(missing)}"
            )

        total = sum((Decimal(str(v)) for v in normalized.values()), start=Decimal(0))
        if abs(total - Decimal("100.0")) > Decimal("1e-6"):
            raise ValueError(f"signal_type_weights must sum to 100.0 (got {total})")

        if total != Decimal("100.0") or sum(normalized.values()) > 100.0:
            largest_key = max(normalized, key=lambda k: normalized[k])
            other_dec = sum(
                (Decimal(str(v)) for k, v in normalized.items() if k != largest_key),
                start=Decimal(0),
            )
            adjusted_dec = Decimal("100.0") - other_dec
            if adjusted_dec < Decimal(0):
                raise ValueError("Normalized signal_type_weights cannot be negative")
            normalized[largest_key] = float(adjusted_dec)
        return normalized

    @model_validator(mode="after")
    def validate_window_consistency(self) -> ScoringConfig:
        if self.freshness_dampening.aging_days >= self.lookback_days:
            raise ValueError(
                "freshness_dampening.aging_days must be strictly less than lookback_days "
                "so the older-in-window dampening tier remains reachable"
            )
        if self.stale_after_days > self.lookback_days:
            raise ValueError("stale_after_days cannot exceed lookback_days")
        return self


class ICPProfileResponse(BaseModel):
    """API response wrapping persisted ICP profile config and update timestamp."""

    config: ICPProfileConfig
    updated_at: datetime | None = None


class ScoringConfigResponse(BaseModel):
    """API response wrapping persisted scoring config and update timestamp."""

    config: ScoringConfig
    updated_at: datetime | None = None


def _clean_nonblank_label(value: str, field_name: str, *, max_length: int = 120) -> str:
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError(f"{field_name} must not be blank")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_name} must be at most {max_length} characters")
    return cleaned


class RoutingRulesConfig(BaseModel):
    """Configurable deterministic M4-B GTM routing thresholds, owners, and queues."""

    model_config = ConfigDict(extra="forbid")

    rule_version: Literal["v1"] = "v1"
    enterprise_employee_threshold: int = Field(default=500, ge=1, le=10_000_000)
    enterprise_ae_owner: str = Field(default="ae-enterprise", min_length=1, max_length=120)
    enterprise_ae_queue: str = Field(default="enterprise_ae_queue", min_length=1, max_length=120)
    midmarket_ae_owner: str = Field(default="ae-midmarket", min_length=1, max_length=120)
    midmarket_ae_queue: str = Field(default="midmarket_ae_queue", min_length=1, max_length=120)
    sdr_owner: str = Field(default="sdr-outbound", min_length=1, max_length=120)
    sdr_queue: str = Field(default="sdr_queue", min_length=1, max_length=120)
    nurture_owner: str = Field(default="growth-nurture", min_length=1, max_length=120)
    nurture_queue: str = Field(default="nurture_queue", min_length=1, max_length=120)
    evidence_review_owner: str = Field(
        default="evidence-review-queue", min_length=1, max_length=120
    )
    evidence_review_queue: str = Field(
        default="evidence_review_queue", min_length=1, max_length=120
    )

    @field_validator(
        "enterprise_ae_owner",
        "enterprise_ae_queue",
        "midmarket_ae_owner",
        "midmarket_ae_queue",
        "sdr_owner",
        "sdr_queue",
        "nurture_owner",
        "nurture_queue",
        "evidence_review_owner",
        "evidence_review_queue",
    )
    @classmethod
    def validate_destination_label(cls, value: str, info) -> str:
        return _clean_nonblank_label(value, info.field_name, max_length=120)

    @model_validator(mode="after")
    def validate_evidence_review_isolation(self) -> RoutingRulesConfig:
        sales_owners = {
            self.enterprise_ae_owner.lower(),
            self.midmarket_ae_owner.lower(),
            self.sdr_owner.lower(),
            self.nurture_owner.lower(),
        }
        if self.evidence_review_owner.lower() in sales_owners:
            raise ValueError(
                "evidence_review_owner must be distinct from enterprise_ae_owner, "
                "midmarket_ae_owner, sdr_owner, and nurture_owner"
            )

        sales_queues = {
            self.enterprise_ae_queue.lower(),
            self.midmarket_ae_queue.lower(),
            self.sdr_queue.lower(),
            self.nurture_queue.lower(),
        }
        if self.evidence_review_queue.lower() in sales_queues:
            raise ValueError(
                "evidence_review_queue must be distinct from enterprise_ae_queue, "
                "midmarket_ae_queue, sdr_queue, and nurture_queue"
            )
        return self


class RoutingRulesResponse(BaseModel):
    """API response wrapping persisted M4-B routing rules and update timestamp."""

    config: RoutingRulesConfig
    updated_at: datetime | None = None
