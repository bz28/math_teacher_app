"""A class's first student waits for its teacher to confirm the school
authorized Veradic (api/core/school_authorization.py): COPPA's
school-consent basis needs the school to have agreed."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.course import Course, CourseTeacher
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User
from tests.conftest import auth_headers


async def _class(*, with_student: bool = False) -> dict[str, Any]:
    tag = uuid.uuid4().hex[:6].upper()
    async with get_session_factory()() as s:
        teacher = User(email=f"auth_t_{tag}@t.com", password_hash=hash_password("x"), grade_level=12,
                       role="teacher", name="T")
        course = Course(name=f"Algebra {tag}", subject="math")
        s.add_all([teacher, course])
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        section = Section(course_id=course.id, name="Period 1", join_code=f"SA{tag}")
        s.add(section)
        await s.flush()
        if with_student:
            kid = User(email=f"auth_s_{tag}@t.com", password_hash="x", grade_level=9, role="student", name="K")
            s.add(kid)
            await s.flush()
            s.add(SectionEnrollment(section_id=section.id, course_id=course.id, student_id=kid.id))
        await s.commit()
        return {"code": f"SA{tag}", "teacher_id": teacher.id, "course_id": course.id, "section_id": section.id,
                "token": create_access_token(str(teacher.id), "teacher"), "tag": tag}


async def _sign_up(client: AsyncClient, code: str) -> int:
    r = await client.post("/v1/auth/register", json={
        "accept_terms": True, "email": f"kid_{uuid.uuid4().hex[:8]}@t.com", "password": "StrongPass1",
        "name": "Kid", "grade_level": 8, "join_code": code,
    })
    return r.status_code


async def test_first_student_waits_for_the_teachers_confirmation(
    client: AsyncClient, unauthorized_teachers: None,
) -> None:
    c = await _class()
    assert await _sign_up(client, c["code"]) == 409
    r = await client.post(
        f"/v1/teacher/courses/{c['course_id']}/sections/{c['section_id']}/invites",
        json={"email": f"inv_{c['tag'].lower()}@t.com"}, headers=auth_headers(c["token"]),
    )
    assert r.status_code == 409 and "authorized" in r.json()["detail"]

    r = await client.post("/v1/teacher/school-authorization", headers=auth_headers(c["token"]))
    assert r.status_code == 204
    assert await _sign_up(client, c["code"]) == 201
    async with get_session_factory()() as s:
        teacher = await s.get(User, c["teacher_id"])
        assert teacher is not None and teacher.school_authorized_at is not None
        logged = (await s.execute(select(ActivityLog).where(
            ActivityLog.action == "teacher.school_authorization",
            ActivityLog.actor_user_id == c["teacher_id"]))).scalars().all()
    assert len(logged) == 1
    me = await client.get("/v1/auth/me", headers=auth_headers(c["token"]))
    assert me.json()["school_authorized_at"] is not None


async def test_a_class_that_already_has_students_keeps_working(
    client: AsyncClient, unauthorized_teachers: None,
) -> None:
    c = await _class(with_student=True)
    assert await _sign_up(client, c["code"]) == 201
