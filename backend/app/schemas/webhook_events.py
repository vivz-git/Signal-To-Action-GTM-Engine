"""Pydantic schemas for M4-D persistent webhook event outbox."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

WebhookEventType = Literal[
    "routing_action.created",
    "routing_action.approved",
    "routing_action.dismissed",
    "routing_action.routed",
    "routing_action.rerouted",
]


class WebhookEventOut(BaseModel):
    """Serialized WebhookEvent outbox record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    event_version: str
    aggregate_type: str
    aggregate_id: str
    account_id: uuid.UUID | None = None
    payload_json: dict[str, Any]
    idempotency_key: str
    created_at: datetime
