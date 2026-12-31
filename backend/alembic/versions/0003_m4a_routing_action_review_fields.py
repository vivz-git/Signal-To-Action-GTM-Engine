"""Add priority and review_status constraints to routing_actions for M4-A.

Revision ID: 0003_routing_action_reviews
Revises: 0002_account_score_snapshots
Create Date: 2026-12-31

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_routing_action_reviews"
down_revision: Union[str, Sequence[str], None] = "0002_account_score_snapshots"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "routing_actions",
        sa.Column(
            "priority",
            sa.String(length=20),
            server_default=sa.text("'medium'"),
            nullable=False,
        ),
    )

    # Normalize any pre-existing rows safely before enforcing CHECK constraints.
    op.execute(
        "UPDATE routing_actions SET priority = 'medium' "
        "WHERE priority IS NULL OR priority NOT IN ('high', 'medium', 'low')"
    )
    op.execute(
        "UPDATE routing_actions SET review_status = 'dismissed' "
        "WHERE review_status = 'rejected'"
    )
    op.execute(
        "UPDATE routing_actions SET review_status = 'pending_review' "
        "WHERE review_status IS NULL "
        "OR review_status NOT IN ('pending_review', 'approved', 'dismissed')"
    )

    op.create_check_constraint(
        "ck_routing_actions_priority",
        "routing_actions",
        "priority IN ('high', 'medium', 'low')",
    )
    op.create_check_constraint(
        "ck_routing_actions_review_status",
        "routing_actions",
        "review_status IN ('pending_review', 'approved', 'dismissed')",
    )
    op.create_index(
        "ix_routing_actions_status_priority_created",
        "routing_actions",
        ["review_status", "priority", sa.text("created_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_routing_actions_status_priority_created", table_name="routing_actions")
    op.drop_constraint("ck_routing_actions_review_status", "routing_actions", type_="check")
    op.drop_constraint("ck_routing_actions_priority", "routing_actions", type_="check")
    op.drop_column("routing_actions", "priority")
