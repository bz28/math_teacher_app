"""self-serve teacher signup: schools.trial_ends_at + teacher_signups

Revision ID: ts1000108
Revises: dt1000107
Create Date: 2026-12-04 00:00:00.000000

Teachers can sign up on the website again, without a school contract,
on a free trial (api/core/teacher_trial.py).

- `schools.trial_ends_at`: when a self-serve teacher's personal school's
  trial ends. Backfill: none needed, and deliberately so. NULL means
  "no trial clock", which is the truth for every existing row:
  institutional schools are paying partners, and the only individual
  schools are pre-beta indie classrooms (none remain in production since
  the 2026-11 cleanup), which signed up before trials existed. Putting a
  clock on them now would lock out a teacher who was promised no limit.
  A CHECK keeps the clock on individual schools only.
- `teacher_signups`: signups waiting on their email confirmation. New
  table, so nothing to backfill.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "ts1000108"
down_revision = "dt1000107"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "schools",
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_schools_trial_only_individual",
        "schools",
        "trial_ends_at IS NULL OR kind = 'individual'",
    )

    op.create_table(
        "teacher_signups",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("school_name", sa.String(200), nullable=True),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.func.now(), nullable=False,
        ),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "ix_teacher_signups_email", "teacher_signups", ["email"], unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_teacher_signups_email", table_name="teacher_signups")
    op.drop_table("teacher_signups")
    op.drop_constraint("ck_schools_trial_only_individual", "schools", type_="check")
    op.drop_column("schools", "trial_ends_at")
