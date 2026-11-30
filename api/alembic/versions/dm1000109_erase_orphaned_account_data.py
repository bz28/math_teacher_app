"""erase what accounts deleted before erase_user_content left behind

Revision ID: dm1000109
Revises: dl1000108
Create Date: 2026-11-29 00:00:00.000000

Before PR 3 of the privacy stack, deleting an account set `user_id` to
NULL on the person's tutoring sessions and AI calls instead of removing
them, so their chats and words outlived the account. This finishes those
deletions:

  1. AI calls tied to an orphaned session lose their text and links and
     are stamped de-identified. The rows (model, tokens, cost) stay for
     spend reporting.
  2. The orphaned sessions are deleted. Their `work_submissions` rows go
     with them (ON DELETE CASCADE).

A session's `user_id` is NULL only when its account was deleted: every
session is created for a signed-in user, and nothing else clears it.

This permanently deletes data and cannot be undone, so `downgrade` does
nothing. It's a separate PR so it can be merged deliberately.
"""

from alembic import op

revision = "dm1000109"
down_revision = "dl1000108"
branch_labels = None
depends_on = None

SCRUB_CALLS_SQL = """
UPDATE llm_calls
SET input_text = NULL, output_text = NULL,
    user_id = NULL, session_id = NULL, submission_id = NULL,
    deidentified_at = now()
WHERE session_id IN (SELECT id FROM sessions WHERE user_id IS NULL)
"""

DELETE_SESSIONS_SQL = "DELETE FROM sessions WHERE user_id IS NULL"


def upgrade() -> None:
    op.execute(SCRUB_CALLS_SQL)
    op.execute(DELETE_SESSIONS_SQL)


def downgrade() -> None:
    # Deleted data can't be restored.
    pass
