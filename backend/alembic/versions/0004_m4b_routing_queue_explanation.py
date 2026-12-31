"""Add routing_queue and routing_explanation to routing_actions for M4-B.

Revision ID: 0004_routing_queue_explanation
Revises: 0003_routing_action_reviews
Create Date: 2026-12-31

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_routing_queue_explanation"
down_revision: Union[str, Sequence[str], None] = "0003_routing_action_reviews"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "routing_actions",
        sa.Column("routing_queue", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "routing_actions",
        sa.Column(
            "routing_explanation",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("routing_actions", "routing_explanation")
    op.drop_column("routing_actions", "routing_queue")
