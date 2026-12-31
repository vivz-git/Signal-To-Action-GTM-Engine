"""Pydantic schemas for M4-A GTM routing actions and human review lifecycle."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


class RoutingActionRouteRequest(BaseModel):
    """Request payload for deterministic routing of an approved RoutingAction.

    Note: Because this local MVP has no authentication, ``routed_by`` is an
    operator-supplied display/audit label rather than verified identity or auth.
    """

    model_config = ConfigDict(extra="forbid")

    routed_by: str = Field(default="operator", min_length=1, max_length=120)
    override_owner: str | None = Field(default=None, max_length=120)
    override_reason: str | None = Field(default=None, max_length=500)

    @field_validator("routed_by")
    @classmethod
    def clean_routed_by(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("routed_by must not be blank")
        return cleaned

    @field_validator("override_owner")
    @classmethod
    def clean_override_owner(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("override_owner must not be blank when supplied")
        if len(cleaned) > 120:
            raise ValueError("override_owner must be at most 120 characters")
        return cleaned

    @field_validator("override_reason")
    @classmethod
    def clean_override_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None

    @model_validator(mode="after")
    def validate_override_reason_pair(self) -> RoutingActionRouteRequest:
        if self.override_owner is not None and not self.override_reason:
            raise ValueError("override_reason is required when override_owner is supplied")
        if self.override_owner is None and self.override_reason is not None:
            raise ValueError("override_reason cannot be supplied without override_owner")
        return self


class RoutingActionOut(BaseModel):
    """Serialized RoutingAction record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    research_report_id: uuid.UUID | None
    recommended_owner: str
    recommended_action: str
    priority: str
    routing_queue: str | None = None
    routing_explanation: dict[str, Any] = Field(default_factory=dict)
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
