"""AI call log retention: de-identification stamp + per-school deletion setting

Revision ID: dk1000107
Revises: dj1000106
Create Date: 2026-11-29 00:00:00.000000

Two nullable columns, and no backfill, because null is the true value for
every existing row:

* `llm_calls.deidentified_at`: no call has been de-identified yet. The
  daily retention job (api/core/ai_log_retention.py) stamps calls once it
  has cut them loose from the people in them, so a null here is exactly
  "still to do". On the first run it works through the existing backlog
  of calls older than 60 days.
* `schools.ai_log_retention_days`: an opt-in setting no school has asked
  for yet. Null means "keep the log, de-identified".
"""

import sqlalchemy as sa
from alembic import op

revision = "dk1000107"
down_revision = "dj1000106"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("deidentified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("schools", sa.Column("ai_log_retention_days", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_schools_ai_log_retention_days_positive",
        "schools",
        "ai_log_retention_days IS NULL OR ai_log_retention_days >= 1",
    )


def downgrade() -> None:
    op.drop_constraint("ck_schools_ai_log_retention_days_positive", "schools", type_="check")
    op.drop_column("schools", "ai_log_retention_days")
    op.drop_column("llm_calls", "deidentified_at")
