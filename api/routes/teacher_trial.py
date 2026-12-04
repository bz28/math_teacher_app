"""GET /teacher/trial — the signed-in teacher's free-trial status.

Read by the teacher portal's trial banner: days left, classes and
homework turn-ins used against the caps, and whether it has ended.
A GET, so it keeps working after the trial ends (require_teacher only
refuses changes then). See api/core/teacher_trial.py.
"""

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.teacher_trial import UPGRADE_URL, trial_status
from api.database import get_db
from api.middleware.auth import CurrentUser, require_teacher

router = APIRouter()


class TrialStatusResponse(BaseModel):
    is_trial: bool
    trial_ends_at: datetime | None = None
    days_left: int | None = None
    expired: bool = False
    sections_used: int = 0
    sections_limit: int | None = None
    submissions_used: int = 0
    submissions_limit: int | None = None
    upgrade_url: str = f"https://{UPGRADE_URL}"


@router.get("/trial", response_model=TrialStatusResponse)
async def get_trial_status(
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> TrialStatusResponse:
    status = await trial_status(db, current_user.user_id)
    return TrialStatusResponse(**status.__dict__)
