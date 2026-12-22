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
   (`deidentified_at IS NULL`), to the NDPA 4.5 / NIST bar, so its text
   can be kept to test Veradic (`deidentify_llm_calls(for_evals=True)`):
   every link to a student, teacher, class or school goes (the person,
   their session, the submission, the school, the generation job and the
   ids in call_metadata), the names of everyone in the school (students
   and teachers) become "[name]", and so does any email address or phone
   number. For a call with no school, the names are the person's it's
   linked to. Nobody ever tries to re-identify a call.
1b. **Stored system prompts** (`llm_payloads`) that only de-identified
   calls use any more get the same scrub as the calls (they can carry a
   teacher's rubric notes, which can name a student or a class), and are
   kept, stamped so they're never scrubbed again
   (`deidentify_system_prompts`). A template with no names comes out
   byte-identical.
First, **delete text** for schools that opted in (`ai_log_retention_days`):
   their calls older than that many days lose their input and output
   text. It runs before step 1, which clears the school link, and step 1
   deletes an opted-in school's text too, so a window over 60 days ends
   at 60. The row and its cost figures stay for spend reporting.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.deidentify import deidentify_llm_calls, deidentify_system_prompts, still_linked
from api.core.llm_cost_rollup import day_start, roll_up_before
from api.models.assignment import Assignment, Submission
from api.models.course import Course, CourseTeacher
from api.models.llm_call import LLMCall
from api.models.llm_payload import LLMPayload
from api.models.school import School
from api.models.section_enrollment import SectionEnrollment
from api.models.session import Session
from api.models.user import User

DEIDENTIFY_AFTER = timedelta(days=60)


async def run_retention(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """One pass. Commits per school so a large backlog makes steady progress."""
    now = now or datetime.now(UTC)
    cutoff = day_start((now - DEIDENTIFY_AFTER).astimezone(UTC).date())
    counts = {
        "rolled_up": await roll_up_before(db, cutoff),
        "deidentified": 0, "text_deleted": 0, "prompts_deidentified": 0,
    }
    await db.commit()

    # Text deletion for schools that asked for it after N days. First,
    # while the calls still carry the school; a call reaching the
    # 60-day pass with its school opted in loses its text there too, so
    # the text never outlives the school link it would be found by.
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

    opted_ids = {school_id for school_id, _ in opted_in}
    pending = and_(LLMCall.created_at < cutoff, still_linked())

    # 1a. Calls that belong to a school: scrub everyone in its roster.
    school_ids = (await db.execute(
        select(LLMCall.school_id).where(pending, LLMCall.school_id.is_not(None)).distinct()
    )).scalars().all()
    for school_id in school_ids:
        courses = select(Course.id).where(Course.school_id == school_id)
        # Everyone the school's calls can mention: stamped with it, in or
        # teaching its courses, or with homework in them (who left).
        roster = (await db.execute(
            select(User.name, User.email).where(or_(
                User.school_id == school_id,
                User.id.in_(select(SectionEnrollment.student_id).where(SectionEnrollment.course_id.in_(courses))),
                User.id.in_(select(CourseTeacher.teacher_id).where(CourseTeacher.course_id.in_(courses))),
                User.id.in_(select(Submission.student_id).join(Assignment, Assignment.id == Submission.assignment_id)
                            .where(Assignment.course_id.in_(courses))),
            ))
        )).all()
        names = [value for row in roster for value in row]
        phrases = [*(await db.execute(select(Course.name).where(Course.school_id == school_id))).scalars(),
                   *(await db.execute(select(School.name).where(School.id == school_id))).scalars()]
        if school_id in opted_ids:
            await db.execute(
                update(LLMCall).where(pending, LLMCall.school_id == school_id)
                .values(input_text=None, output_text=None)
                .execution_options(synchronize_session=False)
            )
        # The prompts these calls sent, before the school link that finds them goes.
        prompts = list((await db.execute(
            select(LLMCall.system_prompt_id).where(
                pending, LLMCall.school_id == school_id, LLMCall.system_prompt_id.is_not(None)).distinct()
        )).scalars())
        counts["deidentified"] += await deidentify_llm_calls(
            db, and_(pending, LLMCall.school_id == school_id), names, for_evals=True, phrases=phrases,
        )
        counts["prompts_deidentified"] += await deidentify_system_prompts(
            db, LLMPayload.id.in_(prompts), names, phrases)
        await db.commit()

    # 1b. Calls with no school: scrub the student each is linked to.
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
            for_evals=True,
        )
    # 1c. Whatever is left names no student we know: clear their links, stamp it.
    counts["deidentified"] += await deidentify_llm_calls(db, unschooled, for_evals=True)
    # 1d. Prompts only unschooled de-identified calls use: emails and phones.
    counts["prompts_deidentified"] += await deidentify_system_prompts(db, LLMPayload.id.in_(
        select(LLMCall.system_prompt_id).where(LLMCall.created_at < cutoff, LLMCall.school_id.is_(None))))
    await db.commit()

    return counts

