"""Pydantic schemas for Signals and CSV signal imports."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ImportRowError
from app.services.domain_norm import normalize_domain, validate_url_port

ALLOWED_SIGNAL_TYPES: frozenset[str] = frozenset(
    {
        "job_posting",
        "tech_stack_change",
        "funding_event",
        "leadership_change",
        "expansion",
        "compliance_initiative",
        "product_launch",
        "partnership",
    }
)


def parse_observed_datetime(raw: str | datetime) -> datetime:
    """Parse an ISO date or datetime into a UTC-aware datetime and reject far-future dates."""
    if isinstance(raw, datetime):
        dt = raw
    else:
        text = raw.strip()
        if not text:
            raise ValueError("observed_at cannot be empty")
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        dt = datetime.fromisoformat(text)

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    else:
        dt = dt.astimezone(UTC)

    if dt > datetime.now(UTC) + timedelta(days=1):
        raise ValueError("observed_at cannot be in the future")
    return dt


def validate_http_source_url(raw_url: str) -> str:
    """Ensure source_url is a valid http:// or https:// URL with a valid port."""
    cleaned = raw_url.strip()
    if any(ch.isspace() for ch in cleaned):
        raise ValueError(f"source_url cannot contain whitespace: {raw_url!r}")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise ValueError(f"source_url must be a valid http:// or https:// URL: {raw_url!r}")
    validate_url_port(parsed, raw_url)
    return cleaned


class SignalCreate(BaseModel):
    """Payload to ingest a single buying signal."""

    account_id: uuid.UUID | None = None
    domain: str | None = Field(default=None, max_length=255)
    signal_type: str = Field(min_length=1, max_length=100)
    observed_at: datetime | str
    source_url: str = Field(min_length=1, max_length=1000)
    evidence_excerpt: str = Field(min_length=5, max_length=5000)
    confidence: float = Field(ge=0.0, le=1.0)
    ingestion_source: str = Field(default="manual", min_length=1, max_length=100)
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("domain")
    @classmethod
    def validate_domain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_domain(value)

    @field_validator("signal_type")
    @classmethod
    def validate_signal_type(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in ALLOWED_SIGNAL_TYPES:
            allowed = ", ".join(sorted(ALLOWED_SIGNAL_TYPES))
            raise ValueError(f"Unsupported signal_type {value!r}. Allowed: {allowed}")
        return normalized

    @field_validator("observed_at")
    @classmethod
    def validate_observed_at(cls, value: datetime | str) -> datetime:
        return parse_observed_datetime(value)

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str) -> str:
        return validate_http_source_url(value)

    @field_validator("evidence_excerpt")
    @classmethod
    def clean_excerpt(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 5:
            raise ValueError("evidence_excerpt must contain at least 5 non-whitespace characters")
        return cleaned


class SignalOut(BaseModel):
    """Serialized Signal record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    company_name: str | None = None
    normalized_domain: str | None = None
    signal_type: str
    observed_at: datetime
    source_url: str
    evidence_excerpt: str
    confidence: float
    ingestion_source: str
    dedupe_hash: str
    raw_payload: dict[str, Any]
    created_at: datetime


class SignalImportResult(BaseModel):
    """Summary returned after processing a signals CSV upload."""

    total_rows: int
    created_count: int
    skipped_duplicate_count: int
    error_count: int
    errors: list[ImportRowError] = Field(default_factory=list)
    duplicates: list[ImportRowError] = Field(default_factory=list)
    created_signal_ids: list[uuid.UUID] = Field(default_factory=list)


class DemoSeedResult(BaseModel):
    """Summary returned after loading synthetic demo accounts, contacts, and signals."""

    accounts_created: int
    accounts_existing: int
    contacts_created: int
    signals_created: int
    signals_skipped_duplicate: int
