"""assignment_sections.published_at is when the section got the assignment

Revision ID: pa1000110
Revises: ws1000109
Create Date: 2026-12-12 00:00:00.000000

Sections attached while the teacher was still drafting (the section
picker, a duplicate, clone-to-practice) were stamped at attach time, and
Publish only stamped the sections it fanned out itself. So most rows
said "published" days before students could see anything: in prod a
practice set drafted Oct 18 and published Oct 21 read Oct 18. The app
now leaves a draft's sections unstamped and stamps them on Publish; this
puts the stored rows on the same footing.

Each row looks at its assignment's publish/unpublish log from the row's
stamp on (an unstamped row: the whole log), with a minute's slack because
a publish's log time is its transaction start, a few ms before the
stamps it writes. If the first of those is a publish, that's when the
section went live and the row takes its time. A section added between
an unpublish and a republish was stamped when it was added, so it lands
on the republish. If the first is an unpublish, the assignment was
already live (published before the log existed), so the row keeps its
stamp. A row with no log after its stamp keeps it when the assignment
is published (nothing better to go on) and is cleared when it's a
draft, as a draft's sections now are. Downgrade is a no-op: the old
stamps were the bug.
"""

from alembic import op

revision = "pa1000110"
down_revision = "ws1000109"
branch_labels = None
depends_on = None


_FIRST_EVENT = """
    SELECT DISTINCT ON (x.id) x.id, l.action, l.performed_at
    FROM assignment_sections x
    JOIN activity_log l
      ON l.target_id = x.assignment_id
     AND l.action IN ('assignment.publish', 'assignment.unpublish')
     AND (x.published_at IS NULL
          OR l.performed_at >= x.published_at - interval '1 minute')
    ORDER BY x.id, l.performed_at
"""


# Run in order; module-level so the test runs the same SQL on seeded rows.
UPGRADE_SQL = (
    f"""
    UPDATE assignment_sections s
    SET published_at = e.performed_at
    FROM ({_FIRST_EVENT}) AS e
    WHERE s.id = e.id
      AND e.action = 'assignment.publish'
      AND s.published_at IS DISTINCT FROM e.performed_at
    """,
    # Drafts with no publish or unpublish after their stamp: attached
    # while drafting, never live.
    f"""
    UPDATE assignment_sections s
    SET published_at = NULL
    FROM assignments a
    WHERE a.id = s.assignment_id
      AND a.status <> 'published'
      AND s.published_at IS NOT NULL
      AND s.id NOT IN (SELECT id FROM ({_FIRST_EVENT}) AS e)
    """,
)


def upgrade() -> None:
    for sql in UPGRADE_SQL:
        op.execute(sql)


def downgrade() -> None:
    pass
