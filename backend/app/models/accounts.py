"""Account and Contact ORM models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.intelligence import AccountScore, ResearchReport, RoutingAction, Signal
    from app.models.operations import AuditLog, WebhookEvent


class Account(Base):
    """Target B2B account company record."""

    __tablename__ = "accounts"
    __table_args__ = (
        Index("ix_accounts_industry_country", "industry", "country"),
        Index("ix_accounts_status_created", "account_status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_domain: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_domain: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True, index=True
    )
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    employee_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    website_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    account_status: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default=text("'active'")
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    contacts: Mapped[list[Contact]] = relationship(
        back_populates="account", cascade="all, delete-orphan", passive_deletes=True
    )
    signals: Mapped[list[Signal]] = relationship(
        back_populates="account", cascade="all, delete-orphan", passive_deletes=True
    )
    scores: Mapped[list[AccountScore]] = relationship(
        back_populates="account", cascade="all, delete-orphan", passive_deletes=True
    )
    research_reports: Mapped[list[ResearchReport]] = relationship(
        back_populates="account", cascade="all, delete-orphan", passive_deletes=True
    )
    routing_actions: Mapped[list[RoutingAction]] = relationship(
        back_populates="account", cascade="all, delete-orphan", passive_deletes=True
    )
    audit_logs: Mapped[list[AuditLog]] = relationship(
        back_populates="account", passive_deletes=True
    )
    webhook_events: Mapped[list[WebhookEvent]] = relationship(
        back_populates="account", passive_deletes=True
    )


class Contact(Base):
    """Contact associated with a target account."""

    __tablename__ = "contacts"
    __table_args__ = (
        Index(
            "uq_contacts_account_lower_email",
            "account_id",
            func.lower(text("email")),
            unique=True,
            postgresql_where=text("email IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    seniority: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(back_populates="contacts")
