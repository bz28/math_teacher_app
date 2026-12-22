"""A teacher's access is their school's.

Veradic is sold to schools, so there's no teacher plan and no daily cap
on AI generation: a teacher at an active school generates freely, and a
teacher whose school was deactivated is refused on every teacher route
with one message, which `/auth/me` also flags so the web can say why.
"""

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy import update

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.assignment import Assignment
from api.models.course import Course, CourseTeacher
from api.models.llm_call import LLMCall
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.unit import Unit
from api.models.user import User

from .conftest import auth_headers

ACCESS_ENDED = "Your school's Veradic access has ended. Contact your school administrator."


async def _teacher_with_course(*, kind: str = "institutional") -> dict[str, Any]:
    """A teacher at an (active) school, owning a course with a unit and a
    draft homework, plus a student at the same school."""
    tag = uuid.uuid4().hex[:6]
    async with get_session_factory()() as s:
        school = School(name=f"School {tag}", kind=kind, contact_name="C",
                        contact_email=f"c_{tag}@s.org")
        s.add(school)
        await s.flush()
        teacher = User(email=f"ta_t_{tag}@t.com", password_hash=hash_password("x"),
                       grade_level=0, role="teacher", name="T", school_id=school.id)
        student = User(email=f"ta_s_{tag}@t.com", password_hash=hash_password("x"),
                       grade_level=9, role="student", name="S", school_id=school.id)
        s.add_all([teacher, student])
        await s.flush()
        course = Course(name=f"Algebra {tag}", subject="math", school_id=school.id)
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        unit = Unit(course_id=course.id, name="U1", position=0)
        s.add(unit)
        await s.flush()
        assignment = Assignment(course_id=course.id, unit_ids=[unit.id], teacher_id=teacher.id,
                                title="HW", type="homework", status="draft",
                                content={"problems": []})
        s.add(assignment)
        await s.commit()
        return {
            "school_id": school.id,
            "teacher_id": teacher.id,
            "teacher_token": create_access_token(str(teacher.id), "teacher"),
            "student_token": create_access_token(str(student.id), "student"),
            "course_id": course.id,
            "unit_id": unit.id,
            "assignment_id": assignment.id,
        }


async def _deactivate(school_id: uuid.UUID) -> None:
    async with get_session_factory()() as s:
        await s.execute(update(School).where(School.id == school_id).values(is_active=False))
        await s.commit()


async def _log_generations(user_id: uuid.UUID, n: int) -> None:
    """Record n successful generation calls today: past the old 10/day cap."""
    async with get_session_factory()() as s:
        s.add_all([
            LLMCall(user_id=user_id, function="generate_questions", model="claude-test",
                    input_tokens=0, output_tokens=0, latency_ms=0.0, cost_usd=0.0,
                    success=True, created_at=datetime.now(UTC))
            for _ in range(n)
        ])
        await s.commit()


async def _generate(client: AsyncClient, fx: dict[str, Any]) -> Any:
    with patch("api.routes.teacher_question_bank.schedule_generation_job"):
        return await client.post(
            f"/v1/teacher/courses/{fx['course_id']}/question-bank/generate",
            headers=auth_headers(fx["teacher_token"]),
            json={"count": 3, "assignment_id": str(fx["assignment_id"]),
                  "unit_id": str(fx["unit_id"]), "document_ids": [], "constraint": None},
        )


async def test_teacher_generates_past_the_old_daily_cap(client: AsyncClient) -> None:
    """No teacher tier: a teacher who already generated 20 times today
    (twice the old free cap, on a personal-classroom school that the cap
    used to apply to) still generates."""
    fx = await _teacher_with_course(kind=SCHOOL_KIND_INDIVIDUAL)
    await _log_generations(fx["teacher_id"], 20)
    r = await _generate(client, fx)
    assert r.status_code == 202, r.text


async def test_deactivated_school_teacher_cant_generate(client: AsyncClient) -> None:
    fx = await _teacher_with_course()
    await _deactivate(fx["school_id"])
    r = await _generate(client, fx)
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == ACCESS_ENDED


async def test_deactivated_school_teacher_is_refused_on_teacher_routes(client: AsyncClient) -> None:
    fx = await _teacher_with_course()
    headers = auth_headers(fx["teacher_token"])
    assert (await client.get("/v1/teacher/courses", headers=headers)).status_code == 200
    await _deactivate(fx["school_id"])
    for path in ("/v1/teacher/courses", f"/v1/teacher/courses/{fx['course_id']}"):
        r = await client.get(path, headers=headers)
        assert r.status_code == 403, (path, r.text)
        assert r.json()["detail"] == ACCESS_ENDED


async def test_me_says_when_a_teachers_school_access_ended(client: AsyncClient) -> None:
    """The web reads this flag to show the message in place of the portal.
    Only the teacher is flagged; a student at the same school isn't."""
    fx = await _teacher_with_course()
    me = await client.get("/v1/auth/me", headers=auth_headers(fx["teacher_token"]))
    assert me.status_code == 200
    assert me.json()["school_access_ended"] is False
    await _deactivate(fx["school_id"])
    me = await client.get("/v1/auth/me", headers=auth_headers(fx["teacher_token"]))
    assert me.status_code == 200
    assert me.json()["school_access_ended"] is True
    me = await client.get("/v1/auth/me", headers=auth_headers(fx["student_token"]))
    assert me.json()["school_access_ended"] is False
