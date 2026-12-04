"""Self-serve teacher trial: the clock and the caps.

A teacher who signs up on the website (api/routes/teacher_signup.py),
with no school contract, gets a personal `kind='individual'` school
whose `trial_ends_at` is `settings.teacher_trial_days` after they confirm
their email. While the trial runs they use the whole product, within
two caps that bound what one free account can cost us:

- at most `teacher_trial_max_sections` classes (sections), and
- at most `teacher_trial_max_submissions` homework turn-ins across
  their classes (each one is graded by AI, about $0.37 apiece).

Teacher-generated problems stay on the existing free daily cap
(entitlements.TEACHER_DAILY_GENERATION_LIMIT): individual schools don't
get the institutional bypass.

When the trial ends the account goes read-only rather than dark: the
teacher can still sign in, see, and export everything (every GET), but
can't change anything (require_teacher refuses every other method), and
students can't turn in new homework. Nothing is deleted.

A school with no `trial_ends_at` has no clock and no caps: institutional
schools, and individual schools from before self-serve signup returned.
A teacher with an active Teacher Pro subscription (entitlements.is_pro)
is paying, so neither the clock nor the caps apply to them or their
classes.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import settings
from api.core.entitlements import is_pro
from api.models.assignment import Submission
from api.models.course import Course
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.section import Section
from api.models.user import User

# Where an expired or capped teacher is pointed: the demo page, which
# emails the founders and books a call to bring their school on.
UPGRADE_URL = "veradicai.com/demo"


def _day(d: datetime) -> str:
    """'December 4, 2026' — a date a teacher reads, in UTC."""
    d = d.astimezone(UTC)
    return f"{d:%B} {d.day}, {d.year}"


def trial_expired_detail(ends_at: datetime) -> str:
    return (
        f"Your free trial ended on {_day(ends_at)}. Your classes are "
        "read-only now: you can still see and export everything. To keep "
        f"teaching with Veradic, bring it to your school at {UPGRADE_URL}."
    )


def section_cap_detail() -> str:
    n = settings.teacher_trial_max_sections
    return (
        f"Free accounts include up to {n} classes. To add more, bring "
        f"Veradic to your school at {UPGRADE_URL}."
    )


STUDENT_TRIAL_ENDED_DETAIL = (
    "Your teacher's free Veradic trial has ended, so this class can't take "
    "new homework right now. Let your teacher know."
)
STUDENT_SUBMISSION_CAP_DETAIL = (
    "This class has reached the homework limit of your teacher's free "
    "Veradic trial, so it can't take new homework right now. Let your "
    "teacher know."
)


def is_trial_school(school: School | None) -> bool:
    return (
        school is not None
        and school.kind == SCHOOL_KIND_INDIVIDUAL
        and school.trial_ends_at is not None
    )


def is_expired(ends_at: datetime, now: datetime | None = None) -> bool:
    return ends_at <= (now or datetime.now(UTC))


async def sections_used(db: AsyncSession, school_id: uuid.UUID) -> int:
    return int((await db.execute(
        select(func.count(Section.id))
        .join(Course, Course.id == Section.course_id)
        .where(Course.school_id == school_id)
    )).scalar_one())


async def submissions_used(db: AsyncSession, school_id: uuid.UUID) -> int:
    """Homework turned in to this school's classes — preview (Try as
    Student) rehearsals excluded, since they're the teacher's own."""
    return int((await db.execute(
        select(func.count(Submission.id))
        .join(Section, Section.id == Submission.section_id)
        .join(Course, Course.id == Section.course_id)
        .join(User, User.id == Submission.student_id)
        .where(Course.school_id == school_id, User.is_preview.is_(False))
    )).scalar_one())


async def _teacher_and_trial_school(
    db: AsyncSession, user_id: uuid.UUID,
) -> tuple[User, School] | None:
    """The teacher and their school, when that school is on a trial the
    teacher isn't paying their way out of; None otherwise."""
    row = (await db.execute(
        select(User, School)
        .join(School, School.id == User.school_id)
        .where(User.id == user_id)
    )).one_or_none()
    if row is None:
        return None
    user, school = row
    if user.role != "teacher" or not is_trial_school(school) or is_pro(user):
        return None
    return user, school


async def ensure_teacher_can_write(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Refuse a change by a teacher whose trial has ended (402).

    Called by `require_teacher` for every non-read request, so the whole
    teacher API goes read-only at once — no route can forget the check.
    """
    found = await _teacher_and_trial_school(db, user_id)
    if found is None:
        return
    _, school = found
    assert school.trial_ends_at is not None
    if is_expired(school.trial_ends_at):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=trial_expired_detail(school.trial_ends_at),
        )


async def ensure_section_capacity(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Refuse a new class past the trial's class cap (403)."""
    found = await _teacher_and_trial_school(db, user_id)
    if found is None:
        return
    _, school = found
    if await sections_used(db, school.id) >= settings.teacher_trial_max_sections:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=section_cap_detail())


async def ensure_course_accepts_homework(db: AsyncSession, course_id: uuid.UUID) -> None:
    """Refuse a student's turn-in to a trial class that's out of trial (403).

    Out means the trial ended or its submission cap is spent. Grading is
    the cost the cap exists for, and it starts at turn-in, so this is the
    one place to stop it. A class whose teacher pays for Teacher Pro is
    never refused.
    """
    school = (await db.execute(
        select(School).join(Course, Course.school_id == School.id).where(Course.id == course_id)
    )).scalar_one_or_none()
    if not is_trial_school(school):
        return
    assert school is not None and school.trial_ends_at is not None
    teachers = (await db.execute(
        select(User).where(User.school_id == school.id, User.role == "teacher")
    )).scalars().all()
    if any(is_pro(t) for t in teachers):
        return
    if is_expired(school.trial_ends_at):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=STUDENT_TRIAL_ENDED_DETAIL)
    if await submissions_used(db, school.id) >= settings.teacher_trial_max_submissions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=STUDENT_SUBMISSION_CAP_DETAIL)


@dataclass
class TrialStatus:
    is_trial: bool
    trial_ends_at: datetime | None = None
    days_left: int | None = None
    expired: bool = False
    sections_used: int = 0
    sections_limit: int | None = None
    submissions_used: int = 0
    submissions_limit: int | None = None


async def trial_status(db: AsyncSession, user_id: uuid.UUID) -> TrialStatus:
    found = await _teacher_and_trial_school(db, user_id)
    if found is None:
        return TrialStatus(is_trial=False)
    _, school = found
    ends_at = school.trial_ends_at
    assert ends_at is not None
    now = datetime.now(UTC)
    expired = is_expired(ends_at, now)
    # Whole days left, rounded up: "1 day left" on the last day, not 0.
    seconds = (ends_at - now).total_seconds()
    days_left = 0 if expired else int(-(-seconds // 86400))
    return TrialStatus(
        is_trial=True,
        trial_ends_at=ends_at,
        days_left=days_left,
        expired=expired,
        sections_used=await sections_used(db, school.id),
        sections_limit=settings.teacher_trial_max_sections,
        submissions_used=await submissions_used(db, school.id),
        submissions_limit=settings.teacher_trial_max_submissions,
    )
