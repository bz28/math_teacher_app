"""no AI call metadata is SQL NULL, never the jsonb literal null; llm_cost_daily ids from the database

Revision ID: dn1000110
Revises: dm1000109
Create Date: 2026-12-28 00:00:00.000000

1. `llm_calls.call_metadata` held the jsonb literal `null` wherever a call
   was logged with no metadata (an explicit None on a JSONB column without
   none_as_null stores JSON null). jsonb operators raise on it: the 60-day
   retention pass's `call_metadata - keys` failed with "cannot delete from
   scalar" and the pass answered 500. The model now stores SQL NULL
   (`JSONB(none_as_null=True)`); this makes every existing row agree. No
   information is lost: both mean "no metadata".
2. `llm_cost_daily.id` gets the database default `gen_random_uuid()`, and
   the model drops its Python-side one, which an INSERT ... SELECT would
   render as one value for every row.
"""

import sqlalchemy as sa
from alembic import op

revision = "dn1000110"
down_revision = "dm1000109"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE llm_calls SET call_metadata = NULL WHERE jsonb_typeof(call_metadata) = 'null'")
    op.alter_column("llm_cost_daily", "id", server_default=sa.text("gen_random_uuid()"))


def downgrade() -> None:
    # SQL NULL and jsonb null mean the same thing; there's nothing to restore.
    op.alter_column("llm_cost_daily", "id", server_default=None)
