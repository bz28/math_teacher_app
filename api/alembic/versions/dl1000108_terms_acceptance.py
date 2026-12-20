"""record which Terms/Privacy Policy version each user agreed to, and when; student deletion requests

Revision ID: dl1000108
Revises: dr1000109
Create Date: 2026-11-29 00:00:00.000000

No backfill, on purpose. Before this, signup showed a passive "by
signing up you agree" line and recorded nothing, so no existing user has
a recorded agreement to any version. Null is the truth for every row,
and it means exactly what the app needs: show the one-time agreement
screen at the next sign-in (api/core/terms.py).

`users.deletion_requested_at` is also null for every row: no student
could ask for deletion before this. It's when a school's student asked
for their account to be deleted, for one of their teachers to approve.

`users.school_authorized_at` is null for every row too, and that's true:
no teacher has been asked yet. It's when a teacher confirmed their school
authorized them to use Veradic with students (COPPA's school-consent
basis), which a class needs before its first student joins. Classes that
already have students aren't held up by it.
"""

import sqlalchemy as sa
from alembic import op

revision = "dl1000108"
down_revision = "dr1000109"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("terms_version", sa.String(length=20), nullable=True))
    op.add_column("users", sa.Column("terms_accepted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("school_authorized_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "school_authorized_at")
    op.drop_column("users", "deletion_requested_at")
    op.drop_column("users", "terms_accepted_at")
    op.drop_column("users", "terms_version")
