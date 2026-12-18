"""Daily retention pass over the internal AI call log (`llm_calls`).

Only the log is touched. Submissions, grades, teacher comments, tutoring
chats and anything else a teacher or student sees are never read or
changed here: those are deleted only when an account or a school is
deleted (api/core/deidentify.py). The one product feature that reads the
log, the daily usage limits in api/core/entitlements.py, counts today's
calls only, so nothing older than 60 days affects it.

Three steps, all idempotent, run by POST /v1/internal/privacy/retention.
"Older than 60 days" means made before the UTC day 60 days ago, so the
rollup and the strip cover the same whole days.

0. **Roll up** those days' cost into `llm_cost_daily` (per school,
   teacher, call type and model; no student), so the admin cost charts
   keep their history once the links are gone (api/core/llm_cost_rollup.py).
   It commits before step 1 runs.
1. **De-identify** every call older than 60 days that isn't yet
   (`deidentified_at IS NULL`): clear every link that leads to a student
   (the student, their session, the submission) and replace students'
   names with "[name]". A teacher's or admin's own link stays, so their
   calls still count for them. For a call that belongs to a school, the
   names are every student in that school's roster, so a teacher's call
   that mentions a student is covered too. For a call with no school, it's
   the student the call is linked to.
2. **Delete text** for schools that opted in (`ai_log_retention_days`):
   their calls older than that many days lose their input and output
   text. The row and its cost figures stay for spend reporting.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.deidentify import deidentify_llm_calls
from api.core.llm_cost_rollup import day_start, roll_up_before
from api.models.assignment import Submission
from api.models.llm_call import LLMCall
from api.models.school import School
from api.models.session import Session
from api.models.user import User

DEIDENTIFY_AFTER = timedelta(days=60)


async def run_retention(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """One pass. Commits per school so a large backlog makes steady progress."""
    now = now or datetime.now(UTC)
    cutoff = day_start((now - DEIDENTIFY_AFTER).astimezone(UTC).date())
    counts = {"rolled_up": await roll_up_before(db, cutoff), "deidentified": 0, "text_deleted": 0}
    await db.commit()

    pending = and_(LLMCall.created_at < cutoff, LLMCall.deidentified_at.is_(None))

    # 1a. Calls that belong to a school: scrub every student in its roster.
    school_ids = (await db.execute(
        select(LLMCall.school_id).where(pending, LLMCall.school_id.is_not(None)).distinct()
    )).scalars().all()
    for school_id in school_ids:
        roster = (await db.execute(
            select(User.name, User.email)
            .where(User.school_id == school_id, User.role == "student")
        )).all()
        names = [value for row in roster for value in row]
        counts["deidentified"] += await deidentify_llm_calls(
            db, and_(pending, LLMCall.school_id == school_id), names, students_only=True,
        )
        await db.commit()

    # 1b. Calls with no school: scrub the student each is linked to.
    unschooled = and_(pending, LLMCall.school_id.is_(None))
    people = (await db.execute(
        select(User).where(User.role == "student", or_(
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
            students_only=True,
        )
    # 1c. Whatever is left names no student we know: clear their links, stamp it.
    counts["deidentified"] += await deidentify_llm_calls(db, unschooled, students_only=True)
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
