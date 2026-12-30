"""Pydantic schemas for Accounts, Contacts, and CSV account imports."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from app.schemas.common import ImportRowError
from app.schemas.research import ResearchReportOut
from app.schemas.scoring import AccountScoreOut
from app.schemas.signals import SignalOut
from app.services.domain_norm import normalize_domain, normalize_http_url

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ContactInput(BaseModel):
    """Input payload for creating/upserting an account contact."""

    full_name: str = Field(min_length=1, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    title: str | None = Field(default=None, max_length=255)
    department: str | None = Field(default=None, max_length=120)
    seniority: str | None = Field(default=None, max_length=80)
    is_primary: bool = True

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Contact full_name cannot be blank")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not cleaned:
            return None
        if not _EMAIL_RE.match(cleaned):
            raise ValueError(f"Invalid email address: {value!r}")
        return cleaned


class ContactOut(BaseModel):
    """Serialized Contact record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    full_name: str
    email: str | None
    title: str | None
    department: str | None
    seniority: str | None
    is_primary: bool
    created_at: datetime


class AccountCreate(BaseModel):
    """Payload to create a target account."""

    company_name: str = Field(min_length=1, max_length=255)
    domain: str = Field(min_length=1, max_length=255)
    industry: str | None = Field(default=None, max_length=120)
    employee_count: int | None = Field(default=None, ge=1, le=10_000_000)
    country: str | None = Field(default=None, max_length=100)
    website_url: str | None = Field(default=None, max_length=500)
    account_status: str = Field(default="active", max_length=50)
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    primary_contact: ContactInput | None = None

    @field_validator("company_name")
    @classmethod
    def clean_company_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("company_name cannot be blank")
        return cleaned

    @field_validator("domain")
    @classmethod
    def validate_domain(cls, value: str) -> str:
        # Validate normalization early while returning trimmed raw value for storage.
        normalize_domain(value)
        return value.strip()

    @field_validator("website_url")
    @classmethod
    def validate_website_url(cls, value: str | None) -> str | None:
        return normalize_http_url(value)


class AccountUpdate(BaseModel):
    """Partial update payload for an account."""

    company_name: str | None = Field(default=None, min_length=1, max_length=255)
    industry: str | None = Field(default=None, max_length=120)
    employee_count: int | None = Field(default=None, ge=1, le=10_000_000)
    country: str | None = Field(default=None, max_length=100)
    website_url: str | None = Field(default=None, max_length=500)
    account_status: str | None = Field(default=None, max_length=50)
    metadata_json: dict[str, Any] | None = None

    @field_validator("company_name", "account_status")
    @classmethod
    def validate_non_nullable_strings(
        cls, value: str | None, info: ValidationInfo
    ) -> str:
        if value is None:
            raise ValueError(f"{info.field_name} cannot be null")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{info.field_name} cannot be blank")
        return cleaned

    @field_validator("industry", "country")
    @classmethod
    def clean_nullable_strings(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("website_url")
    @classmethod
    def validate_website_url(cls, value: str | None) -> str | None:
        return normalize_http_url(value)

    @model_validator(mode="after")
    def validate_non_nullable_fields_when_set(self) -> AccountUpdate:
        if "metadata_json" in self.model_fields_set and self.metadata_json is None:
            raise ValueError("metadata_json cannot be null")
        return self


class AccountOut(BaseModel):
    """Serialized Account summary record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_name: str
    raw_domain: str
    normalized_domain: str
    industry: str | None
    employee_count: int | None
    country: str | None
    website_url: str | None
    account_status: str
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class AccountListItemOut(AccountOut):
    """Account list item enriched with aggregate counts."""

    signal_count: int = 0
    contact_count: int = 0


class AccountDetailOut(AccountOut):
    """Full account detail including contacts, recent signals, current score, and latest report."""

    contacts: list[ContactOut] = Field(default_factory=list)
    recent_signals: list[SignalOut] = Field(default_factory=list)
    signal_count: int = 0
    current_score: AccountScoreOut | None = None
    latest_report: ResearchReportOut | None = None


class AccountImportResult(BaseModel):
    """Summary returned after processing an accounts CSV upload."""

    total_rows: int
    created_count: int
    updated_count: int
    skipped_duplicate_count: int
    error_count: int
    errors: list[ImportRowError] = Field(default_factory=list)
    duplicates: list[ImportRowError] = Field(default_factory=list)
    created_account_ids: list[uuid.UUID] = Field(default_factory=list)
