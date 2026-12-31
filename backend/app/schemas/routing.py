"""Pydantic schemas for M4-A GTM routing actions and human review lifecycle."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ActionPriority = Literal["high", "medium", "low"]
ReviewStatus = Literal["pending_review", "approved", "dismissed"]


class RoutingActionGenerateRequest(BaseModel):
    """Optional request body specifying which completed ResearchReport to materialize."""

    model_config = ConfigDict(extra="forbid")

    research_report_id: uuid.UUID | None = None


class RoutingActionReviewRequest(BaseModel):
    """Request payload for approving or dismissing a pending_review RoutingAction.

    Note: Because this local MVP has no authentication, ``reviewed_by`` is an
    operator-supplied display/audit label rather than verified identity or auth.
    """

    model_config = ConfigDict(extra="forbid")

    reviewed_by: str = Field(min_length=1, max_length=120)
    review_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("reviewed_by")
    @classmethod
    def clean_reviewed_by(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("reviewed_by must not be blank")
        return cleaned

    @field_validator("review_notes")
    @classmethod
    def clean_review_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None


class RoutingActionOut(BaseModel):
    """Serialized RoutingAction record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    research_report_id: uuid.UUID | None
    recommended_owner: str
    recommended_action: str
    priority: str
    rationale: str
    review_status: str
    reviewed_by: str | None = None
    review_notes: str | None = None
    reviewed_at: datetime | None = None
    dispatch_status: str
    dispatched_at: datetime | None = None
    idempotency_key: str | None = None
    created_at: datetime


class RoutingActionMaterializeResult(BaseModel):
    """Summary of materialized RoutingActions for a completed ResearchReport."""

    research_report_id: uuid.UUID
    account_id: uuid.UUID
    created_count: int
    existing_count: int
    actions: list[RoutingActionOut]
