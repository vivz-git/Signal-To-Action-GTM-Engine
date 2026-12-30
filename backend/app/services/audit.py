"""Audit logging helpers."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models.operations import AuditLog
from app.schemas.common import AuditLogOut, PaginatedResponse


def record_audit_log(
    db: Session,
    *,
    actor: str,
    event_type: str,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any] | None = None,
    account_id: uuid.UUID | None = None,
    workflow_run_id: uuid.UUID | None = None,
) -> AuditLog:
    """Append an immutable AuditLog entry to the current session."""
    entry = AuditLog(
        workflow_run_id=workflow_run_id,
        account_id=account_id,
        actor=actor,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
    )
    db.add(entry)
    return entry


def list_audit_logs(
    db: Session,
    *,
    account_id: uuid.UUID | None = None,
    event_type: str | None = None,
    entity_type: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> PaginatedResponse[AuditLogOut]:
    """Return paginated, filterable audit log entries ordered newest first."""
    conditions = []
    if account_id is not None:
        conditions.append(AuditLog.account_id == account_id)
    if event_type:
        conditions.append(AuditLog.event_type == event_type.strip())
    if entity_type:
        conditions.append(AuditLog.entity_type == entity_type.strip())

    total = db.scalar(select(func.count(AuditLog.id)).where(*conditions)) or 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    offset = (page - 1) * page_size

    rows = db.scalars(
        select(AuditLog)
        .where(*conditions)
        .order_by(desc(AuditLog.created_at), desc(AuditLog.id))
        .offset(offset)
        .limit(page_size)
    ).all()

    return PaginatedResponse[AuditLogOut](
        items=[AuditLogOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
