"""A class's first student waits for its teacher's word that the school
authorized Veradic.

Veradic collects student data under COPPA's school-consent basis, so a
school has to have agreed. A teacher invited after a demo may not have
that yet. Before the first student joins a class, one of its teachers
confirms in the app that their school authorized them
(`users.school_authorized_at`, recorded with an activity row). A class
that already has students isn't held up, so classes running before this
keep working.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.course import CourseTeacher
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User

STUDENT_DETAIL = "Your teacher needs to finish setting up this class before students can join. Ask them to check."
TEACHER_DETAIL = "Confirm that your school has authorized you to use Veradic with students before inviting them."


async def class_is_authorized(db: AsyncSession, course_id: uuid.UUID) -> bool:
    has_students = (await db.execute(
        select(SectionEnrollment.id)
        .join(User, User.id == SectionEnrollment.student_id)
        .where(SectionEnrollment.course_id == course_id, User.preview_owner_id.is_(None))
        .limit(1)
    )).first() is not None
    if has_students:
        return True
    return (await db.execute(
        select(CourseTeacher.teacher_id)
        .join(User, User.id == CourseTeacher.teacher_id)
        .where(CourseTeacher.course_id == course_id, User.school_authorized_at.is_not(None))
        .limit(1)
    )).first() is not None


async def require_authorized_class(db: AsyncSession, course_id: uuid.UUID, *, detail: str = STUDENT_DETAIL) -> None:
    if not await class_is_authorized(db, course_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
