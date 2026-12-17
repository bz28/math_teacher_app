"""`student_next_step` for many submissions at once.

The rule itself lives in `integrity_pipeline.student_next_step`; this is
the batched read around it, shared by the student's homework surfaces and
the confirm-reading reminders (`api/core/confirm_reminders.py`), so both
agree on who still has a step left.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from api.core.integrity_pipeline import NextStep, student_next_step
from api.models.assignment import Assignment, Submission, SubmissionGrade
from api.models.integrity_check import IntegrityCheckSubmission


async def next_steps_for(
    db: AsyncSession, submission_ids: list[uuid.UUID],
) -> dict[uuid.UUID, NextStep | None]:
    """`student_next_step` for each of a student's submissions, in three
    queries whatever the count, against the homework's toggles as they
    are now. Loads only the columns the rule reads —
    a submission row also carries every page's image."""
    if not submission_ids:
        return {}
    rows = (await db.execute(
        select(
            Submission,
            Assignment.integrity_check_enabled,
            Assignment.ai_grading_enabled,
        )
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .options(load_only(
            Submission.id,
            Submission.extraction,
            Submission.extraction_confirmed_at,
            Submission.extraction_flagged_at,
        ))
        .where(Submission.id.in_(submission_ids))
    )).all()
    checks = {
        c.submission_id: c for c in (await db.execute(
            select(IntegrityCheckSubmission)
            .where(IntegrityCheckSubmission.submission_id.in_(submission_ids))
        )).scalars().all()
    }
    # "Published" the way every student surface means it: the stamp AND
    # the snapshot (see get_dashboard).
    published = set((await db.execute(
        select(SubmissionGrade.submission_id).where(
            SubmissionGrade.submission_id.in_(submission_ids),
            SubmissionGrade.grade_published_at.is_not(None),
            SubmissionGrade.published_final_score.is_not(None),
        )
    )).scalars().all())
    now = datetime.now(UTC)
    return {
        sub.id: student_next_step(
            sub, checks.get(sub.id),
            grade_published=sub.id in published,
            integrity_enabled=integrity_on,
            ai_grading_enabled=ai_grading_on,
            now=now,
        )
        for sub, integrity_on, ai_grading_on in rows
    }
