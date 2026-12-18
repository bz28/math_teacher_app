"""Self-serve teachers: the free trial, the paid Teacher plan, and their limits.

A teacher who signs up on the website (api/routes/teacher_signup.py),
with no school contract, gets a personal `kind='individual'` school whose
`trial_ends_at` is `settings.teacher_trial_days` after they confirm their
email. That school is what makes them *self-serve*: everything here
applies only to an individual school with a trial clock.

Two plans, each with limits that bound what one account can cost us
(a graded homework is about $0.37 of AI):

- **Free trial** (`settings.teacher_trial_*`): classes (sections),
  students across those classes, and homework turn-ins over the whole
  trial. When it ends the account goes read-only rather than dark: the
  teacher can still sign in, see, and export everything (every GET), but
  can't change anything (require_teacher refuses every other method),
  and students can't turn in new homework. Nothing is deleted.
- **Teacher plan** (`settings.teacher_plan_*`, $29/month by default): a
  teacher with an active Teacher Pro subscription (entitlements.is_pro).
  No clock; its own class and student limits, and a turn-in limit per
  calendar month (UTC).

Teacher-generated problems stay on the existing free daily cap
(entitlements.TEACHER_DAILY_GENERATION_LIMIT) during the trial;
Teacher-plan subscribers skip it, as Teacher Pro always has.

Hitting a class or student limit raises `PlanLimitError`, a 403 whose
body says which limit (`error: "plan_limit"`), so the teacher portal can
show its limit dialog instead of a bare error.

A school with no `trial_ends_at` has no clock and no limits: institutional
schools, and individual schools from before self-serve signup returned.
Moving a trial teacher into a paying school (admin Trials page) takes
them out of all of this.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import settings
from api.core.entitlements import is_pro
from api.models.assignment import Submission
from api.models.course import Course
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User

# Where a teacher is pointed to bring their school or district on: the
# demo page, which emails the founders and books a call.
UPGRADE_URL = "veradicai.com/demo"

Plan = Literal["trial", "teacher"]
LimitKind = Literal["sections", "students"]


@dataclass(frozen=True)
class PlanLimits:
    plan: Plan
    sections: int
    students: int
    submissions: int
    # True: the turn-in limit resets each calendar month (Teacher plan).
    # False: it covers the whole trial.
    submissions_monthly: bool


def limits_for(plan: Plan) -> PlanLimits:
    if plan == "teacher":
        return PlanLimits(
            plan="teacher",
            sections=settings.teacher_plan_max_sections,
            students=settings.teacher_plan_max_students,
            submissions=settings.teacher_plan_max_submissions_per_month,
            submissions_monthly=True,
        )
    return PlanLimits(
        plan="trial",
        sections=settings.teacher_trial_max_sections,
        students=settings.teacher_trial_max_students,
        submissions=settings.teacher_trial_max_submissions,
        submissions_monthly=False,
    )


class PlanLimitError(Exception):
    """A class or student limit of a self-serve plan (403, handled in
    api/main.py). `detail` is the sentence a person reads."""

    def __init__(self, plan: Plan, limit: LimitKind, maximum: int, detail: str):
        self.plan = plan
        self.limit = limit
        self.maximum = maximum
        self.detail = detail
        super().__init__(detail)


def _day(d: datetime) -> str:
    """'December 4, 2026' — a date a teacher reads, in UTC."""
    d = d.astimezone(UTC)
    return f"{d:%B} {d.day}, {d.year}"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def trial_expired_detail(ends_at: datetime) -> str:
    return (
        f"Your free trial ended on {_day(ends_at)}. Your classes are "
        "read-only now: you can still see and export everything. To keep "
        f"teaching with Veradic, start the Teacher plan "
        f"(${settings.teacher_plan_price_usd_month}/month) from the banner at "
        f"the top of the page, or bring Veradic to your school at {UPGRADE_URL}."
    )


def _plan_name(plan: Plan) -> str:
    return "Teacher plan" if plan == "teacher" else "free trial"


def section_cap_detail(limits: PlanLimits) -> str:
    return (
        f"You've reached your {_plan_name(limits.plan)}'s limit of "
        f"{_plural(limits.sections, 'class', 'classes')}. For more classes, bring "
        f"Veradic to your school or district at {UPGRADE_URL}."
    )


def student_cap_detail(limits: PlanLimits, *, for_teacher: bool) -> str:
    n = _plural(limits.students, "student", "students")
    if for_teacher:
        return (
            f"You've reached your {_plan_name(limits.plan)}'s limit of {n}. For "
            f"more students, bring Veradic to your school or district at {UPGRADE_URL}."
        )
    return (
        f"This class is full: your teacher's Veradic account has reached its "
        f"limit of {n}. Let your teacher know."
    )


STUDENT_TRIAL_ENDED_DETAIL = (
    "Your teacher's free Veradic trial has ended, so this class can't take "
    "new homework right now. Let your teacher know."
)
STUDENT_SUBMISSION_CAP_DETAIL = (
    "This class has reached the homework limit of your teacher's Veradic "
    "plan, so it can't take new homework right now. Let your teacher know."
)


def is_trial_school(school: School | None) -> bool:
    """A self-serve teacher's personal school (it has a trial clock)."""
    return (
        school is not None
        and school.kind == SCHOOL_KIND_INDIVIDUAL
        and school.trial_ends_at is not None
    )


