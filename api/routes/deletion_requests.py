"""A school's student asks for their account to be deleted; a teacher decides.

A student's account and graded work are the school's records (FERPA, the
district's data agreement), so a school's student can't delete their own
account (`DELETE /auth/account` refuses). They ask instead:

* `POST /auth/account/deletion-request`: the student asks. Asking again
  changes nothing.
* `GET /teacher/deletion-requests`: open requests from students in the
  teacher's sections.
* `POST /teacher/deletion-requests/{student_id}/approve`: deletes the
  account the way an admin delete does (api/routes/admin_users.py): their
  work in every class, their tutoring chats and photos go, and the AI
  call log is de-identified.
* `POST /teacher/deletion-requests/{student_id}/decline`: closes the
  request; the student can ask again.

Veradic staff can still delete any account from the admin dashboard, and
the school-wide erase (api/core/school_data.py) covers the school asking.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from api.core import photo_store
from api.core.audit_log import record_activity
from api.core.deidentify import erase_user_content
from api.database import get_db
from api.middleware.auth import CurrentUser, get_current_user_full, require_teacher
from api.models.course import CourseTeacher
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User

Teacher = aliased(User)
Student = aliased(User)

student_router = APIRouter(prefix="/auth", tags=["auth"])
teacher_router = APIRouter(prefix="/deletion-requests", tags=["teacher"])


@student_router.post("/account/deletion-request", status_code=status.HTTP_204_NO_CONTENT)
async def request_deletion(
    request: Request,
    user: User = Depends(get_current_user_full),
    db: AsyncSession = Depends(get_db),
) -> None:
    if user.role != "student" or user.school_id is None or user.is_preview:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your account isn't a school's, so you can delete it yourself.",
        )
    # Refused rather than left waiting: nobody would ever see it.
    if (await db.execute(
        select(CourseTeacher.teacher_id)
        .join(Section, Section.course_id == CourseTeacher.course_id)
        .join(SectionEnrollment, SectionEnrollment.section_id == Section.id)
        .join(Teacher, Teacher.id == CourseTeacher.teacher_id)
        .where(SectionEnrollment.student_id == user.id, Teacher.school_id == user.school_id)
        .limit(1)
    )).first() is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="None of your classes has a teacher at your school to review this. Ask your school.",
        )
    if user.deletion_requested_at is None:
        user.deletion_requested_at = datetime.now(UTC)
        actor = CurrentUser(user.id, user.role, user.name or user.email)
        await record_activity(
            db, actor, "account.deletion_request", "user", user.id,
            request=request, school_id=user.school_id,
        )
    await db.commit()


def _my_students(teacher_id: uuid.UUID) -> Any:
    """Students of the teacher's own school enrolled in a section of a course
    they teach. A section invite can enroll a student in another school's
    course; that teacher doesn't decide for this school's records."""
    return (
        select(SectionEnrollment.student_id)
        .join(Section, Section.id == SectionEnrollment.section_id)
        .join(CourseTeacher, CourseTeacher.course_id == Section.course_id)
        .join(Teacher, Teacher.id == CourseTeacher.teacher_id)
        .join(Student, Student.id == SectionEnrollment.student_id)
        .where(CourseTeacher.teacher_id == teacher_id, Student.school_id == Teacher.school_id)
    )


@teacher_router.get("")
async def list_deletion_requests(
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> dict[str, list[dict[str, Any]]]:
    rows = (await db.execute(
        select(User.id, User.name, User.email, User.deletion_requested_at)
        .where(
            User.id.in_(_my_students(current_user.user_id)),
            User.deletion_requested_at.isnot(None),
        )
        .order_by(User.deletion_requested_at)
    )).all()
    return {"requests": [
        {"student_id": str(r.id), "name": r.name, "email": r.email,
         "requested_at": r.deletion_requested_at.isoformat()}
        for r in rows
    ]}


async def _requester(db: AsyncSession, teacher_id: uuid.UUID, student_id: uuid.UUID) -> User:
    student = (await db.execute(
        select(User).where(
            User.id == student_id,
            User.id.in_(_my_students(teacher_id)),
            User.deletion_requested_at.isnot(None),
        )
    )).scalar_one_or_none()
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No open deletion request")
    return student


@teacher_router.post("/{student_id}/approve", status_code=status.HTTP_204_NO_CONTENT)
async def approve_deletion(
    student_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> None:
    student = await _requester(db, current_user.user_id, student_id)
    # Logged first, in the same transaction: target_id has no FK, so the
    # row outlives the account it describes.
    await record_activity(
        db, current_user, "account.deletion_approve", "user", student.id,
        {"role": student.role},  # not the email: it leaves with the account
        request=request, school_id=student.school_id,
    )
    pages = await photo_store.pages_of_user(db, student.id)
    await erase_user_content(db, student)
    await db.delete(student)
    await db.commit()
    await photo_store.delete_pages(pages)


@teacher_router.post("/{student_id}/decline", status_code=status.HTTP_204_NO_CONTENT)
async def decline_deletion(
    student_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> None:
    student = await _requester(db, current_user.user_id, student_id)
    student.deletion_requested_at = None
    await record_activity(
        db, current_user, "account.deletion_decline", "user", student.id,
        request=request, school_id=student.school_id,
    )
    await db.commit()
