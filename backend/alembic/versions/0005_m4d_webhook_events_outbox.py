"""Add webhook_events transactional outbox table for M4-D.

Revision ID: 0005_webhook_events_outbox
Revises: 0004_routing_queue_explanation
Create Date: 2026-12-31

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_webhook_events_outbox"
down_revision: Union[str, Sequence[str], None] = "0004_routing_queue_explanation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "webhook_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column(
            "event_version",
            sa.String(length=16),
            server_default=sa.text("'v1'"),
            nullable=False,
        ),
        sa.Column("aggregate_type", sa.String(length=80), nullable=False),
        sa.Column("aggregate_id", sa.String(length=120), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("event_version = 'v1'", name="ck_webhook_events_version"),
        sa.CheckConstraint(
            "event_type IN ("
            "'routing_action.created', "
            "'routing_action.approved', "
            "'routing_action.dismissed', "
            "'routing_action.routed', "
            "'routing_action.rerouted'"
            ")",
            name="ck_webhook_events_type",
        ),
    )
    op.create_index("ix_webhook_events_event_type", "webhook_events", ["event_type"], unique=False)
    op.create_index("ix_webhook_events_account_id", "webhook_events", ["account_id"], unique=False)
    op.create_index(
        "ix_webhook_events_idempotency_key", "webhook_events", ["idempotency_key"], unique=True
    )
    op.create_index(
        "ix_webhook_events_aggregate",
        "webhook_events",
        ["aggregate_type", "aggregate_id"],
        unique=False,
    )
    op.create_index(
        "ix_webhook_events_account_created",
        "webhook_events",
        ["account_id", sa.text("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_webhook_events_created_at_desc",
        "webhook_events",
        [sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_webhook_events_created_at_desc", table_name="webhook_events")
    op.drop_index("ix_webhook_events_account_created", table_name="webhook_events")
    op.drop_index("ix_webhook_events_aggregate", table_name="webhook_events")
    op.drop_index("ix_webhook_events_idempotency_key", table_name="webhook_events")
    op.drop_index("ix_webhook_events_account_id", table_name="webhook_events")
    op.drop_index("ix_webhook_events_event_type", table_name="webhook_events")
    op.drop_table("webhook_events")
