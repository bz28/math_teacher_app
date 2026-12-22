"""Every teacher and admin read is either logged as a student-record access, or says why not.

The access log only answers "who has seen this student's records" if no
read slips past it. Before this registry, the teacher review page and the
admin AI-call browser went unlogged because nothing noticed a
new read. A new GET under /teacher or /admin now fails this test until it
is put in one of the two lists below, which makes whoever adds it decide.

What counts as a student record here: a named student's grades, scores,
teacher notes, handed-in work or photos, understanding-check outcomes or
transcripts, or the text of AI calls made for them. A roster (names,
emails, enrollment) and counts are not logged, the same line the existing
logged reads draw.

`test_record_access_coverage.py` and the per-feature tests check that the
logged routes really write a row. `test_every_logged_read_survives_a_failed_log_write`
below checks that each one still answers when that write fails.
"""

import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text

from api.core.audit_log import log_student_record_access
from api.database import get_engine, get_session_factory
from api.main import app
from api.models.assignment import Assignment, AssignmentSection, SubmissionAttempt
from api.models.course import CourseTeacher
from api.models.section import Section
from api.models.student_record_access_log import StudentRecordAccessLog
from api.models.teacher_report import TeacherReport
from api.models.user import User
from tests.conftest import auth_headers
from tests.test_record_access_coverage import _call, school_world  # noqa: F401 — fixture

LOGGED = {
    "/v1/admin/extraction-quality/{submission_id}",
    "/v1/admin/llm-calls",
    "/v1/admin/reports",
    "/v1/admin/schools/{school_id}",
    "/v1/admin/schools/{school_id}/export",
    "/v1/admin/reports/{report_id}",
    "/v1/admin/students/{student_id}",
    "/v1/admin/students/{student_id}/submissions",
    "/v1/admin/submissions/{submission_id}/case",
    "/v1/admin/users/{teacher_id}/submissions",
    "/v1/teacher/assignments/{assignment_id}/practiced",
    "/v1/teacher/assignments/{assignment_id}/submissions",
    "/v1/teacher/courses/{course_id}/grades",
    "/v1/teacher/courses/{course_id}/grades/export.csv",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/gradebook",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/insights",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/context",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/grades",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/practice-activity",
    "/v1/teacher/integrity/submissions/{submission_id}",
    "/v1/teacher/submissions/{submission_id}",
    "/v1/teacher/submissions/{submission_id}/attempts/{number}/files",
}

NOT_A_STUDENT_RECORD = {
    "/v1/admin/activity": "the audit log itself",
    "/v1/admin/audit-logs/timeline": "the audit log itself",
    "/v1/admin/audit-logs/timeline/export.csv": "the audit log itself",
    "/v1/admin/assignments/{assignment_id}": "a homework as the teacher built it; no student work",
    "/v1/admin/blocked-submissions": "failed uploads by student: sizes and reasons, no work or grades",
    "/v1/admin/documents/{document_id}/content": "a teacher's course notes",
    "/v1/admin/extraction-quality": "reading-quality counts and unnamed cases",
    "/v1/admin/generation/jobs": "problem generation runs; teacher content",
    "/v1/admin/generation/jobs/{job_id}": "one generation run; teacher content",
    "/v1/admin/grading-quality": "grading accuracy counts",
    "/v1/admin/grading-quality/overrides": "unnamed AI-vs-teacher score pairs",
    "/v1/admin/llm-calls/attention": "failed-call counts and error messages",
    "/v1/admin/llm-calls/summary": "call counts and cost",
    "/v1/admin/llm-payloads/{payload_id}": "a shared system prompt or tool schema, not one student's",
    "/v1/admin/schools": "school list",
    "/v1/admin/schools/{school_id}/overview": "school usage counts",
    "/v1/admin/spend": "AI spend",
    "/v1/admin/unit-economics": "AI cost per unit",
    "/v1/admin/users": "account list (directory information)",
    "/v1/admin/users/{teacher_id}/assignments": "a teacher's homework list",
    "/v1/admin/users/{teacher_id}/students": "a teacher's roster (directory information)",
    "/v1/admin/users/{user_id}/delete-impact": "counts of what a delete would remove",
    "/v1/teacher/assignments": "the teacher's homework list",
    "/v1/teacher/assignments/{assignment_id}": "one homework as the teacher built it",
    "/v1/teacher/courses": "the teacher's courses",
    "/v1/teacher/courses/{course_id}": "one course",
    "/v1/teacher/courses/{course_id}/assignments": "a course's homework list",
    "/v1/teacher/courses/{course_id}/documents": "the teacher's notes",
    "/v1/teacher/courses/{course_id}/documents/{document_id}": "one of the teacher's notes",
    "/v1/teacher/courses/{course_id}/question-bank": "the teacher's problems",
    "/v1/teacher/courses/{course_id}/question-bank/generation-jobs/{job_id}": "a generation run",
    "/v1/teacher/courses/{course_id}/rubric": "the class's grading rules",
    "/v1/teacher/courses/{course_id}/sections": "sections and their rosters (directory information)",
    "/v1/teacher/courses/{course_id}/sections/{section_id}": "one section's roster (directory information)",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/invites": "pending invites",
    "/v1/teacher/courses/{course_id}/setup-status": "course setup checklist",
    "/v1/teacher/courses/{course_id}/submissions-inbox": "per-homework counts",
    "/v1/teacher/courses/{course_id}/units": "the course's units",
    "/v1/teacher/courses/{course_id}/visibility": "what students can see",
    "/v1/teacher/deletion-requests": "students asking to delete their accounts: name, email, when (directory information)",
    "/v1/teacher/drafts": "the teacher's unpublished homework",
    # Ben's call (open): each row names a student and whether their work
    # waits on the teacher, including "the understanding check is worth a
    # look". Not logged for now: it is the home page and carries no grade,
    # work or transcript.
    "/v1/teacher/needs-attention": "the teacher's to-do list: which work waits on them, no grades, work or transcripts",
    "/v1/teacher/rubric-sources": "the teacher's other classes' rules",
}


