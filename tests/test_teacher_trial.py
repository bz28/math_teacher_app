"""Self-serve teacher trial: the clock, the caps, and the admin view.

api/core/teacher_trial.py, enforced from require_teacher (read-only after
the trial), create_section (class cap), and the student submit/retake
gates (expired trial, submission cap); api/routes/admin_trials.py.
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
from api.core.teacher_trial import (
    STUDENT_SUBMISSION_CAP_DETAIL,
    STUDENT_TRIAL_ENDED_DETAIL,
)
from api.database import get_session_factory
from api.models.assignment import Assignment
from api.models.course import Course, CourseTeacher
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.user import User
from tests.conftest import PAGE_PNG, auth_headers


async def _trial_teacher(
    *, ends_in: timedelta = timedelta(days=30), pro: bool = False,
) -> tuple[uuid.UUID, uuid.UUID, str]:
    """A self-serve teacher on a trial school; (user id, school id, token)."""
    tag = uuid.uuid4().hex[:8]
    async with get_session_factory()() as s:
        school = School(
            name=f"Trial {tag}'s classroom", kind=SCHOOL_KIND_INDIVIDUAL,
            contact_name="T", contact_email=f"trial_{tag}@t.com",
            trial_ends_at=datetime.now(UTC) + ends_in,
        )
        s.add(school)
        await s.flush()
        teacher = User(
            email=f"trial_{tag}@t.com", password_hash=hash_password("x"),
            grade_level=12, role="teacher", name="Trial Teacher", school_id=school.id,
            signup_school_name="Lincoln High",
            **({"subscription_tier": "pro", "subscription_status": "active"} if pro else {}),
        )
        s.add(teacher)
        await s.commit()
        return teacher.id, school.id, create_access_token(str(teacher.id), "teacher")


async def _course(client: AsyncClient, token: str) -> str:
    r = await client.post("/v1/teacher/courses", headers=auth_headers(token), json={"name": "Algebra"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def _add_section(client: AsyncClient, token: str, course_id: str) -> Any:
    return await client.post(
        f"/v1/teacher/courses/{course_id}/sections",
        headers=auth_headers(token), json={"name": f"P{uuid.uuid4().hex[:4]}"},
    )


async def _set_trial_end(school_id: uuid.UUID, ends_at: datetime) -> None:
    async with get_session_factory()() as s:
        school = await s.get(School, school_id)
        assert school is not None
        school.trial_ends_at = ends_at
        await s.commit()


# ── Status ──


async def test_trial_status_for_a_trial_teacher(client: AsyncClient) -> None:
    _, _, token = await _trial_teacher(ends_in=timedelta(days=41, hours=3))
    r = await client.get("/v1/teacher/trial", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_trial"] is True
    assert body["expired"] is False
    assert body["days_left"] == 42  # rounded up
    assert body["sections_used"] == 0
    assert body["sections_limit"] == settings.teacher_trial_max_sections
    assert body["submissions_limit"] == settings.teacher_trial_max_submissions


async def test_a_school_teacher_is_not_on_a_trial(client: AsyncClient) -> None:
    async with get_session_factory()() as s:
        school = School(name="Real School", contact_name="P", contact_email="p@real.org")
        s.add(school)
        await s.flush()
        t = User(
            email=f"real_{uuid.uuid4().hex[:6]}@real.org", password_hash="x",
            grade_level=12, role="teacher", name="R", school_id=school.id,
        )
        s.add(t)
        await s.commit()
        token = create_access_token(str(t.id), "teacher")
    r = await client.get("/v1/teacher/trial", headers=auth_headers(token))
    assert r.json()["is_trial"] is False
    # And no class cap applies to them.
    course_id = await _course(client, token)
    for _ in range(settings.teacher_trial_max_sections + 1):
        assert (await _add_section(client, token, course_id)).status_code == 201


# ── Expiry: read-only ──


async def test_an_ended_trial_is_read_only(client: AsyncClient) -> None:
    _, school_id, token = await _trial_teacher()
    course_id = await _course(client, token)
    await _set_trial_end(school_id, datetime.now(UTC) - timedelta(minutes=1))

    refused = await client.post("/v1/teacher/courses", headers=auth_headers(token), json={"name": "Geo"})
    assert refused.status_code == 402
    assert "free trial ended" in refused.json()["detail"]
    patch_refused = await client.patch(
        f"/v1/teacher/courses/{course_id}", headers=auth_headers(token), json={"name": "Renamed"},
    )
    assert patch_refused.status_code == 402

    # Everything they made is still theirs to see.
    courses = await client.get("/v1/teacher/courses", headers=auth_headers(token))
    assert courses.status_code == 200
    assert [c["id"] for c in courses.json()["courses"]] == [course_id]
    status = (await client.get("/v1/teacher/trial", headers=auth_headers(token))).json()
    assert status["expired"] is True and status["days_left"] == 0


async def test_a_paying_teacher_is_never_locked(client: AsyncClient) -> None:
    _, _, token = await _trial_teacher(ends_in=timedelta(days=-3), pro=True)
    r = await client.post("/v1/teacher/courses", headers=auth_headers(token), json={"name": "Geo"})
    assert r.status_code == 201
    assert (await client.get("/v1/teacher/trial", headers=auth_headers(token))).json()["is_trial"] is False


# ── Class cap ──


async def test_the_class_cap(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "teacher_trial_max_sections", 2)
    _, _, token = await _trial_teacher()
    first = await _course(client, token)
    second = await _course(client, token)
    assert (await _add_section(client, token, first)).status_code == 201
    assert (await _add_section(client, token, second)).status_code == 201
    # The cap counts classes across all their courses.
    over = await _add_section(client, token, first)
    assert over.status_code == 403
    body = over.json()
    assert "limit of 2 classes" in body["detail"]
    assert (body["error"], body["plan"], body["limit"], body["maximum"]) == ("plan_limit", "trial", "sections", 2)
    status = (await client.get("/v1/teacher/trial", headers=auth_headers(token))).json()
    assert status["sections_used"] == 2


# ── Students' turn-ins ──


async def _put_world_on_a_trial(world: dict[str, Any], *, ends_in: timedelta) -> uuid.UUID:
    """Move the `world` fixture's course and teacher onto a trial school."""
    async with get_session_factory()() as s:
        school = School(
            name="World trial", kind=SCHOOL_KIND_INDIVIDUAL, contact_name="T",
            contact_email="w@t.com", trial_ends_at=datetime.now(UTC) + ends_in,
        )
        s.add(school)
        await s.flush()
        assignment = await s.get(Assignment, world["assignment_id"])
        assert assignment is not None
        course = await s.get(Course, assignment.course_id)
        teacher = await s.get(User, world["teacher_id"])
        assert course is not None and teacher is not None
        course.school_id = school.id
        teacher.school_id = school.id
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        await s.commit()
        return school.id


