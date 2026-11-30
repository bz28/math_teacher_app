"""Daily retention pass over the internal AI call log (`llm_calls`).

Only the log is touched. Submissions, grades, teacher comments, tutoring
chats and anything else a teacher or student sees are never read or
changed here: those are deleted only when an account or a school is
deleted (api/core/deidentify.py). The one product feature that reads the
log, the daily usage limits in api/core/entitlements.py, counts today's
calls only, so nothing older than 60 days affects it.

Two steps, both idempotent, run by POST /v1/internal/privacy/retention:

1. **De-identify** every call older than 60 days that isn't yet
   (`deidentified_at IS NULL`): clear the user, session and submission
   links and replace known names with "[name]". For a call that belongs to
   a school, "known names" means everyone in that school's roster, so a
   teacher's call that mentions a student is covered too. For a call with
   no school, it's the person the call is linked to.
2. **Delete text** for schools that opted in (`ai_log_retention_days`):
   their calls older than that many days lose their input and output
   text. The row and its cost figures stay for spend reporting.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.deidentify import deidentify_llm_calls
from api.models.assignment import Submission
from api.models.llm_call import LLMCall
from api.models.school import School
from api.models.session import Session
from api.models.user import User

DEIDENTIFY_AFTER = timedelta(days=60)


async def run_retention(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """One pass. Commits per school so a large backlog makes steady progress."""
    now = now or datetime.now(UTC)
    pending = and_(
        LLMCall.created_at < now - DEIDENTIFY_AFTER,
        LLMCall.deidentified_at.is_(None),
    )
    counts = {"deidentified": 0, "text_deleted": 0}

    # 1a. Calls that belong to a school: scrub that school's whole roster.
    school_ids = (await db.execute(
        select(LLMCall.school_id).where(pending, LLMCall.school_id.is_not(None)).distinct()
    )).scalars().all()
    for school_id in school_ids:
        roster = (await db.execute(
            select(User.name, User.email).where(User.school_id == school_id)
        )).all()
        names = [value for row in roster for value in row]
        counts["deidentified"] += await deidentify_llm_calls(
            db, and_(pending, LLMCall.school_id == school_id), names,
        )
        await db.commit()

    # 1b. Calls with no school: scrub the person each is linked to.
    unschooled = and_(pending, LLMCall.school_id.is_(None))
    people = (await db.execute(
        select(User).where(or_(
            User.id.in_(select(LLMCall.user_id).where(unschooled)),
            User.id.in_(select(Session.user_id).where(
                Session.id.in_(select(LLMCall.session_id).where(unschooled)))),
            User.id.in_(select(Submission.student_id).where(
                Submission.id.in_(select(LLMCall.submission_id).where(unschooled)))),
        ))
    )).scalars().all()
    for person in people:
        counts["deidentified"] += await deidentify_llm_calls(
            db,
            and_(unschooled, or_(
                LLMCall.user_id == person.id,
                LLMCall.session_id.in_(select(Session.id).where(Session.user_id == person.id)),
                LLMCall.submission_id.in_(select(Submission.id).where(Submission.student_id == person.id)),
            )),
            names=[person.name, person.email],
        )
    # 1c. Whatever is left links to no one we can name: clear links, stamp it.
    counts["deidentified"] += await deidentify_llm_calls(db, unschooled)
    await db.commit()

    # 2. Schools that asked for their log text to be deleted after N days.
    opted_in = (await db.execute(
        select(School.id, School.ai_log_retention_days).where(School.ai_log_retention_days.is_not(None))
    )).all()
    for school_id, days in opted_in:
        result = await db.execute(
            update(LLMCall)
            .where(
                LLMCall.school_id == school_id,
                LLMCall.created_at < now - timedelta(days=days),
                or_(LLMCall.input_text.is_not(None), LLMCall.output_text.is_not(None)),
            )
            .values(input_text=None, output_text=None)
            .execution_options(synchronize_session=False)
        )
        counts["text_deleted"] += int(result.rowcount or 0)  # type: ignore[attr-defined]
        await db.commit()

    return counts
