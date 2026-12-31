"""Read-only webhook outbox event endpoints (M4-D)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.common import PaginatedResponse
from app.schemas.webhook_events import WebhookEventOut, WebhookEventType
from app.services.webhook_events import (
    WebhookEventNotFoundError,
    get_webhook_event,
    list_webhook_events,
)

router = APIRouter(prefix="/api/webhook-events", tags=["webhook-events"])


@router.get("", response_model=PaginatedResponse[WebhookEventOut])
def list_webhook_events_endpoint(
    db: Annotated[Session, Depends(get_db)],
    event_type: WebhookEventType | None = None,
    aggregate_type: str | None = Query(default=None, max_length=80),
    aggregate_id: str | None = Query(default=None, max_length=120),
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedResponse[WebhookEventOut]:
    """List persisted webhook outbox events with filtering and pagination."""
    return list_webhook_events(
        db,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        account_id=account_id,
        page=page,
        page_size=page_size,
    )


@router.get("/{event_id}", response_model=WebhookEventOut)
def get_webhook_event_endpoint(
    event_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> WebhookEventOut:
    """Return a single persisted webhook outbox event."""
    try:
        return get_webhook_event(db, event_id)
    except WebhookEventNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