async def _submit(client: AsyncClient, world: dict[str, Any]) -> Any:
    return await client.post(
        f"/v1/school/student/homework/{world['assignment_id']}/submit",
        headers=auth_headers(world["student_token"]),
        json={"files": [PAGE_PNG]},
    )


async def test_students_turn_in_during_a_trial(client: AsyncClient, world: dict[str, Any]) -> None:
    await _put_world_on_a_trial(world, ends_in=timedelta(days=10))
    r = await _submit(client, world)
    assert r.status_code == 200, r.text


async def test_students_cannot_turn_in_after_the_trial(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    await _put_world_on_a_trial(world, ends_in=timedelta(days=-1))
    r = await _submit(client, world)
    assert r.status_code == 403
    assert r.json()["detail"] == STUDENT_TRIAL_ENDED_DETAIL


async def test_the_submission_cap(
    client: AsyncClient, world: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "teacher_trial_max_submissions", 0)
    await _put_world_on_a_trial(world, ends_in=timedelta(days=10))
    r = await _submit(client, world)
    assert r.status_code == 403
    assert r.json()["detail"] == STUDENT_SUBMISSION_CAP_DETAIL


async def test_a_paying_teachers_class_takes_homework_after_the_trial(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    await _put_world_on_a_trial(world, ends_in=timedelta(days=-1))
    async with get_session_factory()() as s:
        teacher = await s.get(User, world["teacher_id"])
        assert teacher is not None
        teacher.subscription_tier = "pro"
        teacher.subscription_status = "active"
        await s.commit()
    assert (await _submit(client, world)).status_code == 200


# ── Admin ──


async def _admin_token() -> str:
    async with get_session_factory()() as s:
        admin = User(
            email=f"admin_{uuid.uuid4().hex[:6]}@veradic.com", password_hash="x",
            grade_level=12, role="admin", name="Ops",
        )
        s.add(admin)
        await s.commit()
        return create_access_token(str(admin.id), "admin")


async def test_admin_sees_trials_and_extends_one(client: AsyncClient) -> None:
    teacher_id, school_id, token = await _trial_teacher(ends_in=timedelta(days=-2))
    course_id = await _course_while_active(client, school_id, token)
    assert (await _add_section(client, token, course_id)).status_code == 402

    admin = await _admin_token()
    listing = await client.get("/v1/admin/trials", headers=auth_headers(admin))
    assert listing.status_code == 200, listing.text
    row = next(t for t in listing.json()["trials"] if t["school_id"] == str(school_id))
    assert row["teacher_id"] == str(teacher_id)
    assert row["teaches_at"] == "Lincoln High"
    assert row["state"] == "expired"
    assert row["sections"] == 0

    r = await client.post(
        f"/v1/admin/trials/{school_id}/extend", headers=auth_headers(admin), json={"days": 14},
    )
    assert r.status_code == 200, r.text
    # Counted from now, since the trial had already ended.
    ends = datetime.fromisoformat(r.json()["trial_ends_at"])
    assert abs((ends - (datetime.now(UTC) + timedelta(days=14))).total_seconds()) < 60
    assert (await _add_section(client, token, course_id)).status_code == 201


async def _course_while_active(client: AsyncClient, school_id: uuid.UUID, token: str) -> str:
    """Make a course, keeping whatever trial end the school had."""
    async with get_session_factory()() as s:
        ends = (await s.execute(select(School.trial_ends_at).where(School.id == school_id))).scalar_one()
    assert ends is not None
    await _set_trial_end(school_id, datetime.now(UTC) + timedelta(days=1))
    course_id = await _course(client, token)
    await _set_trial_end(school_id, ends)
    return course_id


async def test_trials_are_admin_only(client: AsyncClient) -> None:
    _, school_id, token = await _trial_teacher()
    assert (await client.get("/v1/admin/trials", headers=auth_headers(token))).status_code == 403
    r = await client.post(
        f"/v1/admin/trials/{school_id}/extend", headers=auth_headers(token), json={"days": 7},
    )
    assert r.status_code == 403
