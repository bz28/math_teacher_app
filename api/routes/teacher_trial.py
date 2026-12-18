"""GET /teacher/trial — the signed-in teacher's free-trial status.

Read by the teacher portal's trial banner and plan-limit dialog: the
plan, days left, classes, students and turn-ins used against its limits,
whether the trial has ended, and the Teacher plan's price.
A GET, so it keeps working after the trial ends (require_teacher only
refuses changes then). See api/core/teacher_trial.py.
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import settings
from api.core.teacher_trial import UPGRADE_URL, trial_status
from api.database import get_db
from api.middleware.auth import CurrentUser, require_teacher
from api.services.stripe_client import is_configured as stripe_configured

router = APIRouter()


class TeacherPlanTerms(BaseModel):
    """The paid self-serve Teacher plan, whatever plan this teacher is on:
    what the pricing page and the trial banner offer."""

    price_usd_month: int
    sections: int
    students: int
    submissions_per_month: int


class TrialStatusResponse(BaseModel):
    is_trial: bool
    # "trial" or "teacher" (the paid Teacher plan) for a self-serve
    # teacher; None for a school teacher, who has no plan limits.
    plan: Literal["trial", "teacher"] | None = None
    trial_ends_at: datetime | None = None
    days_left: int | None = None
    expired: bool = False
    sections_used: int = 0
    sections_limit: int | None = None
    students_used: int = 0
    students_limit: int | None = None
    submissions_used: int = 0
    submissions_limit: int | None = None
    # True: submissions_used/limit are this calendar month's (Teacher plan).
    submissions_monthly: bool = False
    plan_price_usd_month: int = 0
    # Whether the Teacher plan checkout (Stripe) is set up here.
    checkout_available: bool = False
    teacher_plan: TeacherPlanTerms
    upgrade_url: str = f"https://{UPGRADE_URL}"


@router.get("/trial", response_model=TrialStatusResponse)
async def get_trial_status(
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> TrialStatusResponse:
    status = await trial_status(db, current_user.user_id)
    return TrialStatusResponse(
        **status.__dict__,
        checkout_available=stripe_configured(),
        teacher_plan=TeacherPlanTerms(
            price_usd_month=settings.teacher_plan_price_usd_month,
            sections=settings.teacher_plan_max_sections,
            students=settings.teacher_plan_max_students,
            submissions_per_month=settings.teacher_plan_max_submissions_per_month,
        ),
    )