def is_expired(ends_at: datetime, now: datetime | None = None) -> bool:
    return ends_at <= (now or datetime.now(UTC))


def month_start(now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def sections_used(db: AsyncSession, school_id: uuid.UUID) -> int:
    return int((await db.execute(
        select(func.count(Section.id))
        .join(Course, Course.id == Section.course_id)
        .where(Course.school_id == school_id)
    )).scalar_one())


def _students_in_school(school_id: uuid.UUID) -> Select[tuple[uuid.UUID]]:
    """Real (non-preview) students enrolled anywhere in the school."""
    return (
        select(SectionEnrollment.student_id)
        .join(Course, Course.id == SectionEnrollment.course_id)
        .join(User, User.id == SectionEnrollment.student_id)
        .where(Course.school_id == school_id, User.is_preview.is_(False))
    )


async def students_used(db: AsyncSession, school_id: uuid.UUID) -> int:
    """Distinct students across the school's classes: a student in two of
    the teacher's classes is one student."""
    sub = _students_in_school(school_id).distinct().subquery()
    return int((await db.execute(select(func.count()).select_from(sub))).scalar_one())


async def submissions_used(
    db: AsyncSession, school_id: uuid.UUID, since: datetime | None = None,
) -> int:
    """Homework turned in to this school's classes — preview (Try as
    Student) rehearsals excluded, since they're the teacher's own."""
    q = (
        select(func.count(Submission.id))
        .join(Section, Section.id == Submission.section_id)
        .join(Course, Course.id == Section.course_id)
        .join(User, User.id == Submission.student_id)
        .where(Course.school_id == school_id, User.is_preview.is_(False))
    )
    if since is not None:
        q = q.where(Submission.submitted_at >= since)
    return int((await db.execute(q)).scalar_one())


async def _school_plan(db: AsyncSession, school: School) -> Plan:
    """Teacher plan when any of the school's teachers pays; else trial."""
    teachers = (await db.execute(
        select(User).where(User.school_id == school.id, User.role == "teacher")
    )).scalars().all()
    return "teacher" if any(is_pro(t) for t in teachers) else "trial"


async def _teacher_self_serve(
    db: AsyncSession, user_id: uuid.UUID,
) -> tuple[User, School, Plan] | None:
    """The teacher, their self-serve school and plan; None when the teacher
    isn't self-serve (an institutional school, or none)."""
    row = (await db.execute(
        select(User, School)
        .join(School, School.id == User.school_id)
        .where(User.id == user_id)
    )).one_or_none()
    if row is None:
        return None
    user, school = row
    if user.role != "teacher" or not is_trial_school(school):
        return None
    return user, school, ("teacher" if is_pro(user) else "trial")


async def _course_self_serve(
    db: AsyncSession, course_id: uuid.UUID,
) -> tuple[School, Plan] | None:
    school = (await db.execute(
        select(School).join(Course, Course.school_id == School.id).where(Course.id == course_id)
    )).scalar_one_or_none()
    if school is None or not is_trial_school(school):
        return None
    return school, await _school_plan(db, school)


async def ensure_teacher_can_write(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Refuse a change by a teacher whose free trial has ended (402).

    Called by `require_teacher` for every non-read request, so the whole
    teacher API goes read-only at once — no route can forget the check.
    Teacher-plan subscribers have no clock.
    """
    found = await _teacher_self_serve(db, user_id)
    if found is None:
        return
    _, school, plan = found
    assert school.trial_ends_at is not None
    if plan == "trial" and is_expired(school.trial_ends_at):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=trial_expired_detail(school.trial_ends_at),
        )


async def ensure_section_capacity(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Refuse a new class past the plan's class limit."""
    found = await _teacher_self_serve(db, user_id)
    if found is None:
        return
    _, school, plan = found
    limits = limits_for(plan)
    if await sections_used(db, school.id) >= limits.sections:
        raise PlanLimitError(plan, "sections", limits.sections, section_cap_detail(limits))


async def ensure_student_capacity(
    db: AsyncSession,
    course_id: uuid.UUID,
    student_id: uuid.UUID | None,
    *,
    for_teacher: bool,
) -> None:
    """Refuse a new student past the plan's student limit.

    Called on every path that enrolls a student in a class: a join code
    (at signup or signed in), a class invite (at signup or claimed), and
    the teacher adding or inviting someone. `student_id` None is someone
    who has no account yet. A student already in one of the teacher's
    classes takes no new seat. `for_teacher` picks who the message is
    written to.
    """
    found = await _course_self_serve(db, course_id)
    if found is None:
        return
    school, plan = found
    if student_id is not None:
        already = (await db.execute(
            _students_in_school(school.id).where(SectionEnrollment.student_id == student_id).limit(1)
        )).first()
        if already is not None:
            return
    limits = limits_for(plan)
    if await students_used(db, school.id) >= limits.students:
        raise PlanLimitError(
            plan, "students", limits.students,
            student_cap_detail(limits, for_teacher=for_teacher),
        )


async def ensure_course_accepts_homework(db: AsyncSession, course_id: uuid.UUID) -> None:
    """Refuse a student's turn-in to a self-serve class that's out of room
    (403): the free trial ended, or the plan's turn-in limit is spent.

    Grading is the cost the limits exist for, and it starts at turn-in,
    so this is the one place to stop it.
    """
    found = await _course_self_serve(db, course_id)
    if found is None:
        return
    school, plan = found
    assert school.trial_ends_at is not None
    if plan == "trial" and is_expired(school.trial_ends_at):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=STUDENT_TRIAL_ENDED_DETAIL)
    limits = limits_for(plan)
    since = month_start() if limits.submissions_monthly else None
    if await submissions_used(db, school.id, since) >= limits.submissions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=STUDENT_SUBMISSION_CAP_DETAIL)


