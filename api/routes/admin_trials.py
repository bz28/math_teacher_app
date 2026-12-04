"""Admin view of self-serve teacher trials (dashboard Trials page).

Every teacher who signed up on the website has a personal `individual`
school with a `trial_ends_at` (api/core/teacher_trial.py). These are the
leads: who's trying Veradic, how much they're using it, what it's
costing us, and when the trial runs out. An admin can extend a trial
(a teacher mid-unit, a school deal in progress), or move the teacher and
everything of theirs into a paying school once it signs
(api/services/trial_move.py). Personal email addresses (Gmail and the
like) are allowed at signup and flagged here.

The Schools list hides individual schools, so this is the one place
they show.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import settings
from api.core.audit_log import record_activity
from api.core.entitlements import is_pro
from api.core.teacher_trial import is_expired
from api.database import get_db
from api.middleware.auth import CurrentUser, require_admin
from api.models.assignment import Submission
from api.models.course import Course
from api.models.llm_call import LLMCall
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User
from api.services.trial_move import move_trial_to_school

router = APIRouter()


class ExtendTrialRequest(BaseModel):
    days: int = Field(ge=1, le=365)


class MoveTrialRequest(BaseModel):
    school_id: uuid.UUID


# Consumer mailbox providers. A teacher signing up with one isn't refused
# (plenty of teachers use a personal address), only flagged, since it
# says nothing about which school they're at.
PERSONAL_EMAIL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "outlook.com",
    "hotmail.com", "live.com", "msn.com", "icloud.com", "me.com", "mac.com",
    "aol.com", "proton.me", "protonmail.com", "gmx.com", "gmx.net",
    "mail.com", "zoho.com", "yandex.com", "comcast.net", "verizon.net",
    "att.net", "sbcglobal.net", "fastmail.com", "hey.com",
})


def is_personal_email(email: str) -> bool:
    return email.rsplit("@", 1)[-1].strip().lower() in PERSONAL_EMAIL_DOMAINS


@router.get("/trials")
async def list_trials(
    _admin: CurrentUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sections_q = (
        select(Course.school_id, func.count(Section.id).label("n"))
        .join(Section, Section.course_id == Course.id)
        .group_by(Course.school_id).subquery()
    )
    students_q = (
        select(Course.school_id, func.count(func.distinct(SectionEnrollment.student_id)).label("n"))
        .join(SectionEnrollment, SectionEnrollment.course_id == Course.id)
        .join(User, User.id == SectionEnrollment.student_id)
        .where(User.is_preview.is_(False))
        .group_by(Course.school_id).subquery()
    )
    submissions_q = (
        select(
            Course.school_id,
            func.count(Submission.id).label("n"),
            func.max(Submission.submitted_at).label("last_at"),
        )
        .join(Section, Section.course_id == Course.id)
        .join(Submission, Submission.section_id == Section.id)
        .join(User, User.id == Submission.student_id)
        .where(User.is_preview.is_(False))
        .group_by(Course.school_id).subquery()
    )
    # All AI spend stamped to the school — previews included, since
    # they cost us the same.
    cost_q = (
        select(LLMCall.school_id, func.coalesce(func.sum(LLMCall.cost_usd), 0.0).label("usd"))
        .where(LLMCall.school_id.isnot(None))
        .group_by(LLMCall.school_id).subquery()
    )
    rows = (await db.execute(
        select(
            School, User,
            func.coalesce(sections_q.c.n, 0).label("sections"),
            func.coalesce(students_q.c.n, 0).label("students"),
            func.coalesce(submissions_q.c.n, 0).label("submissions"),
            submissions_q.c.last_at,
            func.coalesce(cost_q.c.usd, 0.0).label("cost_usd"),
        )
        .join(User, (User.school_id == School.id) & (User.role == "teacher"))
        .outerjoin(sections_q, sections_q.c.school_id == School.id)
        .outerjoin(students_q, students_q.c.school_id == School.id)
        .outerjoin(submissions_q, submissions_q.c.school_id == School.id)
        .outerjoin(cost_q, cost_q.c.school_id == School.id)
        .where(School.kind == SCHOOL_KIND_INDIVIDUAL, School.trial_ends_at.isnot(None))
        .order_by(School.created_at.desc())
    )).all()

    now = datetime.now(UTC)
    trials = []
    for r in rows:
        school, teacher = r.School, r.User
        ends_at = school.trial_ends_at
        assert ends_at is not None
        state = "paying" if is_pro(teacher) else "expired" if is_expired(ends_at, now) else "active"
        trials.append({
            "school_id": str(school.id),
            "teacher_id": str(teacher.id),
            "teacher_name": teacher.name,
            "teacher_email": teacher.email,
            "teaches_at": teacher.signup_school_name,
            "personal_email": is_personal_email(teacher.email),
            "is_active": teacher.is_active,
            "started_at": school.created_at.isoformat(),
            "trial_ends_at": ends_at.isoformat(),
            "state": state,
            "sections": int(r.sections),
            "students": int(r.students),
            "submissions": int(r.submissions),
            "last_submission_at": r.last_at.isoformat() if r.last_at else None,
            "cost_usd": round(float(r.cost_usd), 4),
        })
    return {
        "trials": trials,
        "limits": {
            "days": settings.teacher_trial_days,
            "sections": settings.teacher_trial_max_sections,
            "students": settings.teacher_trial_max_students,
            "submissions": settings.teacher_trial_max_submissions,
            # A paying ("teacher" plan) row's limits; its turn-ins are per month.
            "teacher_plan": {
                "sections": settings.teacher_plan_max_sections,
                "students": settings.teacher_plan_max_students,
                "submissions_per_month": settings.teacher_plan_max_submissions_per_month,
            },
        },
    }


@router.post("/trials/{school_id}/extend")
async def extend_trial(
    school_id: uuid.UUID,
    body: ExtendTrialRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Push a trial's end out by `days`, counted from now if it has
    already ended (so an extension always gives that many days of use)."""
    school = (await db.execute(
        select(School).where(School.id == school_id).with_for_update()
    )).scalar_one_or_none()
    if school is None or school.trial_ends_at is None or not school.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trial not found")
    before = school.trial_ends_at
    school.trial_ends_at = max(before, datetime.now(UTC)) + timedelta(days=body.days)
    school.updated_by_id = admin.user_id
    school.updated_by_name = admin.name
    await record_activity(
        db, admin, "user.trial_extend", "school", school.id,
        metadata={"days": body.days, "from": before.isoformat(), "to": school.trial_ends_at.isoformat()},
        request=request, school_id=school.id,
    )
    await db.commit()
    return {"trial_ends_at": school.trial_ends_at.isoformat()}


@router.post("/trials/{school_id}/move")
async def move_trial(
    school_id: uuid.UUID,
    body: MoveTrialRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Move a trial teacher, their classes, students and data into a
    paying school, in one transaction. See api/services/trial_move.py."""
    result = await move_trial_to_school(db, school_id, body.school_id)
    await record_activity(
        db, admin, "user.trial_move", "school", school_id,
        metadata={
            "to_school_id": str(result.target_school_id),
            "to_school": result.target_school_name,
            "teachers": result.teachers,
            "students": result.students,
            "courses": result.courses,
        },
        request=request, school_id=result.target_school_id,
    )
    await db.commit()
    return {
        "school_id": str(result.target_school_id),
        "school_name": result.target_school_name,
        "teachers": result.teachers,
        "students": result.students,
        "courses": result.courses,
        "teacher_plan_still_billing": result.teacher_plan_still_billing,
    }
