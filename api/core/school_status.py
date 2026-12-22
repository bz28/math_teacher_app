"""Whether a class's school still admits new students."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.school import School

INACTIVE_SCHOOL_DETAIL = "This class's school is no longer active on Veradic."


async def school_is_inactive(db: AsyncSession, school_id: uuid.UUID | None) -> bool:
    """True when the class belongs to a school an admin has deactivated.

    A deactivated school's classes stop admitting students on every way
    in: a join code at signup (`/auth/register`) or from an existing
    account (`/teacher/join`), an emailed class invite at signup or claim
    (`_load_section_invite`), a teacher adding a student by email
    (`invite_student`), and resending an invite (`resend_invite`). A class with no school, or whose school row is
    gone, is not blocked here.
    """
    if school_id is None:
        return False
    active = (await db.execute(
        select(School.is_active).where(School.id == school_id)
    )).scalar_one_or_none()
    return active is False