@dataclass
class TrialStatus:
    is_trial: bool
    # "trial" or "teacher" for a self-serve teacher; None otherwise.
    plan: Plan | None = None
    trial_ends_at: datetime | None = None
    days_left: int | None = None
    expired: bool = False
    sections_used: int = 0
    sections_limit: int | None = None
    students_used: int = 0
    students_limit: int | None = None
    submissions_used: int = 0
    submissions_limit: int | None = None
    submissions_monthly: bool = False
    plan_price_usd_month: int = 0


async def trial_status(db: AsyncSession, user_id: uuid.UUID) -> TrialStatus:
    found = await _teacher_self_serve(db, user_id)
    if found is None:
        return TrialStatus(is_trial=False)
    _, school, plan = found
    limits = limits_for(plan)
    ends_at = school.trial_ends_at
    assert ends_at is not None
    now = datetime.now(UTC)
    on_trial = plan == "trial"
    expired = on_trial and is_expired(ends_at, now)
    # Whole days left, rounded up: "1 day left" on the last day, not 0.
    seconds = (ends_at - now).total_seconds()
    days_left = None if not on_trial else 0 if expired else int(-(-seconds // 86400))
    return TrialStatus(
        is_trial=on_trial,
        plan=plan,
        trial_ends_at=ends_at if on_trial else None,
        days_left=days_left,
        expired=expired,
        sections_used=await sections_used(db, school.id),
        sections_limit=limits.sections,
        students_used=await students_used(db, school.id),
        students_limit=limits.students,
        submissions_used=await submissions_used(
            db, school.id, month_start(now) if limits.submissions_monthly else None,
        ),
        submissions_limit=limits.submissions,
        submissions_monthly=limits.submissions_monthly,
        plan_price_usd_month=settings.teacher_plan_price_usd_month,
    )
