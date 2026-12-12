"""teacher_reports.workshop_snapshot

Revision ID: ws1000109
Revises: fx1000108
Create Date: 2026-12-12 00:00:00.000000

A report filed from the Workshop now keeps a copy of the question and its
AI chat as they were when the teacher filed it.

No backfill, on purpose: the snapshot is what the teacher was looking at
*when she reported*, and that moment can't be reconstructed. Every
existing report is either about a submission (no Workshop involved, so
null is the true value) or a sidebar report with no bank item attached
(the one Workshop report in prod, 640d70c9, arrived with problem_id
NULL — nothing in the row says which question it was about). Filling it
from today's question and chat would present later edits as the
evidence, which is worse than an honest null.
"""

import sqlalchemy as sa
from alembic import op

revision = "ws1000109"
down_revision = "fx1000108"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("teacher_reports", sa.Column("workshop_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("teacher_reports", "workshop_snapshot")
