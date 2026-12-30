"""Pydantic schemas shared across endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PaginatedResponse[T](BaseModel):
    """Standard paginated list response."""

    items: list[T]
    total: int
    page: int
    page_size: int
    total_pages: int


class ImportRowError(BaseModel):
    """Row-level CSV validation or resolution failure."""

    row_number: int
    field: str | None = None
    identifier: str | None = None
    error: str


class AuditLogOut(BaseModel):
    """Serialized AuditLog record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_run_id: uuid.UUID | None
    account_id: uuid.UUID | None
    actor: str
    event_type: str
    entity_type: str
    entity_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