def _teacher_and_admin_reads() -> set[str]:
    paths = app.openapi()["paths"]
    return {p for p, ops in paths.items() if "get" in ops and ("/admin" in p or "/teacher" in p)}


def test_every_teacher_and_admin_read_is_classified() -> None:
    reads = _teacher_and_admin_reads()
    unclassified = reads - LOGGED - set(NOT_A_STUDENT_RECORD)
    assert not unclassified, (
        "New teacher/admin reads must be classified. If one returns a student's grades, "
        "work, photos, check results or AI call text, log it with log_student_record_access "
        f"and add it to LOGGED; otherwise add it to NOT_A_STUDENT_RECORD with why: {sorted(unclassified)}"
    )


def test_the_lists_name_only_real_routes_and_dont_overlap() -> None:
    reads = _teacher_and_admin_reads()
    assert not (LOGGED & set(NOT_A_STUDENT_RECORD))
    assert (LOGGED | set(NOT_A_STUDENT_RECORD)) <= reads, sorted((LOGGED | set(NOT_A_STUDENT_RECORD)) - reads)


# ── A failed log write never fails the read ─────────────────────────


def _logged_urls(w: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """A real URL and the reader's token for every route in LOGGED."""
    sub, st, c, sec = w["submission_id"], w["student_id"], w["course_id"], w["section_id"]
    t, a = w["teacher_token"], w["admin_token"]
    return {
        "/v1/admin/extraction-quality/{submission_id}": (f"/v1/admin/extraction-quality/{sub}", a),
        "/v1/admin/llm-calls": ("/v1/admin/llm-calls", a),
        "/v1/admin/reports": ("/v1/admin/reports?status=all", a),
        "/v1/admin/schools/{school_id}": (f"/v1/admin/schools/{w['school_id']}", a),
        "/v1/admin/schools/{school_id}/export": (f"/v1/admin/schools/{w['school_id']}/export", a),
        "/v1/admin/reports/{report_id}": (f"/v1/admin/reports/{w['report_id']}", a),
        "/v1/admin/students/{student_id}": (f"/v1/admin/students/{st}", a),
        "/v1/admin/students/{student_id}/submissions": (f"/v1/admin/students/{st}/submissions", a),
        "/v1/admin/submissions/{submission_id}/case": (f"/v1/admin/submissions/{sub}/case", a),
        "/v1/admin/users/{teacher_id}/submissions": (f"/v1/admin/users/{w['teacher_id']}/submissions", a),
        "/v1/teacher/assignments/{assignment_id}/practiced": (
            f"/v1/teacher/assignments/{w['practice_id']}/practiced", t,
        ),
        "/v1/teacher/assignments/{assignment_id}/submissions": (
            f"/v1/teacher/assignments/{w['assignment_id']}/submissions", t,
        ),
        "/v1/teacher/courses/{course_id}/grades": (f"/v1/teacher/courses/{c}/grades", t),
        "/v1/teacher/courses/{course_id}/grades/export.csv": (f"/v1/teacher/courses/{c}/grades/export.csv", t),
        "/v1/teacher/courses/{course_id}/sections/{section_id}/gradebook": (
            f"/v1/teacher/courses/{c}/sections/{sec}/gradebook", t,
        ),
        "/v1/teacher/courses/{course_id}/sections/{section_id}/insights": (
            f"/v1/teacher/courses/{c}/sections/{sec}/insights", t,
        ),
        "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/context": (
            f"/v1/teacher/courses/{c}/sections/{sec}/students/{st}/context", t),
        "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/grades": (
            f"/v1/teacher/courses/{c}/sections/{sec}/students/{st}/grades", t),
        "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/practice-activity": (
            f"/v1/teacher/courses/{c}/sections/{sec}/students/{st}/practice-activity", t),
        "/v1/teacher/integrity/submissions/{submission_id}": (f"/v1/teacher/integrity/submissions/{sub}", t),
        "/v1/teacher/submissions/{submission_id}": (f"/v1/teacher/submissions/{sub}", t),
        "/v1/teacher/submissions/{submission_id}/attempts/{number}/files": (
            f"/v1/teacher/submissions/{sub}/attempts/1/files", t),
    }


@pytest.fixture
async def every_record(school_world: dict[str, Any]) -> dict[str, Any]:  # noqa: F811
    """`school_world` with something behind every logged read: an earlier
    attempt, a report about the student, an AI call on their work, and a
    practice set published to their section. The teacher is on the
    course, which the course-scoped teacher reads check."""
    w = school_world
    async with get_session_factory()() as s:
        s.add(CourseTeacher(course_id=w["course_id"], teacher_id=w["teacher_id"], role="owner"))
        section_id = (await s.execute(
            select(Section.id).where(Section.course_id == w["course_id"])
        )).scalar_one()
        s.add(SubmissionAttempt(
            submission_id=w["submission_id"], number=1, reason="retake",
            files=[], submitted_at=datetime.now(UTC), replaced_at=datetime.now(UTC),
        ))
        report = TeacherReport(
            teacher_id=w["teacher_id"], school_id=w["school_id"], course_id=w["course_id"],
            kind="wrong_grade", student_id=w["student_id"], student_name="S",
            submission_id=w["submission_id"],
        )
        s.add(report)
        s.add(_call(submission_id=w["submission_id"], user_id=w["student_id"], school_id=w["school_id"]))
        practice = Assignment(
            course_id=w["course_id"], unit_ids=[w["unit_id"]], teacher_id=w["teacher_id"],
            title="Practice", type="practice", status="published",
            content={"problem_ids": [str(w["primary_id"])]},
        )
        s.add(practice)
        await s.flush()
        s.add(AssignmentSection(assignment_id=practice.id, section_id=section_id, published_at=datetime.now(UTC)))
        await s.commit()
        return {**w, "section_id": section_id, "report_id": report.id, "practice_id": practice.id}


@pytest.fixture
async def log_writes_fail() -> AsyncIterator[None]:
    """Every insert into the access log fails at the database, as a full
    disk or a lost connection would. NOT VALID leaves existing rows alone."""
    name = f"ck_test_break_{uuid.uuid4().hex[:8]}"
    async with get_engine().begin() as conn:
        # Fail fast rather than hang if something holds the table.
        await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        await conn.execute(text(
            f"ALTER TABLE student_record_access_log ADD CONSTRAINT {name} CHECK (false) NOT VALID"
        ))
    try:
        yield
    finally:
        async with get_engine().begin() as conn:
            await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            await conn.execute(text(f"ALTER TABLE student_record_access_log DROP CONSTRAINT {name}"))


@pytest.fixture
async def log_commits_fail() -> AsyncIterator[None]:
    """The insert succeeds but the COMMIT carrying it fails: a deferred
    constraint trigger raises at commit time, as a lost connection or a
    serialization failure would. The session is left unable to run SQL
    until it is rolled back."""
    suffix = uuid.uuid4().hex[:8]
    fn, trig = f"test_break_fn_{suffix}", f"test_break_trg_{suffix}"
    async with get_engine().begin() as conn:
        await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        await conn.execute(text(
            f"CREATE FUNCTION {fn}() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'access log commit refused'; END $$"
        ))
        await conn.execute(text(
            f"CREATE CONSTRAINT TRIGGER {trig} AFTER INSERT ON student_record_access_log "
            f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {fn}()"
        ))
    try:
        yield
    finally:
        async with get_engine().begin() as conn:
            await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            await conn.execute(text(f"DROP TRIGGER {trig} ON student_record_access_log"))
            await conn.execute(text(f"DROP FUNCTION {fn}()"))


async def _log_count() -> int:
    async with get_session_factory()() as s:
        return (await s.execute(select(func.count()).select_from(StudentRecordAccessLog))).scalar_one()


async def _log_ids() -> set[uuid.UUID]:
    async with get_session_factory()() as s:
        return set((await s.execute(select(StudentRecordAccessLog.id))).scalars().all())


def test_every_logged_read_has_a_url_below() -> None:
    """The failure test walks every route in LOGGED; a new one needs a URL here."""
    assert set(_logged_urls(dict.fromkeys(
        ("submission_id", "student_id", "course_id", "section_id", "teacher_token", "admin_token",
         "school_id", "report_id", "teacher_id", "practice_id", "assignment_id"), "x",
    ))) == LOGGED


async def test_every_logged_read_logs_when_the_write_works(
    client: AsyncClient, every_record: dict[str, Any],
) -> None:
    """The baseline for the failure test: each URL reaches its log call,
    and every row it writes is under the record's school."""
    w = every_record
    for route, (url, token) in _logged_urls(w).items():
        before = await _log_ids()
        r = await client.get(url, headers=auth_headers(token))
        assert r.status_code == 200, (route, r.text)
        async with get_session_factory()() as s:
            new = (await s.execute(
                select(StudentRecordAccessLog).where(StudentRecordAccessLog.id.not_in(before))
            )).scalars().all()
        assert new, route
        assert {row.school_id for row in new} == {w["school_id"]}, route


async def test_every_logged_read_survives_a_failed_log_write(
    client: AsyncClient, every_record: dict[str, Any], log_writes_fail: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failed access-log write is dropped and the read still answers,
    wherever in the handler the log call sits. The write runs in a
    savepoint, so it can't roll back or expire what the handler loaded;
    before that, Student Insights and the grades export 500'd here."""
    before = await _log_count()
    for route, (url, token) in _logged_urls(every_record).items():
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger="api.core.audit_log"):
            r = await client.get(url, headers=auth_headers(token))
        assert r.status_code == 200, (route, r.text)
        assert "Failed to log student record access" in caplog.text, route
    assert await _log_count() == before


async def test_a_failed_log_write_leaves_the_callers_session_alone(
    school_world: dict[str, Any], log_writes_fail: None,  # noqa: F811
) -> None:
    """The structural guarantee the route test relies on: a failed log
    write neither expires what the caller loaded (reading it again would
    raise MissingGreenlet in an async handler) nor poisons its session."""
    w = school_world
    async with get_session_factory()() as db:
        student = await db.get(User, w["student_id"])
        assert student is not None
        await log_student_record_access(
            db, accessor_user_id=w["admin_id"], accessor_role="admin",
            target_student_id=student.id, record_type="test", school_id=w["school_id"],
        )
        assert student.name  # still loaded, not expired
        assert (await db.execute(select(func.count()).select_from(User))).scalar_one() > 0


async def test_a_failed_commit_leaves_the_session_usable(
    school_world: dict[str, Any], log_commits_fail: None,  # noqa: F811
) -> None:
    """When the COMMIT itself fails, the helper resets the session, so a
    handler that queries after logging doesn't 500 on a dead transaction."""
    w = school_world
    async with get_session_factory()() as db:
        await log_student_record_access(
            db, accessor_user_id=w["admin_id"], accessor_role="admin",
            target_student_id=w["student_id"], record_type="test", school_id=w["school_id"],
        )
        assert (await db.execute(select(func.count()).select_from(User))).scalar_one() > 0
    assert await _log_count() == 0


async def test_every_logged_read_survives_a_failed_commit(
    client: AsyncClient, every_record: dict[str, Any], log_commits_fail: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The same sweep as above, with the commit failing instead of the
    insert: the reads that keep querying after their log call still answer."""
    for route, (url, token) in _logged_urls(every_record).items():
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger="api.core.audit_log"):
            r = await client.get(url, headers=auth_headers(token))
        assert r.status_code == 200, (route, r.text)
        assert "Failed to log student record access" in caplog.text, route
    assert await _log_count() == 0
