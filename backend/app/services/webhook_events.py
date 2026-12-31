"""Transactional webhook outbox event service and read-only query APIs (M4-D)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.intelligence import RoutingAction
from app.models.operations import WebhookEvent
from app.schemas.common import PaginatedResponse
from app.schemas.webhook_events import WebhookEventOut, WebhookEventType


class WebhookEventNotFoundError(LookupError):
    """Raised when a WebhookEvent does not exist."""


def build_routing_action_event_payload(
    action: RoutingAction,
    *,
    event_type: WebhookEventType,
) -> dict[str, Any]:
    """Build a minimal, JSON-serializable, non-sensitive v1 event payload."""
    exp = action.routing_explanation or {}
    safeguard = exp.get("safeguard")
    safeguard_triggered = (
        safeguard.get("triggered") if isinstance(safeguard, dict) else None
    )

    routing_snapshot: dict[str, Any] = {
        "id": str(action.id),
        "account_id": str(action.account_id),
        "research_report_id": (
            str(action.research_report_id) if action.research_report_id else None
        ),
        "recommended_action": action.recommended_action,
        "priority": action.priority,
        "recommended_owner": action.recommended_owner,
        "routing_queue": action.routing_queue,
        "review_status": action.review_status,
        "dispatch_status": action.dispatch_status,
    }
    if event_type in {"routing_action.routed", "routing_action.rerouted"}:
        routing_snapshot["matched_rule"] = exp.get("matched_rule")
        routing_snapshot["rule_version"] = exp.get("rule_version")
        routing_snapshot["safeguard_triggered"] = safeguard_triggered
        routing_snapshot["source_report_missing"] = exp.get("source_report_missing")

    return {
        "event_type": event_type,
        "event_version": "v1",
        "routing_action": routing_snapshot,
    }


def _next_idempotency_key(
    db: Session,
    *,
    action: RoutingAction,
    event_type: WebhookEventType,
) -> str:
    if event_type == "routing_action.rerouted":
        prior_count = (
            db.scalar(
                select(func.count(WebhookEvent.id)).where(
                    WebhookEvent.aggregate_type == "routing_action",
                    WebhookEvent.aggregate_id == str(action.id),
                    WebhookEvent.event_type == "routing_action.rerouted",
                )
            )
            or 0
        )
        return f"routing_action:{action.id}:rerouted:{prior_count + 1}:v1"
    action_suffix = event_type.split(".", maxsplit=1)[1]
    return f"routing_action:{action.id}:{action_suffix}:v1"


def record_routing_action_event(
    db: Session,
    *,
    action: RoutingAction,
    event_type: WebhookEventType,
    idempotency_key: str | None = None,
) -> WebhookEvent:
    """Append a WebhookEvent to the caller's active transaction without committing.

    Uses deterministic idempotency keys and a nested savepoint so duplicate emissions
    are ignored without corrupting the caller's enclosing transaction.
    """
    idem_key = idempotency_key or _next_idempotency_key(
        db, action=action, event_type=event_type
    )
    existing = db.scalar(
        select(WebhookEvent).where(WebhookEvent.idempotency_key == idem_key)
    )
    if existing is not None:
        return existing

    event = WebhookEvent(
        event_type=event_type,
        event_version="v1",
        aggregate_type="routing_action",
        aggregate_id=str(action.id),
        account_id=action.account_id,
        payload_json=build_routing_action_event_payload(action, event_type=event_type),
        idempotency_key=idem_key,
    )
    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
        return event
    except IntegrityError:
        recovered = db.scalar(
            select(WebhookEvent).where(WebhookEvent.idempotency_key == idem_key)
        )
        if recovered is None:
            raise
        return recovered


def list_webhook_events(
    db: Session,
    *,
    event_type: WebhookEventType | None = None,
    aggregate_type: str | None = None,
    aggregate_id: str | None = None,
    account_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> PaginatedResponse[WebhookEventOut]:
    """Return filtered, deterministically sorted, paginated WebhookEvents."""
    conditions = []
    if event_type is not None:
        conditions.append(WebhookEvent.event_type == event_type)
    if aggregate_type and aggregate_type.strip():
        conditions.append(WebhookEvent.aggregate_type == aggregate_type.strip())
    if aggregate_id and aggregate_id.strip():
        conditions.append(WebhookEvent.aggregate_id == aggregate_id.strip())
    if account_id is not None:
        conditions.append(WebhookEvent.account_id == account_id)

    total = db.scalar(select(func.count(WebhookEvent.id)).where(*conditions)) or 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    offset = (page - 1) * page_size

    rows = db.scalars(
        select(WebhookEvent)
        .where(*conditions)
        .order_by(desc(WebhookEvent.created_at), desc(WebhookEvent.id))
        .offset(offset)
        .limit(page_size)
    ).all()

    return PaginatedResponse[WebhookEventOut](
        items=[WebhookEventOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_webhook_event(db: Session, event_id: uuid.UUID) -> WebhookEventOut:
    """Return a single WebhookEvent or raise WebhookEventNotFoundError."""
    row = db.get(WebhookEvent, event_id)
    if row is None:
        raise WebhookEventNotFoundError(f"WebhookEvent {event_id} not found")
    return WebhookEventOut.model_validate(row)
