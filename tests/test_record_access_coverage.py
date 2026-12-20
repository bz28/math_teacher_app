"""Who has looked at a student's records: every read is logged, under the right school.

A district asked who can access its students' data. The answer is the
student-record access log, and the district's copy is the timeline
filtered by its school. Two things make that answer true:

1. Every teacher and admin read of a student record writes a row. The
   teacher review page (one student's work, their earlier photos, the
   homework roster) and the admin AI-call browser used to write none.
2. Each row names the school whose record was read. Reads by Veradic
   admins (who have no school) and the teacher integrity panel used to
   write a NULL school, so they were missing from the district's report.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.assignment import Assignment
from api.models.course import Course
from api.models.school import School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.student_record_access_log import StudentRecordAccessLog
from api.models.user import User
from api.routes.school_student_practice import drain_integrity_background_tasks
from tests.conftest import PAGE_PNG, auth_headers


async def _school(name: str) -> uuid.UUID:
    async with get_session_factory()() as s:
        school = School(name=name, contact_name="C", contact_email=f"c_{uuid.uuid4().hex[:6]}@s.org")
        s.add(school)
        await s.commit()
        return school.id


@pytest.fixture
async def school_world(client: AsyncClient, world: dict[str, Any]) -> dict[str, Any]:
    """`world`, with its course and teacher in a school, an admin, and one
    handed-in submission."""
    school_id = await _school("Radnor High")
    async with get_session_factory()() as s:
        course_id = (await s.execute(
            select(Assignment.course_id).where(Assignment.id == world["assignment_id"])
        )).scalar_one()
        await s.execute(update(Course).where(Course.id == course_id).values(school_id=school_id))
        await s.execute(update(User).where(User.id == world["teacher_id"]).values(school_id=school_id))
        admin = User(
            email=f"admin_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
            grade_level=99, role="admin", name="Admin",
        )
        s.add(admin)
        await s.commit()
        admin_id = admin.id

    r = await client.post(
        f"/v1/school/student/homework/{world['assignment_id']}/submit",
        headers=auth_headers(world["student_token"]),
        json={"files": [PAGE_PNG]},
    )
    assert r.status_code == 200, r.text
    await drain_integrity_background_tasks()
    return {
        **world,
        "school_id": school_id,
        "course_id": course_id,
        "submission_id": uuid.UUID(r.json()["submission_id"]),
        "admin_id": admin_id,
        "admin_token": create_access_token(str(admin_id), "admin"),
    }


async def _rows(**where: Any) -> list[StudentRecordAccessLog]:
    async with get_session_factory()() as s:
        q = select(StudentRecordAccessLog)
        for col, val in where.items():
            q = q.where(getattr(StudentRecordAccessLog, col) == val)
        return list((await s.execute(q.order_by(StudentRecordAccessLog.accessed_at))).scalars().all())


async def _get(client: AsyncClient, url: str, token: str, **params: str) -> Any:
    r = await client.get(url, params=params, headers=auth_headers(token))
    assert r.status_code == 200, r.text
    return r.json()


# ── Every row names the school whose record was read ────────────────

async def test_admin_case_file_read_is_in_the_schools_report(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    await _get(client, f"/v1/admin/submissions/{w['submission_id']}/case", w["admin_token"])

    [row] = await _rows(record_type="submission_case")
    assert row.accessor_user_id == w["admin_id"]
    assert row.target_student_id == w["student_id"]
    # The admin has no school; the record does.
    assert row.school_id == w["school_id"]

    # And so the district's own report, the timeline scoped to its
    # school, shows the admin's read.
    timeline = await _get(
        client, "/v1/admin/audit-logs/timeline", w["admin_token"],
        school_id=str(w["school_id"]), facet="access",
    )
    assert [e["record_type"] for e in timeline["entries"]] == ["submission_case"]


async def test_admin_extraction_drill_in_names_the_school(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    await _get(client, f"/v1/admin/extraction-quality/{w['submission_id']}", w["admin_token"])
    [row] = await _rows(record_type="extraction_quality_drill_in")
    assert row.school_id == w["school_id"]


async def test_teacher_integrity_panel_names_the_school(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    await _get(client, f"/v1/teacher/integrity/submissions/{w['submission_id']}", w["teacher_token"])
    [row] = await _rows(record_type="integrity_submission")
    assert row.school_id == w["school_id"]


async def test_admin_student_read_is_logged_once_per_school(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    """A student in classes at two schools: the admin's read of the whole
    student is in both schools' reports."""
    w = school_world
    other_school = await _school("Holy Ghost Prep")
    async with get_session_factory()() as s:
        course = Course(name="Precalc", subject="math", school_id=other_school)
        s.add(course)
        await s.flush()
        section = Section(course_id=course.id, name="P3")
        s.add(section)
        await s.flush()
        s.add(SectionEnrollment(section_id=section.id, course_id=course.id, student_id=w["student_id"]))
        await s.commit()

    await _get(client, f"/v1/admin/students/{w['student_id']}", w["admin_token"])
    rows = await _rows(record_type="student_case_file")
    assert {r.school_id for r in rows} == {w["school_id"], other_school}
    assert all(r.target_student_id == w["student_id"] for r in rows)


async def test_admin_read_of_a_student_with_no_class_is_still_logged(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    await _get(client, f"/v1/admin/students/{w['outsider_id']}", w["admin_token"])
    [row] = await _rows(record_type="student_case_file")
    assert row.target_student_id == w["outsider_id"]
    assert row.school_id is None
