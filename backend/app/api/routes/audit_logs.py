"""Audit log query endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.common import AuditLogOut, PaginatedResponse
from app.services.audit import list_audit_logs

router = APIRouter(prefix="/api/audit-logs", tags=["audit-logs"])


@router.get("", response_model=PaginatedResponse[AuditLogOut])
def list_audit_logs_endpoint(
    db: Annotated[Session, Depends(get_db)],
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    event_type: str | None = Query(default=None, max_length=100),
    entity_type: str | None = Query(default=None, max_length=80),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[AuditLogOut]:
    """Return paginated audit log events."""
    return list_audit_logs(
        db,
        account_id=account_id,
        event_type=event_type,
        entity_type=entity_type,
        page=page,
        page_size=page_size,
    )
