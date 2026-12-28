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

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, delete, exists, insert, literal, or_, select, update
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.deidentify import (
    deidentify_llm_calls,
    deidentify_system_prompts,
    eval_patterns,
    live_prompts,
    scrub_llm_call_text,
    still_linked,
)
from api.core.llm_cost_rollup import day_start, roll_up_before
from api.models.assignment import Assignment, Submission
from api.models.course import Course, CourseTeacher
from api.models.llm_call import LLMCall
from api.models.llm_payload import LLMPayload, LLMPayloadSource
from api.models.school import School
from api.models.section_enrollment import SectionEnrollment
from api.models.session import Session
from api.models.user import User

DEIDENTIFY_AFTER = timedelta(days=60)

logger = logging.getLogger(__name__)


async def run_retention(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """One pass. Commits per school, per person with no school, and per
    stored prompt, so a large backlog makes steady progress. One that fails
    is rolled back, logged and counted (`schools_failed`,
    `unschooled_failed`, `prompts_failed`; the endpoint then answers 500)
    while the rest go on, and the next pass takes it up again: its calls
    stay pending, so their prompts stay live and untouched."""
    now = now or datetime.now(UTC)
    cutoff = day_start((now - DEIDENTIFY_AFTER).astimezone(UTC).date())
    counts = {
        "rolled_up": await roll_up_before(db, cutoff),
        "deidentified": 0, "text_deleted": 0, "prompts_deidentified": 0,
        "schools_failed": 0, "unschooled_failed": 0, "prompts_failed": 0,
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

    rosters = _Rosters(db)

    # 1a. Calls that belong to a school: scrub everyone in its roster.
    school_ids = (await db.execute(
        select(LLMCall.school_id).where(pending, LLMCall.school_id.is_not(None)).distinct()
    )).scalars().all()
    for school_id in school_ids:
        assert school_id is not None
        this_school = and_(pending, LLMCall.school_id == school_id)
        done = await _own_transaction(db, "school", school_id, lambda: _deidentify_school(
            db, rosters, school_id, this_school, opted_in=school_id in opted_ids))
        if done is None:
            counts["schools_failed"] += 1
        else:
            counts["deidentified"] += done

    # 1b. Calls with no school: scrub from each the names of every person it
    # is linked to (a teacher's call on a student's submission names both),
    # without clearing links yet, so the next person's calls are still found.
    unschooled = and_(pending, LLMCall.school_id.is_(None))
    people = (await db.execute(
        select(User.id, User.name, User.email).where(or_(
            User.id.in_(select(LLMCall.user_id).where(unschooled)),
            User.id.in_(select(Session.user_id).where(
                Session.id.in_(select(LLMCall.session_id).where(unschooled)))),
            User.id.in_(select(Submission.student_id).where(
                Submission.id.in_(select(LLMCall.submission_id).where(unschooled)))),
        ))
    )).all()
    failed: list[uuid.UUID] = []
    for person_id, name, email in people:
        theirs = and_(unschooled, _linked_to([person_id]))
        if await _own_transaction(db, "person", person_id,
                                  lambda: _scrub_person(db, theirs, person_id, [name, email])) is None:
            failed.append(person_id)
    counts["unschooled_failed"] = len(failed)
    # 1c. Then clear every no-school call's links and stamp it, but not a
    # failed person's: their name is still in the text, so the next pass.
    rest = and_(unschooled, ~LLMCall.id.in_(select(LLMCall.id).where(_linked_to(failed)))) if failed else unschooled
    done = await _own_transaction(db, "no-school calls", None, lambda: _stamp_unschooled(db, rest))
    if done is None:
        counts["unschooled_failed"] += 1
    else:
        counts["deidentified"] += done

    # 1d. Stored system prompts only de-identified calls use any more: the
    # same scrub, with every roster any of their calls came from (a prompt
    # can be shared by two schools, or by a school's call and a call whose
    # student had no school stamp), then kept and stamped.
    counts["prompts_deidentified"], counts["prompts_failed"] = await _deidentify_prompts(db, rosters, cutoff)
    await db.commit()

    return counts


async def _own_transaction(
    db: AsyncSession, what: str, key: uuid.UUID | None, work: Callable[[], Awaitable[int]],
) -> int | None:
    """Run one unit of the pass and commit it; on failure roll back just it,
    log it and return None, so the rest of the pass goes on. Logged by the
    error's type only: a database error's text carries the statement's
    parameters, which here are the roster's names."""
    try:
        done = await work()
        await db.commit()
        return done
    except Exception as exc:
        await db.rollback()
        logger.error("AI log retention failed for %s %s (%s); the next pass retries it",
                     what, key or "", type(exc).__name__)
        return None


def _linked_to(people: list[uuid.UUID]) -> ColumnElement[bool]:
    return or_(
        LLMCall.user_id.in_(people),
        LLMCall.session_id.in_(select(Session.id).where(Session.user_id.in_(people))),
        LLMCall.submission_id.in_(select(Submission.id).where(Submission.student_id.in_(people))),
    )


async def _scrub_person(
    db: AsyncSession, theirs: ColumnElement[bool], person_id: uuid.UUID, names: list[str | None],
) -> int:
    await _note_prompt_sources(db, theirs, user_id=person_id)
    await scrub_llm_call_text(db, theirs, eval_patterns(names))
    return 0


async def _stamp_unschooled(db: AsyncSession, calls: ColumnElement[bool]) -> int:
    await _note_prompt_sources(db, calls)
    return await deidentify_llm_calls(db, calls, for_evals=True)


async def _deidentify_school(
    db: AsyncSession, rosters: _Rosters, school_id: uuid.UUID, this_school: ColumnElement[bool],
    *, opted_in: bool,
) -> int:
    """Step 1a for one school: scrub everyone in its roster."""
    names, phrases = await rosters.school(school_id)
    if opted_in:
        await db.execute(
            update(LLMCall).where(this_school)
            .values(input_text=None, output_text=None)
            .execution_options(synchronize_session=False)
        )
    await _note_prompt_sources(db, this_school, school_id=school_id)
    return await deidentify_llm_calls(db, this_school, names, for_evals=True, phrases=phrases)


class _Rosters:
    """Names and phrases to scrub per school and per person, read once a pass."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._schools: dict[uuid.UUID, tuple[list[str | None], list[str]]] = {}

    async def school(self, school_id: uuid.UUID) -> tuple[list[str | None], list[str]]:
        if school_id not in self._schools:
            db = self.db
            courses = select(Course.id).where(Course.school_id == school_id)
            # Everyone the school's calls can mention: stamped with it, in or
            # teaching its courses, or with homework in them (who left).
            roster = (await db.execute(
                select(User.name, User.email).where(or_(
                    User.school_id == school_id,
                    User.id.in_(select(SectionEnrollment.student_id).where(SectionEnrollment.course_id.in_(courses))),
                    User.id.in_(select(CourseTeacher.teacher_id).where(CourseTeacher.course_id.in_(courses))),
                    User.id.in_(select(Submission.student_id)
                                .join(Assignment, Assignment.id == Submission.assignment_id)
                                .where(Assignment.course_id.in_(courses))),
                ))
            )).all()
            phrases = [*(await db.execute(select(Course.name).where(Course.school_id == school_id))).scalars(),
                       *(await db.execute(select(School.name).where(School.id == school_id))).scalars()]
            self._schools[school_id] = ([v for row in roster for v in row], phrases)
        return self._schools[school_id]

    async def person(self, user_id: uuid.UUID) -> list[str | None]:
        row = (await self.db.execute(select(User.name, User.email).where(User.id == user_id))).first()
        return [*row] if row else []


async def _note_prompt_sources(
    db: AsyncSession, calls: ColumnElement[bool],
    *, school_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None,
) -> None:
    """Remember where these calls' prompts came from, before the links that
    say so are cleared, so a prompt is scrubbed with every roster it needs.
    One note per prompt and source, and none for a prompt already stamped."""
    prompt = LLMCall.system_prompt_id
    s_id, u_id = literal(school_id, UUID(as_uuid=True)), literal(user_id, UUID(as_uuid=True))
    noted = select(LLMPayloadSource.id).where(
        LLMPayloadSource.payload_id == prompt,
        LLMPayloadSource.school_id.is_not_distinct_from(s_id),
        LLMPayloadSource.user_id.is_not_distinct_from(u_id),
    )
    stamped = select(LLMPayload.id).where(LLMPayload.id == prompt, LLMPayload.deidentified_at.is_not(None))
    await db.execute(
        insert(LLMPayloadSource).from_select(
            ["payload_id", "school_id", "user_id"],
            select(prompt, s_id, u_id).where(calls, prompt.is_not(None), ~exists(noted), ~exists(stamped))
            .distinct(),
        )
    )


async def _deidentify_prompt(
    db: AsyncSession, rosters: _Rosters, payload_id: uuid.UUID,
    found: set[tuple[uuid.UUID | None, uuid.UUID | None]],
) -> int:
    """One prompt, with every source's names."""
    names: list[str | None] = []
    phrases: list[str] = []
    for school_id, user_id in found:
        if school_id is not None:
            n, p = await rosters.school(school_id)
            names += n
            phrases += p
        if user_id is not None:
            names += await rosters.person(user_id)
    return await deidentify_system_prompts(db, [payload_id], names, phrases)


async def _deidentify_prompts(db: AsyncSession, rosters: _Rosters, cutoff: datetime) -> tuple[int, int]:
    """Scrub each prompt only de-identified calls use, with every source's
    names, and drop the notes of prompts that are done. Live prompts are
    skipped before any roster is read. Returns (stamped, failed)."""
    dead = and_(LLMPayload.kind == "system_prompt", LLMPayload.deidentified_at.is_(None), ~live_prompts())
    notes = (await db.execute(
        select(LLMPayloadSource.payload_id, LLMPayloadSource.school_id, LLMPayloadSource.user_id).distinct()
        .join(LLMPayload, LLMPayload.id == LLMPayloadSource.payload_id).where(dead)
    )).all()
    sources: dict[uuid.UUID, set[tuple[uuid.UUID | None, uuid.UUID | None]]] = {}
    for payload_id, school_id, user_id in notes:
        sources.setdefault(payload_id, set()).add((school_id, user_id))
    stamped = 0
    failed = 0
    for payload_id, found in sources.items():
        done = await _own_transaction(db, "stored prompt", payload_id,
                                      lambda: _deidentify_prompt(db, rosters, payload_id, found))
        if done is None:
            failed += 1
        else:
            stamped += done
    # A prompt no pass noted (its calls carried no link left to note, such
    # as an account delete's): emails, phones and nothing else to go by.
    unnoted = (await db.execute(
        select(LLMPayload.id).where(dead, ~exists(select(LLMPayloadSource.id).where(
            LLMPayloadSource.payload_id == LLMPayload.id)), exists(select(LLMCall.id).where(
            LLMCall.system_prompt_id == LLMPayload.id, LLMCall.created_at < cutoff)))
    )).scalars().all()
    stamped += await deidentify_system_prompts(db, list(unnoted))
    # Notes are only needed until their prompt is stamped.
    await db.execute(delete(LLMPayloadSource).where(LLMPayloadSource.payload_id.in_(
        select(LLMPayload.id).where(LLMPayload.deidentified_at.is_not(None)))))
    return stamped, failed
