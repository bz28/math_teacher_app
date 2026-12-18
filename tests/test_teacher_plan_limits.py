"""Self-serve plan limits: students on every enrollment path, and the paid
Teacher plan's own limits (1 class, 50 students, a monthly turn-in cap).

api/core/teacher_trial.py. A class or student limit answers with the
`plan_limit` body the teacher portal's limit dialog reads.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from api.config import settings
from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.section import Section
from api.models.user import User
from tests.conftest import PAGE_PNG, auth_headers
from tests.test_teacher_trial import _course, _put_world_on_a_trial, _trial_teacher


async def _student(name: str = "S") -> tuple[uuid.UUID, str, str]:
    email = f"stu_{uuid.uuid4().hex[:8]}@t.com"
    async with get_session_factory()() as s:
        u = User(email=email, password_hash=hash_password("x"), grade_level=8, role="student", name=name)
        s.add(u)
        await s.commit()
        return u.id, email, create_access_token(str(u.id), "student")


async def _class(client: AsyncClient, token: str, course_id: str) -> tuple[str, str]:
    r = await client.post(
        f"/v1/teacher/courses/{course_id}/sections", headers=auth_headers(token), json={"name": "P1"},
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"]), str(r.json()["join_code"])


async def _join(client: AsyncClient, token: str, code: str) -> Any:
    return await client.post("/v1/teacher/join", headers=auth_headers(token), json={"join_code": code})


# ── Student limit (free trial) ──


async def test_the_student_limit_on_join_codes(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "teacher_trial_max_students", 1)
    _, _, token = await _trial_teacher()
    course_a = await _course(client, token)
    course_b = await _course(client, token)
    _, code_a = await _class(client, token, course_a)
    _, code_b = await _class(client, token, course_b)

    _, _, first = await _student()
    assert (await _join(client, first, code_a)).status_code == 200
    # Already one of the teacher's students: a second class takes no new seat.
    assert (await _join(client, first, code_b)).status_code == 200

    _, _, second = await _student()
    r = await _join(client, second, code_a)
    assert r.status_code == 403
    body = r.json()
    assert body["error"] == "plan_limit" and body["limit"] == "students" and body["maximum"] == 1
    assert "Let your teacher know" in body["detail"]  # written to the student

    status = (await client.get("/v1/teacher/trial", headers=auth_headers(token))).json()
    assert status["students_used"] == 1 and status["students_limit"] == 1


async def test_the_student_limit_when_the_teacher_adds_someone(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "teacher_trial_max_students", 1)
    _, _, token = await _trial_teacher()
    course_id = await _course(client, token)
    section_id, code = await _class(client, token, course_id)
    _, _, first = await _student()
    assert (await _join(client, first, code)).status_code == 200

    _, email, _ = await _student()
    for invitee in (email, f"new_{uuid.uuid4().hex[:6]}@t.com"):  # existing account, then none yet
        r = await client.post(
            f"/v1/teacher/courses/{course_id}/sections/{section_id}/invites",
            headers=auth_headers(token), json={"email": invitee},
        )
        assert r.status_code == 403, r.text
        assert r.json()["error"] == "plan_limit"
        assert "You've reached your free trial's limit of 1 student" in r.json()["detail"]


async def test_the_student_limit_at_signup(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "teacher_trial_max_students", 0)
    _, _, token = await _trial_teacher()
    course_id = await _course(client, token)
    _, code = await _class(client, token, course_id)
    email = f"signup_{uuid.uuid4().hex[:6]}@t.com"
    r = await client.post("/v1/auth/register", json={
        "email": email, "password": "StrongPass1", "name": "New", "grade_level": 9, "join_code": code,
    })
    assert r.status_code == 403
    assert r.json()["error"] == "plan_limit"
    async with get_session_factory()() as s:
        assert (await s.execute(select(User).where(User.email == email))).scalar_one_or_none() is None


async def test_school_teachers_have_no_student_limit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api.models.school import School

    monkeypatch.setattr(settings, "teacher_trial_max_students", 0)
    async with get_session_factory()() as s:
        school = School(name="Real", contact_name="P", contact_email="p@real.org")
        s.add(school)
        await s.flush()
        t = User(
            email=f"real_{uuid.uuid4().hex[:6]}@real.org", password_hash="x",
            grade_level=12, role="teacher", name="R", school_id=school.id,
        )
        s.add(t)
        await s.commit()
        token = create_access_token(str(t.id), "teacher")
    course_id = await _course(client, token)
    _, code = await _class(client, token, course_id)
    _, _, student = await _student()
    assert (await _join(client, student, code)).status_code == 200


# ── The paid Teacher plan ──


async def test_the_teacher_plan_limits(client: AsyncClient) -> None:
    """Defaults: 1 class and 50 students, turn-ins counted per month, no clock."""
    _, _, token = await _trial_teacher(ends_in=timedelta(days=-10), pro=True)
    status = (await client.get("/v1/teacher/trial", headers=auth_headers(token))).json()
    assert status["plan"] == "teacher" and status["is_trial"] is False and status["expired"] is False
    assert status["sections_limit"] == settings.teacher_plan_max_sections == 1
    assert status["students_limit"] == settings.teacher_plan_max_students == 50
    assert status["submissions_monthly"] is True
    assert status["plan_price_usd_month"] == settings.teacher_plan_price_usd_month == 29
    assert status["teacher_plan"] == {
        "price_usd_month": 29, "sections": 1, "students": 50,
        "submissions_per_month": settings.teacher_plan_max_submissions_per_month,
    }

    course_id = await _course(client, token)
    await _class(client, token, course_id)
    r = await client.post(
        f"/v1/teacher/courses/{course_id}/sections", headers=auth_headers(token), json={"name": "P2"},
    )
    assert r.status_code == 403
    body = r.json()
    assert (body["error"], body["plan"], body["limit"], body["maximum"]) == ("plan_limit", "teacher", "sections", 1)
    assert "Teacher plan's limit of 1 class" in body["detail"]


async def test_the_teacher_plan_51st_student(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "teacher_plan_max_students", 2)
    _, _, token = await _trial_teacher(pro=True)
    course_id = await _course(client, token)
    _, code = await _class(client, token, course_id)
    for _ in range(2):
        _, _, st = await _student()
        assert (await _join(client, st, code)).status_code == 200
    _, _, third = await _student()
    r = await _join(client, third, code)
    assert r.status_code == 403
    assert (r.json()["plan"], r.json()["limit"]) == ("teacher", "students")


async def test_the_teacher_plan_monthly_turn_in_limit(
    client: AsyncClient, world: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api.models.assignment import Submission

    await _put_world_on_a_trial(world, ends_in=timedelta(days=-1))
    async with get_session_factory()() as s:
        teacher = await s.get(User, world["teacher_id"])
        assert teacher is not None
        teacher.subscription_tier = "pro"
        teacher.subscription_status = "active"
        await s.commit()
    monkeypatch.setattr(settings, "teacher_plan_max_submissions_per_month", 1)

    submit = lambda: client.post(  # noqa: E731
        f"/v1/school/student/homework/{world['assignment_id']}/submit",
        headers=auth_headers(world["student_token"]), json={"files": [PAGE_PNG]},
    )
    assert (await submit()).status_code == 200
    # Last month's turn-in doesn't count against this month.
    async with get_session_factory()() as s:
        sub = (await s.execute(select(Submission).where(Submission.student_id == world["student_id"]))).scalar_one()
        sub.submitted_at = datetime.now(UTC).replace(day=1) - timedelta(days=2)
        await s.commit()
    status = (await client.get("/v1/teacher/trial", headers=auth_headers(world["teacher_token"]))).json()
    assert status["submissions_used"] == 0
    # This month's one is.
    async with get_session_factory()() as s:
        sub = (await s.execute(select(Submission).where(Submission.student_id == world["student_id"]))).scalar_one()
        sub.submitted_at = datetime.now(UTC)
        await s.commit()
    status = (await client.get("/v1/teacher/trial", headers=auth_headers(world["teacher_token"]))).json()
    assert status["submissions_used"] == 1


async def test_sections_are_counted_across_courses_for_the_plan(client: AsyncClient) -> None:
    _, school_id, token = await _trial_teacher(pro=True)
    first = await _course(client, token)
    second = await _course(client, token)
    await _class(client, token, first)
    r = await client.post(
        f"/v1/teacher/courses/{second}/sections", headers=auth_headers(token), json={"name": "P1"},
    )
    assert r.status_code == 403
    async with get_session_factory()() as s:
        from api.models.course import Course

        n = len((await s.execute(
            select(Section.id).join(Course, Course.id == Section.course_id).where(Course.school_id == school_id)
        )).all())
    assert n == 1
