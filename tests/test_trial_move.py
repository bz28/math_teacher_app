"""Moving a trial teacher, with their classes, students and data, into a
paying school (api/services/trial_move.py, POST /admin/trials/{id}/move),
and the personal-email flag on the Trials list."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from api.core.auth import hash_password
from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, Submission
from api.models.course import Course
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.user import User
from tests.conftest import PAGE_PNG, auth_headers
from tests.test_teacher_trial import _admin_token, _put_world_on_a_trial, _trial_teacher


async def _partner_school(*, active: bool = True, kind: str = "institutional") -> uuid.UUID:
    async with get_session_factory()() as s:
        school = School(
            name=f"Lincoln High {uuid.uuid4().hex[:4]}", contact_name="P", contact_email="p@lincoln.org",
            is_active=active, kind=kind,
        )
        s.add(school)
        await s.commit()
        return school.id


async def test_moving_a_trial_brings_everything_into_the_school(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    trial_id = await _put_world_on_a_trial(world, ends_in=timedelta(days=-2))
    async with get_session_factory()() as s:
        student = await s.get(User, world["student_id"])
        assert student is not None
        student.school_id = trial_id  # stamped when they joined the class
        await s.commit()
    # A turn-in from during the trial (before it ended), so there's work to carry.
    async with get_session_factory()() as s:
        school = await s.get(School, trial_id)
        assert school is not None
        ends = school.trial_ends_at
        school.trial_ends_at = ends + timedelta(days=10) if ends else None
        await s.commit()
    r = await client.post(
        f"/v1/school/student/homework/{world['assignment_id']}/submit",
        headers=auth_headers(world["student_token"]), json={"files": [PAGE_PNG]},
    )
    assert r.status_code == 200, r.text
    async with get_session_factory()() as s:
        school = await s.get(School, trial_id)
        assert school is not None
        school.trial_ends_at = ends
        await s.commit()

    target_id = await _partner_school()
    admin = await _admin_token()
    r = await client.post(
        f"/v1/admin/trials/{trial_id}/move", headers=auth_headers(admin), json={"school_id": str(target_id)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["teachers"], body["students"], body["courses"]) == (1, 1, 1)
    assert body["teacher_plan_still_billing"] is False

    async with get_session_factory()() as s:
        teacher = await s.get(User, world["teacher_id"])
        student = await s.get(User, world["student_id"])
        assignment = await s.get(Assignment, world["assignment_id"])
        assert teacher is not None and student is not None and assignment is not None
        course = await s.get(Course, assignment.course_id)
        old = await s.get(School, trial_id)
        assert course is not None and old is not None
        assert teacher.school_id == student.school_id == course.school_id == target_id
        assert old.is_active is False and old.notes and "Moved to" in old.notes
        # The homework and its turn-in came along untouched.
        assert (await s.execute(
            select(Submission.id).where(Submission.assignment_id == assignment.id)
        )).scalar_one_or_none() is not None
        log = (await s.execute(
            select(ActivityLog).where(ActivityLog.action == "user.trial_move")
        )).scalars().all()
        assert any(str(row.target_id) == str(trial_id) for row in log)

    # Out of the trial: no clock, no limits, writes work again.
    status = (await client.get("/v1/teacher/trial", headers=auth_headers(world["teacher_token"]))).json()
    assert status["is_trial"] is False and status["plan"] is None
    renamed = await client.patch(
        f"/v1/teacher/courses/{assignment.course_id}", headers=auth_headers(world["teacher_token"]),
        json={"name": "Algebra 1 (Lincoln)"},
    )
    assert renamed.status_code == 200, renamed.text
    # And it's off the Trials list; a second move finds nothing to move.
    listing = (await client.get("/v1/admin/trials", headers=auth_headers(admin))).json()
    assert all(t["school_id"] != str(trial_id) for t in listing["trials"])
    again = await client.post(
        f"/v1/admin/trials/{trial_id}/move", headers=auth_headers(admin), json={"school_id": str(target_id)},
    )
    assert again.status_code == 409


async def test_a_move_only_lands_in_an_active_partner_school(client: AsyncClient) -> None:
    _, trial_id, _ = await _trial_teacher()
    admin = await _admin_token()
    for target in (
        await _partner_school(active=False),
        await _partner_school(kind=SCHOOL_KIND_INDIVIDUAL),
    ):
        r = await client.post(
            f"/v1/admin/trials/{trial_id}/move", headers=auth_headers(admin), json={"school_id": str(target)},
        )
        assert r.status_code == 400, r.text
    async with get_session_factory()() as s:
        school = await s.get(School, trial_id)
        assert school is not None and school.is_active is True


async def test_a_move_flags_a_teacher_plan_still_billing(client: AsyncClient) -> None:
    teacher_id, trial_id, _ = await _trial_teacher(pro=True)
    async with get_session_factory()() as s:
        t = await s.get(User, teacher_id)
        assert t is not None
        t.stripe_subscription_id = "sub_test_123"
        await s.commit()
    target = await _partner_school()
    r = await client.post(
        f"/v1/admin/trials/{trial_id}/move", headers=auth_headers(await _admin_token()),
        json={"school_id": str(target)},
    )
    assert r.status_code == 200
    assert r.json()["teacher_plan_still_billing"] is True


async def test_moving_is_admin_only(client: AsyncClient) -> None:
    _, trial_id, token = await _trial_teacher()
    target = await _partner_school()
    r = await client.post(
        f"/v1/admin/trials/{trial_id}/move", headers=auth_headers(token), json={"school_id": str(target)},
    )
    assert r.status_code == 403


async def test_personal_emails_are_flagged_not_refused(client: AsyncClient) -> None:
    async with get_session_factory()() as s:
        ids = []
        for email in (f"teach{uuid.uuid4().hex[:5]}@Gmail.com", f"t{uuid.uuid4().hex[:5]}@lincolnhs.org"):
            school = School(
                name="c", kind=SCHOOL_KIND_INDIVIDUAL, contact_name="c", contact_email=email,
                trial_ends_at=datetime.now(UTC) + timedelta(days=9),
            )
            s.add(school)
            await s.flush()
            s.add(User(
                email=email, password_hash=hash_password("x"), grade_level=12,
                role="teacher", name="T", school_id=school.id,
            ))
            ids.append(str(school.id))
        await s.commit()
    listing = (await client.get("/v1/admin/trials", headers=auth_headers(await _admin_token()))).json()
    flags = {t["school_id"]: t["personal_email"] for t in listing["trials"]}
    assert flags[ids[0]] is True and flags[ids[1]] is False
