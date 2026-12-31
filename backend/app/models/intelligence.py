"""Signal, AccountScore, ResearchReport, and RoutingAction ORM models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.accounts import Account


class Signal(Base):
    """Observed buying signal with evidence excerpt and confidence."""

    __tablename__ = "signals"
    __table_args__ = (
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_signals_confidence_range",
        ),
        Index("ix_signals_account_observed_at", "account_id", desc("observed_at")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    signal_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    evidence_excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    ingestion_source: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'csv'")
    )
    dedupe_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(back_populates="signals")


class AccountScore(Base):
    """Deterministic explainable score snapshot for an account."""

    __tablename__ = "account_scores"
    __table_args__ = (
        CheckConstraint(
            "total_score >= 0.0 AND total_score <= 100.0",
            name="ck_account_scores_total_range",
        ),
        CheckConstraint(
            "icp_fit_score >= 0.0 AND icp_fit_score <= 100.0",
            name="ck_account_scores_icp_range",
        ),
        CheckConstraint(
            "signal_strength_score >= 0.0 AND signal_strength_score <= 100.0",
            name="ck_account_scores_signal_range",
        ),
        CheckConstraint(
            "recency_score >= 0.0 AND recency_score <= 100.0",
            name="ck_account_scores_recency_range",
        ),
        # Enforce at most one current score per account at the PostgreSQL layer.
        Index(
            "uq_account_scores_single_current",
            "account_id",
            unique=True,
            postgresql_where=text("is_current = true"),
        ),
        Index("ix_account_scores_current_total", "is_current", desc("total_score")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    total_score: Mapped[float] = mapped_column(Float, nullable=False)
    icp_fit_score: Mapped[float] = mapped_column(Float, nullable=False)
    signal_strength_score: Mapped[float] = mapped_column(Float, nullable=False)
    recency_score: Mapped[float] = mapped_column(Float, nullable=False)
    priority_tier: Mapped[str] = mapped_column(String(20), nullable=False)
    weights_used: Mapped[dict[str, float]] = mapped_column(JSONB, nullable=False)
    reasons: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    formula_version: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'v1'")
    )
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    scored_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(back_populates="scores")


class ResearchReport(Base):
    """AI-generated structured evidence synthesis grounded in supplied signals."""

    __tablename__ = "research_reports"
    __table_args__ = (
        Index("ix_research_reports_account_created", "account_id", desc("created_at")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider_name: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    icp_relevance: Mapped[str] = mapped_column(Text, nullable=False)
    structured_output: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    cited_signal_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    insufficient_evidence: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"), index=True
    )
    status: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default=text("'completed'")
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(back_populates="research_reports")
    routing_actions: Mapped[list[RoutingAction]] = relationship(back_populates="research_report")


class RoutingAction(Base):
    """Human-reviewable owner and next-action recommendation."""

    __tablename__ = "routing_actions"
    __table_args__ = (
        CheckConstraint(
            "priority IN ('high', 'medium', 'low')",
            name="ck_routing_actions_priority",
        ),
        CheckConstraint(
            "review_status IN ('pending_review', 'approved', 'dismissed')",
            name="ck_routing_actions_review_status",
        ),
        Index("ix_routing_actions_review_created", "review_status", desc("created_at")),
        Index(
            "ix_routing_actions_status_priority_created",
            "review_status",
            "priority",
            desc("created_at"),
        ),
        Index("ix_routing_actions_dispatch_status", "dispatch_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    research_report_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("research_reports.id", ondelete="SET NULL"),
        nullable=True,
    )
    recommended_owner: Mapped[str] = mapped_column(String(255), nullable=False)
    recommended_action: Mapped[str] = mapped_column(String(120), nullable=False)
    priority: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'medium'")
    )
    routing_queue: Mapped[str | None] = mapped_column(String(120), nullable=True)
    routing_explanation: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default=text("'pending_review'")
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatch_status: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default=text("'not_dispatched'")
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128), nullable=True, unique=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(back_populates="routing_actions")
    research_report: Mapped[ResearchReport | None] = relationship(back_populates="routing_actions")
