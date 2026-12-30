"""Pydantic schemas for deterministic account scores."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AccountScoreOut(BaseModel):
    """Serialized AccountScore snapshot with full configuration and input snapshots."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    total_score: float
    icp_fit_score: float
    signal_strength_score: float
    recency_score: float
    priority_tier: str
    weights_used: dict[str, float]
    reasons: list[str]
    formula_version: str
    config_snapshot: dict[str, Any] = Field(default_factory=dict)
    input_snapshot: dict[str, Any] = Field(default_factory=dict)
    is_current: bool
    scored_at: datetime
