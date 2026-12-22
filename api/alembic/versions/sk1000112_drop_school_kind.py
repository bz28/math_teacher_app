"""drop schools.kind: one kind of school

Revision ID: sk1000112
Revises: ts1000111
Create Date: 2026-12-21 00:00:00.000000

`kind` split real partner schools ('institutional') from the synthetic
personal "school" each self-signed-up teacher got ('individual',
bp1000059), which kept that teacher on the free daily caps and out of the
admin school list. Self-signup closed (signup is invite-only), the
teacher tier and its caps are gone, and nothing creates an 'individual'
school anymore (prod had none). A school is a school: drops the
ck_schools_kind constraint and the column.

Downgrade restores the column as 'institutional' for every row.

**MERGE ORDER MATTERS.** The release before this one (#1153) stopped
mapping the column, so its container's SELECTs and INSERTs never name it.
Railway runs this migration at boot while that container still serves, so
this must not ship until #1153 is live in production (Railway's deploy of
its merge commit finished and /v1/health is healthy).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sk1000112"
down_revision: str | None = "ts1000111"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_schools_kind", "schools", type_="check")
    op.drop_column("schools", "kind")


def downgrade() -> None:
    op.add_column(
        "schools",
        sa.Column(
            "kind", sa.String(length=20), nullable=False, server_default="institutional",
        ),
    )
    op.create_check_constraint(
        "ck_schools_kind", "schools", "kind IN ('institutional', 'individual')",
    )
