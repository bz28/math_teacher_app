"""AI call log retention: de-identification stamp, per-school deletion setting, daily cost rollup

Revision ID: dr1000109
Revises: sk1000112
Create Date: 2026-11-29 00:00:00.000000

Three nullable columns, and no backfill, because null is the true value for
every existing row:

* `llm_calls.deidentified_at`: no call has been de-identified yet. The
  daily retention job (api/core/ai_log_retention.py) stamps calls once it
  has cut the students out of them, so a null here is exactly "still to
  do". On the first run it works through the existing backlog of calls
  older than 60 days.
* `llm_payloads.deidentified_at`: no stored system prompt has been
  scrubbed yet. The same job scrubs one (names, emails, phones) and stamps
  it once only de-identified calls use it, and keeps it.
* `schools.ai_log_retention_days`: an opt-in setting no school has asked
  for yet. Null means "keep the log, de-identified".

And two new tables, empty here. `llm_payload_sources` is scratch for the
same job: where a stored prompt's calls came from, kept only until the
prompt is scrubbed. `llm_cost_daily`: the same job fills it
for every day before it strips that day's calls, so the admin cost charts
keep their history past 60 days. It has no student column.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "dr1000109"
down_revision = "sk1000112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("deidentified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("llm_payloads", sa.Column("deidentified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("schools", sa.Column("ai_log_retention_days", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_schools_ai_log_retention_days_positive",
        "schools",
        "ai_log_retention_days IS NULL OR ai_log_retention_days >= 1",
    )
    op.create_table(
        "llm_cost_daily",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("school_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("schools.id", ondelete="SET NULL"), nullable=True),
        sa.Column("teacher_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("homework_teacher_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("function", sa.String(50), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("preview", sa.Boolean(), nullable=False),
        sa.Column("call_count", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cache_read_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cache_write_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=False),
    )
    op.create_table(
        "llm_payload_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("payload_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("llm_payloads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("school_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index("ix_llm_payload_sources_payload_id", "llm_payload_sources", ["payload_id"])
    op.create_index("ix_llm_cost_daily_day", "llm_cost_daily", ["day"])
    op.create_index("ix_llm_cost_daily_school_id", "llm_cost_daily", ["school_id"])
    op.create_index("ix_llm_cost_daily_teacher_id", "llm_cost_daily", ["teacher_id"])
    op.create_index("ix_llm_cost_daily_homework_teacher_id", "llm_cost_daily", ["homework_teacher_id"])


def downgrade() -> None:
    op.drop_table("llm_payload_sources")
    op.drop_table("llm_cost_daily")
    op.drop_constraint("ck_schools_ai_log_retention_days_positive", "schools", type_="check")
    op.drop_column("schools", "ai_log_retention_days")
    op.drop_column("llm_payloads", "deidentified_at")
    op.drop_column("llm_calls", "deidentified_at")
