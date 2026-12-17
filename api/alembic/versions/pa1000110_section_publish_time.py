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

Each row is settled by the publish/unpublish log around its stamp:

- A publish in the minute up to the stamp, with no unpublish after it,
  wrote the stamp itself (Publish's fan-out; its log time is its
  transaction start, a few ms before the stamps it writes): the row takes
  that publish's time.
- Otherwise the stamp is an attach time, and the first event after it
  decides (an unstamped row: the whole log). A publish is when the
  section went live, so the row takes its time; a section added between
  an unpublish and a republish lands on the republish. An unpublish means
  the assignment was already live (published before the log existed), so
  the row keeps its stamp.
- With no event after it, a row keeps its stamp when the assignment is
  published (nothing better to go on) and is cleared when it's a draft,
  as a draft's sections now are.

An unpublish just before an attach (the section picker only edits
drafts, so a teacher unpublishes, then adds a section seconds later)
says nothing about that row, so only a publish gets the minute's slack.
Downgrade is a no-op: the old stamps were the bug.
"""

from alembic import op

revision = "pa1000110"
down_revision = "ws1000109"
branch_labels = None
depends_on = None


_EVENT = """
    SELECT l.action, l.performed_at
    FROM activity_log l
    WHERE l.target_type = 'assignment'
      AND l.target_id = x.assignment_id
      AND l.action IN ('assignment.publish', 'assignment.unpublish')
"""


# Module-level so the test runs the same SQL on seeded rows.
UPGRADE_SQL = (
    f"""
    UPDATE assignment_sections s
    SET published_at = d.settled
    FROM (
        SELECT x.id,
               CASE
                   WHEN prior.action = 'assignment.publish' THEN prior.performed_at
                   WHEN nxt.action = 'assignment.publish' THEN nxt.performed_at
                   WHEN nxt.action = 'assignment.unpublish' THEN x.published_at
                   WHEN a.status = 'published' THEN x.published_at
                   ELSE NULL
               END AS settled
        FROM assignment_sections x
        JOIN assignments a ON a.id = x.assignment_id
        -- The last event in the minute up to the stamp: a publish there
        -- wrote the stamp; an unpublish there preceded the attach.
        LEFT JOIN LATERAL ({_EVENT}
              AND l.performed_at BETWEEN x.published_at - interval '1 minute'
                                     AND x.published_at
            ORDER BY l.performed_at DESC
            LIMIT 1
        ) prior ON true
        -- The first event after the stamp (an unstamped row: the first).
        LEFT JOIN LATERAL ({_EVENT}
              AND (x.published_at IS NULL OR l.performed_at > x.published_at)
            ORDER BY l.performed_at
            LIMIT 1
        ) nxt ON true
    ) AS d
    WHERE s.id = d.id
      AND s.published_at IS DISTINCT FROM d.settled
    """,
)


def upgrade() -> None:
    for sql in UPGRADE_SQL:
        op.execute(sql)


def downgrade() -> None:
    pass
