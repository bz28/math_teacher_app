"""Add the AI call log up per day into `llm_cost_daily`, before it's stripped.

`roll_up_before(db, cutoff)` adds every whole UTC day before `cutoff` that
isn't in the rollup yet, in one statement, so a day is either fully rolled
up or not at all. "Not yet" is everything after the latest rolled-up day:
days are rolled up in order, and a day missing from the rollup before that
had no calls. The Spend charts read the rollup up to that day and the raw
log after it (`rolled_through`), so nothing is counted twice or dropped,
whenever the job last ran.

Each row is one (day, school, teacher, call type, model, preview) group.
The teacher is the one the call counts for in api/core/llm_attribution.py:
the teacher who made it, else the teacher who set the homework it ran on.
No student is recorded.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Date, case, cast, false, func, insert, literal, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from api.models.assignment import Assignment, Submission
from api.models.llm_call import LLMCall
from api.models.llm_cost_daily import LLMCostDaily
from api.models.user import User

# Any constant: two retention passes at once must not both add a day.
_LOCK_KEY = 0x4C4C4D52  # "LLMR"


def utc_day(col: Any) -> Any:
    """The UTC calendar day of a timestamptz column."""
    return cast(func.timezone("UTC", col), Date)


def day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


async def rolled_through(db: AsyncSession) -> date | None:
    """The latest day in the rollup; None when nothing is rolled up yet."""
    return (await db.execute(select(func.max(LLMCostDaily.day)))).scalar()


async def roll_up_before(db: AsyncSession, cutoff: datetime) -> int:
    """Roll up every day before `cutoff`'s UTC day not rolled up yet.

    Returns rows added. Doesn't commit, so the caller decides the
    transaction; the advisory lock is held until it ends.
    """
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    last = await rolled_through(db)
    end = day_start(cutoff.astimezone(UTC).date())
    start = day_start(last + timedelta(days=1)) if last else None

    caller = aliased(User)
    student = aliased(User)
    teacher = case((caller.role == "teacher", LLMCall.user_id))
    preview = or_(
        func.coalesce(caller.is_preview, false()),
        func.coalesce(student.is_preview, false()),
    )
    day = utc_day(LLMCall.created_at)
    where = [LLMCall.created_at < end]
    if start is not None:
        where.append(LLMCall.created_at >= start)

    groups = (
        select(
            func.gen_random_uuid(),
            day,
            LLMCall.school_id,
            teacher,
            Assignment.teacher_id,
            LLMCall.function,
            LLMCall.model,
            preview,
            func.count(),
            func.coalesce(func.sum(LLMCall.input_tokens), literal(0)),
            func.coalesce(func.sum(LLMCall.output_tokens), literal(0)),
            func.coalesce(func.sum(LLMCall.cache_read_tokens), literal(0)),
            func.coalesce(func.sum(LLMCall.cache_write_tokens), literal(0)),
            func.coalesce(func.sum(LLMCall.cost_usd), literal(0.0)),
        )
        .select_from(LLMCall)
        .outerjoin(caller, caller.id == LLMCall.user_id)
        .outerjoin(Submission, Submission.id == LLMCall.submission_id)
        .outerjoin(student, student.id == Submission.student_id)
        .outerjoin(Assignment, Assignment.id == Submission.assignment_id)
        .where(*where)
        .group_by(day, LLMCall.school_id, teacher, Assignment.teacher_id, LLMCall.function, LLMCall.model, preview)
    )
    t = LLMCostDaily
    result = await db.execute(
        insert(t).from_select(
            [t.id, t.day, t.school_id, t.teacher_id, t.homework_teacher_id, t.function, t.model, t.preview,
             t.call_count, t.input_tokens, t.output_tokens, t.cache_read_tokens,
             t.cache_write_tokens, t.cost_usd],
            groups,
        )
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
