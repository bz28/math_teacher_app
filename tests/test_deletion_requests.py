"""A school's student asks for deletion; one of their teachers decides
(api/routes/deletion_requests.py)."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import func, select, update

from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment
from api.models.course import CourseTeacher
from api.models.school import School
from api.models.session import Session
from api.models.user import User
from tests.conftest import auth_headers


async def _school_student(world: dict[str, Any], *, teaches: bool = True) -> None:
    """Put the world's student and teacher in a school, and make the teacher
    teach the student's course."""
    async with get_session_factory()() as s:
        school = School(name="Radnor High", contact_name="C", contact_email="c@school.com")
        s.add(school)
        await s.flush()
        await s.execute(
            update(User).where(User.id.in_([world["student_id"], world["teacher_id"]])).values(school_id=school.id)
        )
        if teaches:
            course_id = (await s.execute(
                select(Assignment.course_id).where(Assignment.id == world["assignment_id"])
            )).scalar_one()
            s.add(CourseTeacher(course_id=course_id, teacher_id=world["teacher_id"], role="owner"))
        s.add(Session(user_id=world["student_id"], problem="x+1=2", problem_type="linear", exchanges=[]))
        await s.commit()


async def _ask(client: AsyncClient, world: dict[str, Any]) -> int:
    r = await client.post("/v1/auth/account/deletion-request", headers=auth_headers(world["student_token"]))
    return r.status_code


async def _requests(client: AsyncClient, world: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get("/v1/teacher/deletion-requests", headers=auth_headers(world["teacher_token"]))
    assert r.status_code == 200, r.text
    return r.json()["requests"]


async def test_student_asks_and_teacher_approves(client: AsyncClient, world: dict[str, Any]) -> None:
    await _school_student(world)
    assert await _ask(client, world) == 204
    assert await _ask(client, world) == 204  # asking twice changes nothing
    me = await client.get("/v1/auth/me", headers=auth_headers(world["student_token"]))
    assert me.json()["deletion_requested_at"] is not None

    [req] = await _requests(client, world)
    assert req["student_id"] == str(world["student_id"])
    r = await client.post(f"/v1/teacher/deletion-requests/{world['student_id']}/approve",
                          headers=auth_headers(world["teacher_token"]))
    assert r.status_code == 204, r.text
    async with get_session_factory()() as s:
        assert await s.get(User, world["student_id"]) is None
        assert (await s.execute(select(Session).where(Session.user_id == world["student_id"]))).first() is None
        actions = (await s.execute(select(ActivityLog.action))).scalars().all()
    assert actions.count("account.deletion_request") == 1 and "account.deletion_approve" in actions


async def test_teacher_declines_and_the_student_can_ask_again(client: AsyncClient, world: dict[str, Any]) -> None:
    await _school_student(world)
    await _ask(client, world)
    r = await client.post(f"/v1/teacher/deletion-requests/{world['student_id']}/decline",
                          headers=auth_headers(world["teacher_token"]))
    assert r.status_code == 204
    assert await _requests(client, world) == []
    async with get_session_factory()() as s:
        assert await s.get(User, world["student_id"]) is not None
    assert await _ask(client, world) == 204
    assert len(await _requests(client, world)) == 1


async def test_only_the_students_own_teachers_see_or_decide(client: AsyncClient, world: dict[str, Any]) -> None:
    await _school_student(world, teaches=False)
    async with get_session_factory()() as s:  # an open request, from someone else's student
        await s.execute(update(User).where(User.id == world["student_id"]).values(deletion_requested_at=func.now()))
        await s.commit()
    assert await _requests(client, world) == []
    r = await client.post(f"/v1/teacher/deletion-requests/{world['student_id']}/approve",
                          headers=auth_headers(world["teacher_token"]))
    assert r.status_code == 404
    async with get_session_factory()() as s:
        assert await s.get(User, world["student_id"]) is not None


async def test_a_teacher_at_another_school_does_not_decide(client: AsyncClient, world: dict[str, Any]) -> None:
    # A section invite can enroll a school's student in another school's
    # course; that course's teacher must not erase the school's records.
    await _school_student(world)
    assert await _ask(client, world) == 204
    async with get_session_factory()() as s:
        other = School(name="Lower Merion", contact_name="L", contact_email="l@school.com")
        s.add(other)
        await s.flush()
        await s.execute(update(User).where(User.id == world["teacher_id"]).values(school_id=other.id))
        await s.commit()
    assert await _requests(client, world) == []
    r = await client.post(f"/v1/teacher/deletion-requests/{world['student_id']}/approve",
                          headers=auth_headers(world["teacher_token"]))
    assert r.status_code == 404
    async with get_session_factory()() as s:
        assert await s.get(User, world["student_id"]) is not None


async def test_a_request_nobody_could_decide_is_refused(client: AsyncClient, world: dict[str, Any]) -> None:
    await _school_student(world, teaches=False)
    assert await _ask(client, world) == 409
    async with get_session_factory()() as s:
        student = await s.get(User, world["student_id"])
        assert student is not None and student.deletion_requested_at is None


async def test_no_request_means_nothing_to_approve(client: AsyncClient, world: dict[str, Any]) -> None:
    await _school_student(world)
    r = await client.post(f"/v1/teacher/deletion-requests/{world['student_id']}/approve",
                          headers=auth_headers(world["teacher_token"]))
    assert r.status_code == 404


async def test_students_without_a_school_and_teachers_delete_themselves(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    assert await _ask(client, world) == 409  # the world's student has no school
    r = await client.post("/v1/auth/account/deletion-request", headers=auth_headers(world["teacher_token"]))
    assert r.status_code == 409
