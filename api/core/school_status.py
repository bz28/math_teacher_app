"""Whether a school still admits new students through a class join code."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.school import School

INACTIVE_SCHOOL_DETAIL = "This class's school is no longer active on Veradic."


async def school_is_inactive(db: AsyncSession, school_id: uuid.UUID | None) -> bool:
    """True when the class belongs to a school an admin has deactivated.

    A deactivated school's join codes stop admitting new students, on
    every path a code is redeemed: signing up with it (`/auth/register`)
    and an existing account joining with it (`/teacher/join`). A class
    with no school, or whose school row is gone, is not blocked here.
    """
    if school_id is None:
        return False
    active = (await db.execute(
        select(School.is_active).where(School.id == school_id)
    )).scalar_one_or_none()
    return active is False
