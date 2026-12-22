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
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, update

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.assignment import Assignment, SubmissionAttempt
from api.models.course import Course
from api.models.llm_call import LLMCall
from api.models.school import School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.session import Session
from api.models.student_record_access_log import StudentRecordAccessLog
from api.models.teacher_report import TeacherReport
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


# ── Reads that weren't logged at all ────────────────────────────────

async def test_teacher_opening_one_submission_is_logged(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    await _get(client, f"/v1/teacher/submissions/{w['submission_id']}", w["teacher_token"])
    [row] = await _rows(record_type="submission")
    assert row.accessor_user_id == w["teacher_id"]
    assert row.target_student_id == w["student_id"]
    assert row.record_id == w["submission_id"]
    assert row.school_id == w["school_id"]


async def test_teacher_opening_earlier_photos_is_logged(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    async with get_session_factory()() as s:
        s.add(SubmissionAttempt(
            submission_id=w["submission_id"], number=1, reason="retake",
            files=[], submitted_at=datetime.now(UTC), replaced_at=datetime.now(UTC),
        ))
        await s.commit()
    await _get(client, f"/v1/teacher/submissions/{w['submission_id']}/attempts/1/files", w["teacher_token"])
    [row] = await _rows(record_type="submission_photos")
    assert row.target_student_id == w["student_id"]
    assert row.school_id == w["school_id"]


async def test_a_missing_attempt_logs_nothing(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    """Nothing was disclosed, so nothing is logged."""
    w = school_world
    r = await client.get(
        f"/v1/teacher/submissions/{w['submission_id']}/attempts/9/files",
        headers=auth_headers(w["teacher_token"]),
    )
    assert r.status_code == 404
    assert await _rows(record_type="submission_photos") == []


async def test_teacher_homework_roster_is_logged_as_one_read(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    await _get(client, f"/v1/teacher/assignments/{w['assignment_id']}/submissions", w["teacher_token"])
    [row] = await _rows(record_type="submission_list")
    assert row.target_student_id is None
    assert row.record_id == w["assignment_id"]
    assert row.school_id == w["school_id"]


async def test_admin_teacher_submissions_page_is_logged(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    await _get(client, f"/v1/admin/users/{w['teacher_id']}/submissions", w["admin_token"])
    [row] = await _rows(record_type="teacher_submissions")
    assert row.record_id == w["teacher_id"]
    assert row.target_student_id == w["student_id"]
    assert row.school_id == w["school_id"]


def _call(**kw: Any) -> LLMCall:
    return LLMCall(
        function=kw.pop("function", "ai_grading"), model="claude-sonnet-4-6",
        input_tokens=1, output_tokens=1, latency_ms=1.0, cost_usd=0.0,
        input_text="the student's work", output_text="out", success=True, **kw,
    )


async def test_admin_ai_call_browsing_logs_each_student_on_the_page(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    """One row per student whose AI call text the page returned, under
    the call's school. Teacher calls are not a student's record."""
    w = school_world
    async with get_session_factory()() as s:
        s.add_all([
            # Two on the student's submission (one student, one row). The
            # call stamp is the caller's school when it ran, not the
            # course's: an unstamped call still lands in the course's school.
            _call(submission_id=w["submission_id"], user_id=w["student_id"], school_id=None),
            _call(submission_id=w["submission_id"], user_id=w["student_id"], school_id=w["school_id"]),
            # Made for the other student directly (their tutoring).
            _call(function="tutor", user_id=w["outsider_id"]),
            # A teacher's generation call.
            _call(function="generate_questions", user_id=w["teacher_id"], school_id=w["school_id"]),
        ])
        await s.commit()

    await _get(client, "/v1/admin/llm-calls", w["admin_token"])
    rows = await _rows(record_type="ai_call_text")
    assert sorted(((r.target_student_id, r.school_id) for r in rows), key=str) == sorted(
        [(w["student_id"], w["school_id"]), (w["outsider_id"], None)], key=str,
    )
    assert all(r.accessor_user_id == w["admin_id"] for r in rows)


async def test_admin_problem_reports_about_a_student_are_logged(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    """A report on a student's grade carries their name, both grades and
    the Workshop chat. The inbox logs each student on it; opening one
    logs that student. A report about no student logs nothing."""
    w = school_world
    async with get_session_factory()() as s:
        # Filed by a teacher whose own account has no school: the read
        # belongs to the school of the course the student's work is in.
        about = TeacherReport(
            teacher_id=w["teacher_id"], school_id=None, course_id=w["course_id"], kind="wrong_grade",
            student_id=w["student_id"], student_name="S", submission_id=w["submission_id"],
            ai_grade={"score": 2}, teacher_grade={"score": 4},
        )
        s.add_all([about, TeacherReport(teacher_id=w["teacher_id"], school_id=w["school_id"], kind="bug")])
        await s.commit()
        report_id = about.id

    await _get(client, "/v1/admin/reports", w["admin_token"], status="all")
    [listed] = await _rows(record_type="problem_report")
    assert (listed.target_student_id, listed.school_id, listed.record_id) == (w["student_id"], w["school_id"], None)

    await _get(client, f"/v1/admin/reports/{report_id}", w["admin_token"])
    rows = await _rows(record_type="problem_report")
    assert len(rows) == 2
    assert rows[1].record_id == report_id
    assert rows[1].target_student_id == w["student_id"]


# ── Cold-review round 1 ─────────────────────────────────────────────

async def test_admin_student_read_includes_a_school_the_student_left(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    """Removed from the class, the student keeps their submission there,
    and the admin's student page still shows it: that school's report
    must still show the read."""
    w = school_world
    async with get_session_factory()() as s:
        await s.execute(delete(SectionEnrollment).where(SectionEnrollment.student_id == w["student_id"]))
        await s.commit()
    await _get(client, f"/v1/admin/students/{w['student_id']}", w["admin_token"])
    [row] = await _rows(record_type="student_case_file")
    assert row.school_id == w["school_id"]


async def test_admin_trace_with_no_calls_still_logs_the_submission(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    """The trace's summary names the student with their grade even when no
    call is on the page."""
    w = school_world
    body = await _get(
        client, "/v1/admin/llm-calls", w["admin_token"],
        submission_id=str(w["submission_id"]), function="no_such_function",
    )
    assert body["calls"] == [] and body["submission"] is not None
    [row] = await _rows(record_type="submission_trace")
    assert (row.target_student_id, row.record_id, row.school_id) == (
        w["student_id"], w["submission_id"], w["school_id"],
    )


async def test_admin_teacher_submissions_logs_the_courses_school_not_the_teachers(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == w["teacher_id"]).values(school_id=None))
        await s.commit()
    await _get(client, f"/v1/admin/users/{w['teacher_id']}/submissions", w["admin_token"])
    [row] = await _rows(record_type="teacher_submissions")
    assert row.school_id == w["school_id"]


async def test_admin_school_page_is_a_school_wide_read(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    """Its roster carries each named student's average score."""
    w = school_world
    await _get(client, f"/v1/admin/schools/{w['school_id']}", w["admin_token"])
    [row] = await _rows(record_type="school_roster_grades")
    assert (row.target_student_id, row.school_id, row.record_id) == (None, w["school_id"], w["school_id"])


async def test_admin_teacher_submissions_page_with_nothing_shown_logs_nothing(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    w = school_world
    await _get(client, f"/v1/admin/users/{w['teacher_id']}/submissions", w["admin_token"], overridden_only="true")
    assert await _rows(record_type="teacher_submissions") == []


async def test_tutoring_call_text_lands_in_the_class_schools_report(
    client: AsyncClient, school_world: dict[str, Any],
) -> None:
    """A call stamped with the student's first school, made in a tutoring
    session in another school's class, is that class's school's record."""
    w = school_world
    first_school = await _school("First School")
    async with get_session_factory()() as s:
        section_id = (await s.execute(
            select(Section.id).where(Section.course_id == w["course_id"])
        )).scalar_one()
        sess = Session(user_id=w["student_id"], problem="p", problem_type="algebra", section_id=section_id)
        s.add(sess)
        await s.flush()
        s.add(_call(function="tutor", user_id=w["student_id"], session_id=sess.id, school_id=first_school))
        await s.commit()
    await _get(client, "/v1/admin/llm-calls", w["admin_token"], function="tutor")
    [row] = await _rows(record_type="ai_call_text")
    assert (row.target_student_id, row.school_id) == (w["student_id"], w["school_id"])
