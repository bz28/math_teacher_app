"""erase what accounts deleted before erase_user_content left behind

Revision ID: dm1000109
Revises: dl1000108
Create Date: 2026-11-29 00:00:00.000000

Before PR 3 of the privacy stack, deleting an account set the person's
links to NULL on rows that only `SET NULL`, instead of removing what
they held, so their chats and words outlived the account. This finishes
those deletions:

  1. AI calls tied to an orphaned session lose their text and links and
     are stamped de-identified. The rows (model, tokens, cost) stay for
     spend reporting. A session's `user_id` is NULL only when its account
     was deleted: every session is created for a signed-in user, and
     nothing else clears it.
  2. AI calls whose person was deleted, the same way. Such a call has a
     school but no user and isn't de-identified: the school is looked up
     from the user when the call is logged (api/core/llm_logging.py), so a
     call with a school had a user, and only an account delete clears it
     without stamping `deidentified_at`.
  3. AI calls on a submission that was deleted (a submission-pipeline call
     with no submission, from when the pipeline stamped it) lose their
     text, which is the student's work. Their user link stays; when that
     is a living student, the daily job de-identifies the call at 60
     days. This also catches homework a teacher deleted, whose work is
     just as gone.
  4. Teacher problem reports keep a snapshot of names. Where the student
     or the teacher was deleted (the link is NULL but the name is still
     there), the name goes. The report stays.
  5. The orphaned sessions are deleted. Their `work_submissions` rows go
     with them (ON DELETE CASCADE).

A call with no user and no school (a system task, or a deleted account
that had no school) is left alone: nothing tells the two apart. The daily
job de-identifies it at 60 days.

This permanently deletes data and cannot be undone, so `downgrade` does
nothing. It's a separate PR so it can be merged deliberately.
"""

from alembic import op

revision = "dm1000109"
down_revision = "dl1000108"
branch_labels = None
depends_on = None

_SCRUB = """
UPDATE llm_calls
SET input_text = NULL, output_text = NULL,
    user_id = NULL, session_id = NULL, submission_id = NULL,
    deidentified_at = now()
WHERE {where}
"""

# The submission-pipeline functions and the first call that carried its
# submission_id: api/core/llm_attribution.py (SUBMISSION_FUNCTIONS,
# SUBMISSION_STAMPED_SINCE), copied so the migration doesn't move with it.
_SUBMISSION_FUNCTIONS = (
    "'ai_grading', 'drawing_check', 'graph_feedback', 'integrity_extract', "
    "'integrity_agent', 'integrity_answer_equivalence', 'integrity_diagnose_wrong'"
)
_SUBMISSION_STAMPED_SINCE = "'2026-09-06 15:22:00+00'"

STEPS = [
    # 1. Calls on an orphaned session.
    _SCRUB.format(where="session_id IN (SELECT id FROM sessions WHERE user_id IS NULL)"),
    # 2. Calls whose person was deleted.
    _SCRUB.format(where="user_id IS NULL AND school_id IS NOT NULL AND deidentified_at IS NULL"),
    # 3. Calls on a deleted submission: the work goes, the user link stays.
    f"""
    UPDATE llm_calls SET input_text = NULL, output_text = NULL
    WHERE submission_id IS NULL
      AND function IN ({_SUBMISSION_FUNCTIONS})
      AND created_at >= {_SUBMISSION_STAMPED_SINCE}
      AND (input_text IS NOT NULL OR output_text IS NOT NULL)
    """,
    # 4. Names left in teacher reports' snapshots.
    "UPDATE teacher_reports SET student_name = NULL WHERE student_id IS NULL AND student_name IS NOT NULL",
    """
    UPDATE teacher_reports SET teacher_name = NULL, teacher_email = NULL
    WHERE teacher_id IS NULL AND (teacher_name IS NOT NULL OR teacher_email IS NOT NULL)
    """,
    # 5. The orphaned sessions.
    "DELETE FROM sessions WHERE user_id IS NULL",
]


def upgrade() -> None:
    for step in STEPS:
        op.execute(step)


def downgrade() -> None:
    # Deleted data can't be restored.
    pass
