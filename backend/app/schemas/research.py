"""Pydantic schemas for grounded AI research output and persisted reports."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProviderEvidenceItem(BaseModel):
    """Provider-emitted citation referencing an eligible Signal ID and its relevance."""

    model_config = ConfigDict(extra="forbid")

    signal_id: uuid.UUID
    relevance_note: str = Field(min_length=5, max_length=1000)

    @field_validator("relevance_note")
    @classmethod
    def clean_note(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 5:
            raise ValueError("relevance_note must contain at least 5 characters")
        return cleaned


class SuggestedNextAction(BaseModel):
    """Advisory GTM next action suggested by research (never auto-executed)."""

    model_config = ConfigDict(extra="forbid")

    action_type: Literal[
        "ae_discovery_prep",
        "sdr_research_followup",
        "nurture_monitor",
        "human_evidence_review",
    ]
    rationale: str = Field(min_length=5, max_length=1000)
    priority: Literal["high", "medium", "low"]


class ProviderResearchOutput(BaseModel):
    """Strict schema validated directly against AI provider JSON responses."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=10, max_length=3000)
    icp_relevance: str = Field(min_length=10, max_length=2000)
    cited_signal_ids: list[uuid.UUID] = Field(default_factory=list)
    key_evidence: list[ProviderEvidenceItem] = Field(default_factory=list)
    suggested_next_actions: list[SuggestedNextAction] = Field(default_factory=list, min_length=1)
    insufficient_evidence: bool
    evidence_gaps: list[str] = Field(default_factory=list)

    @field_validator("summary", "icp_relevance")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 10:
            raise ValueError("Field must contain at least 10 non-whitespace characters")
        return cleaned

    @field_validator("evidence_gaps")
    @classmethod
    def clean_gaps(cls, values: list[str]) -> list[str]:
        return [" ".join(v.split()) for v in values if v and v.strip()]


class GroundedEvidenceItem(BaseModel):
    """Server-grounded evidence entry populated strictly from stored Signal rows."""

    signal_id: uuid.UUID
    signal_type: str
    observed_at: datetime
    source_url: str
    confidence: float
    evidence_excerpt: str
    relevance_note: str


class ResearchStructuredOutput(BaseModel):
    """Validated, server-grounded structured research payload stored on ResearchReport."""

    summary: str
    icp_relevance: str
    cited_signal_ids: list[str] = Field(default_factory=list)
    key_evidence: list[GroundedEvidenceItem] = Field(default_factory=list)
    suggested_next_actions: list[SuggestedNextAction] = Field(default_factory=list)
    insufficient_evidence: bool
    evidence_gaps: list[str] = Field(default_factory=list)


class ResearchReportOut(BaseModel):
    """Serialized ResearchReport record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    provider_name: str
    model_name: str
    summary: str
    icp_relevance: str
    structured_output: ResearchStructuredOutput | dict[str, Any]
    cited_signal_ids: list[str]
    insufficient_evidence: bool
    status: str
    error_message: str | None = None
    created_at: datetime
