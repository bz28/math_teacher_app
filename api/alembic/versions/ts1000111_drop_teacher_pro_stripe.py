"""drop Teacher Pro's Stripe columns and webhook log

Revision ID: ts1000111
Revises: wt1000110
Create Date: 2026-12-21 00:00:00.000000

Teacher Pro (a self-serve Stripe subscription for independent teachers)
is gone: Veradic is sold to schools. Nobody ever subscribed (prod had no
user with a Stripe customer or subscription and no processed webhook
event), so there is no data to keep. Drops users.stripe_customer_id,
users.stripe_subscription_id (with their indexes) and the
stripe_processed_events table.

Downgrade restores the empty columns and table.

**MERGE ORDER MATTERS.** The release before this one (#1151) stops
mapping the two columns, so its container's queries never name them. Railway runs this
migration at boot while that container still serves, so this must not
ship until #1151 is live in production. Check before merging that main's
deploy of #1151 finished (Railway deployment for its merge commit is
SUCCESS, and /v1/health is healthy on it).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "ts1000111"
down_revision: str | None = "wt1000110"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index(op.f("ix_users_stripe_subscription_id"), table_name="users")
    op.drop_column("users", "stripe_subscription_id")
    op.drop_index(op.f("ix_users_stripe_customer_id"), table_name="users")
    op.drop_column("users", "stripe_customer_id")
    op.drop_table("stripe_processed_events")


def downgrade() -> None:
    op.create_table(
        "stripe_processed_events",
        sa.Column("event_id", sa.String(length=255), primary_key=True),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column("users", sa.Column("stripe_customer_id", sa.String(length=255), nullable=True))
    op.create_index(op.f("ix_users_stripe_customer_id"), "users", ["stripe_customer_id"], unique=True)
    op.add_column("users", sa.Column("stripe_subscription_id", sa.String(length=255), nullable=True))
    op.create_index(op.f("ix_users_stripe_subscription_id"), "users", ["stripe_subscription_id"])
