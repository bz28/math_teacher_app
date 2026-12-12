"""practice_activity rows belong to a run

Revision ID: pr1000110
Revises: fx1000108
Create Date: 2026-12-12 00:00:00.000000

Practice used to record a run's rows in one POST when the student
reached the summary, so a student who quit halfway left no trace and
drop-off was invisible. The runner now records each problem as it is
answered. `run_id` groups a run's rows and, with the unique key below,
makes a re-sent row a no-op instead of a second count.

Backfill (prod shapes checked read-only before writing this):
- practice rows were inserted one batch per finished run, so every row
  of a run shares (student, set, mode, created_at): 15 runs of 12–21
  rows, no duplicate problem inside a run. Each such group gets one id.
- learn rows were always posted one problem at a time (157 rows, each
  its own created_at): each gets its own id.
Grouping by (student_id, practice_assignment_id, mode, created_at)
covers both: a learn group is a single row.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "pr1000110"
down_revision = "fx1000108"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("practice_activity", sa.Column("run_id", UUID(as_uuid=True), nullable=True))
    op.execute(
        """
        UPDATE practice_activity pa
        SET run_id = g.run_id
        FROM (
            SELECT student_id, practice_assignment_id, mode, created_at,
                   gen_random_uuid() AS run_id
            FROM practice_activity
            GROUP BY student_id, practice_assignment_id, mode, created_at
        ) g
        WHERE pa.student_id = g.student_id
          AND pa.practice_assignment_id = g.practice_assignment_id
          AND pa.mode = g.mode
          AND pa.created_at = g.created_at
        """
    )
    op.alter_column("practice_activity", "run_id", nullable=False)
    # The funnel reads practice.start / practice.finish from the activity
    # log. Before this release a practice run left rows ONLY when it
    # finished, so every historical practice run is a started-and-finished
    # run: log both, at the time its rows were written, so the funnel is
    # right for history too. Learn rows were per problem with no run, so
    # they get no events (they still count as "started" via their rows).
    # `practice.open` can't be reconstructed; opens count from here on.
    op.execute(
        """
        INSERT INTO activity_log
            (id, actor_user_id, actor_role, school_id, action, target_type,
             target_id, action_metadata, ip_address, performed_at)
        SELECT gen_random_uuid(), r.student_id, 'student', c.school_id, ev.action,
               'assignment', r.practice_assignment_id,
               jsonb_build_object(
                   'mode', 'practice',
                   'run_id', r.run_id::text,
                   'problem_count', r.n,
                   'section_id', r.section_id::text,
                   'is_preview', COALESCE(u.is_preview, false),
                   'backfilled', true
               ),
               NULL, r.at
        FROM (
            SELECT student_id, practice_assignment_id, run_id,
                   min(section_id::text)::uuid AS section_id,
                   count(*) AS n, min(created_at) AS at
            FROM practice_activity
            WHERE mode = 'practice'
            GROUP BY student_id, practice_assignment_id, run_id
        ) r
        JOIN assignments a ON a.id = r.practice_assignment_id
        JOIN courses c ON c.id = a.course_id
        LEFT JOIN users u ON u.id = r.student_id
        CROSS JOIN (VALUES ('practice.start'), ('practice.finish')) AS ev(action)
        """
    )
    op.create_unique_constraint(
        "uq_practice_activity_run_problem",
        "practice_activity",
        ["student_id", "run_id", "bank_item_id", "mode"],
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM activity_log WHERE action IN ('practice.start', 'practice.finish') "
        "AND action_metadata->>'backfilled' = 'true'"
    )
    op.drop_constraint("uq_practice_activity_run_problem", "practice_activity", type_="unique")
    op.drop_column("practice_activity", "run_id")
