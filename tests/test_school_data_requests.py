"""District data requests: export a school's (or one student's) data, and
erase a school at contract end (api/core/school_data.py)."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from api.core import photo_store
from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Submission
from api.models.course import Course
from api.models.llm_call import LLMCall
from api.models.school import School
from api.models.user import User
from tests.conftest import PAGE_PNG, auth_headers
from tests.test_admin_school_delete import _seed_full_school, _wipe


@pytest.fixture
def local_photos(tmp_path: Path) -> Iterator[Path]:
    photo_store.set_backend(photo_store.LocalBackend(root=tmp_path, base_url="http://test", secret="s"))
    try:
        yield tmp_path
    finally:
        photo_store.set_backend(None)


async def _seed_two_schools() -> tuple[dict, dict]:
    """Two full schools; the first one's submission has a stored photo and
    its AI call has text naming the student."""
    await _wipe()
    a, b = await _seed_full_school(), await _seed_full_school()
    async with get_session_factory()() as s:
        await s.execute(update(School).where(School.id == a["school_id"]).values(name="Erase Me High"))
        await s.execute(update(User).where(User.id == a["student_id"]).values(name="Ava Thompson"))
        sub = (await s.execute(select(Submission).where(Submission.student_id == a["student_id"]))).scalar_one()
        sub.files = await photo_store.store_pages(sub.id, [{"data": PAGE_PNG, "media_type": "image/png"}])
        await s.execute(update(LLMCall).where(LLMCall.school_id == a["school_id"])
                        .values(input_text="Grade Ava Thompson", output_text="ok"))
        await s.commit()
    return a, b


async def test_export_zip_has_the_schools_student_data(client: AsyncClient, local_photos: Path) -> None:
    a, b = await _seed_two_schools()
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export", headers=auth_headers(str(a["token"])))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"

    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert {"README.txt", "students.csv", "grades.csv", "submissions.json",
            "understanding_checks.json", "tutoring_sessions.json"} <= names
    students = z.read("students.csv").decode()
    assert "Ava Thompson" in students and str(b["student_id"]) not in students  # only this school
    [sub] = json.loads(z.read("submissions.json"))
    assert sub["student_name"] == "Ava Thompson" and len(sub["photos"]) == 1
    assert z.read(sub["photos"][0]) == (local_photos / _stored_key(local_photos)).read_bytes()

    async with get_session_factory()() as s:
        logged = (await s.execute(select(ActivityLog).where(ActivityLog.action == "school.export"))).scalars().all()
    assert len(logged) == 1


def _stored_key(root: Path) -> str:
    [path] = [p for p in root.rglob("*") if p.is_file()]
    return path.relative_to(root).as_posix()


async def test_export_one_student_and_refuse_outsiders(client: AsyncClient, local_photos: Path) -> None:
    a, b = await _seed_two_schools()
    url = f"/v1/admin/schools/{a['school_id']}/export"
    headers = auth_headers(str(a["token"]))
    r = await client.get(url, params={"student_id": str(a["student_id"])}, headers=headers)
    assert r.status_code == 200
    assert "Ava Thompson" in zipfile.ZipFile(io.BytesIO(r.content)).read("students.csv").decode()
    # Another school's student can't be exported through this school.
    r = await client.get(url, params={"student_id": str(b["student_id"])}, headers=headers)
    assert r.status_code == 404


async def test_erase_needs_the_exact_name(client: AsyncClient, local_photos: Path) -> None:
    a, _ = await _seed_two_schools()
    r = await client.post(f"/v1/admin/schools/{a['school_id']}/erase",
                          json={"confirm_name": "erase me high"}, headers=auth_headers(str(a["token"])))
    assert r.status_code == 400
    async with get_session_factory()() as s:
        assert await s.get(User, a["student_id"]) is not None


async def test_erase_deletes_everything_and_returns_a_record(client: AsyncClient, local_photos: Path) -> None:
    a, b = await _seed_two_schools()
    assert _stored_key(local_photos)  # one photo on disk before

    r = await client.post(f"/v1/admin/schools/{a['school_id']}/erase",
                          json={"confirm_name": "Erase Me High"}, headers=auth_headers(str(a["token"])))
    assert r.status_code == 200, r.text
    record = r.json()
    assert record["students_deleted"] == 1 and record["teachers_deleted"] == 1
    assert record["courses_deleted"] == 1 and record["submissions_deleted"] == 1
    assert record["photos_deleted"] == 1 and "Erase Me High" in record["statement"]

    assert not [p for p in local_photos.rglob("*") if p.is_file()]  # photo gone
    async with get_session_factory()() as s:
        assert await s.get(User, a["student_id"]) is None
        assert await s.get(User, a["teacher_id"]) is None
        assert (await s.execute(select(Course).where(Course.school_id == a["school_id"]))).first() is None
        school = await s.get(School, a["school_id"])
        assert school is not None and school.is_active is False  # kept, deactivated
        call = (await s.execute(select(LLMCall).where(LLMCall.school_id == a["school_id"]))).scalar_one()
        assert call.input_text is None and call.output_text is None
        assert call.user_id is None and call.submission_id is None and call.cost_usd == 0.01

        # The other school is untouched.
        assert await s.get(User, b["student_id"]) is not None
        other = (await s.execute(select(LLMCall).where(LLMCall.school_id == b["school_id"]))).scalar_one()
        assert other.user_id is not None
        assert (await s.execute(select(ActivityLog).where(ActivityLog.action == "school.erase"))).first()


async def test_erase_unknown_school_is_404(client: AsyncClient) -> None:
    a, _ = await _seed_two_schools()
    r = await client.post(f"/v1/admin/schools/{uuid.uuid4()}/erase",
                          json={"confirm_name": "x"}, headers=auth_headers(str(a["token"])))
    assert r.status_code == 404


async def test_export_survives_a_photo_missing_from_storage(client: AsyncClient, local_photos: Path) -> None:
    # One lost object must not sink a district's whole export; it's listed instead.
    a, _ = await _seed_two_schools()
    (local_photos / _stored_key(local_photos)).unlink()
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export", headers=auth_headers(str(a["token"])))
    assert r.status_code == 200, r.text
    assert 'filename="veradic-school-export.zip"' in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    [sub] = json.loads(z.read("submissions.json"))
    assert sub["photos"][0] not in z.namelist()
    assert "could not be read" in z.read("README.txt").decode()


async def test_export_leaves_no_temp_file_when_logging_fails(
    client: AsyncClient, local_photos: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The ZIP holds every student's data; a failure after it's built must not
    # leave it in the temp directory.
    import tempfile as tf

    from api.routes import admin_schools

    a, _ = await _seed_two_schools()
    # A private temp dir: other export tests on parallel workers can't
    # create or remove files in it between the two snapshots.
    own_tmp = local_photos / "tmp"
    own_tmp.mkdir()
    monkeypatch.setattr(tf, "tempdir", str(own_tmp))
    before = set(own_tmp.glob("veradic-export-*.zip"))

    async def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("audit log down")

    monkeypatch.setattr(admin_schools, "record_activity", boom)
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export", headers=auth_headers(str(a["token"])))
    assert r.status_code == 500
    assert set(own_tmp.glob("veradic-export-*.zip")) == before


async def test_export_fails_when_no_photo_can_be_read(client: AsyncClient, local_photos: Path) -> None:
    # Every fetch failing means storage is broken, not that photos are lost.
    a, _ = await _seed_two_schools()
    async with get_session_factory()() as s:
        sub = (await s.execute(select(Submission).where(Submission.student_id == a["student_id"]))).scalar_one()
        sub.files = await photo_store.store_pages(sub.id, [{"data": PAGE_PNG, "media_type": "image/png"}] * 3)
        await s.commit()
    elsewhere = local_photos / "elsewhere"
    photo_store.set_backend(photo_store.LocalBackend(root=elsewhere, base_url="http://test", secret="s"))
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export", headers=auth_headers(str(a["token"])))
    assert r.status_code == 500


async def test_export_skips_teacher_preview_students(client: AsyncClient, local_photos: Path) -> None:
    a, _ = await _seed_two_schools()
    async with get_session_factory()() as s:
        s.add(User(email=f"pv_{uuid.uuid4().hex[:6]}@t.com", password_hash="x", grade_level=8, role="student",
                   name="Teacher (Preview)", school_id=a["school_id"], preview_owner_id=a["teacher_id"]))
        await s.commit()
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export", headers=auth_headers(str(a["token"])))
    assert "Preview" not in zipfile.ZipFile(io.BytesIO(r.content)).read("students.csv").decode()


async def test_export_is_not_recompressed_and_refuses_preview_students(
    client: AsyncClient, local_photos: Path,
) -> None:
    a, _ = await _seed_two_schools()
    headers = {**auth_headers(str(a["token"])), "Accept-Encoding": "gzip"}
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export", headers=headers)
    assert r.status_code == 200 and r.headers.get("content-encoding") == "identity"
    async with get_session_factory()() as s:
        preview = User(email=f"pv_{uuid.uuid4().hex[:6]}@t.com", password_hash="x", grade_level=8, role="student",
                       name="Teacher (Preview)", school_id=a["school_id"], preview_owner_id=a["teacher_id"])
        s.add(preview)
        await s.commit()
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export",
                         params={"student_id": str(preview.id)}, headers=auth_headers(str(a["token"])))
    assert r.status_code == 404


async def _add_retake_and_reports(a: dict, b: dict) -> None:
    """A retake of the first school's submission (its replaced photo on disk),
    teacher reports filed from each school, one about the student filed
    with no school stamped, and one on the school's course by nobody left."""
    from datetime import UTC, datetime

    from api.models.assignment import SubmissionAttempt
    from api.models.teacher_report import TeacherReport

    async with get_session_factory()() as s:
        sub = (await s.execute(select(Submission).where(Submission.student_id == a["student_id"]))).scalar_one()
        course_id = (await s.execute(select(Course.id).where(Course.school_id == a["school_id"]))).scalar_one()
        old_photos = await photo_store.store_pages(sub.id, [{"data": PAGE_PNG, "media_type": "image/png"}])
        now = datetime.now(UTC)
        s.add(SubmissionAttempt(submission_id=sub.id, number=1, reason="retake", files=old_photos,
                                extraction_flag_note="it misread line 2", submitted_at=now, replaced_at=now))
        s.add_all([
            TeacherReport(teacher_id=a["teacher_id"], school_id=a["school_id"], kind="wrong_grade",
                          note="AI marked Ava's answer wrong", student_name="Ava Thompson"),
            TeacherReport(teacher_id=None, school_id=None, student_id=a["student_id"], kind="other",
                          student_name="Ava Thompson"),
            TeacherReport(teacher_id=b["teacher_id"], school_id=b["school_id"], kind="broken", note="other school"),
            TeacherReport(teacher_id=None, school_id=None, course_id=course_id, kind="course_only"),
        ])
        await s.commit()


async def test_export_covers_retakes_and_teacher_reports(client: AsyncClient, local_photos: Path) -> None:
    a, b = await _seed_two_schools()
    await _add_retake_and_reports(a, b)
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export", headers=auth_headers(str(a["token"])))
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    [attempt] = json.loads(z.read("earlier_attempts.json"))
    assert attempt["reason"] == "retake" and attempt["flag_note"] == "it misread line 2"
    assert len(attempt["photos"]) == 1 and attempt["photos"][0] in z.namelist()
    reports = json.loads(z.read("teacher_reports.json"))
    # Everything the erase deletes, and not the other school's.
    assert sorted(r["kind"] for r in reports) == ["course_only", "other", "wrong_grade"]

    # One student's export: only the reports about them.
    r = await client.get(f"/v1/admin/schools/{a['school_id']}/export",
                         params={"student_id": str(a["student_id"])}, headers=auth_headers(str(a["token"])))
    [about] = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("teacher_reports.json"))
    assert about["kind"] == "other"


async def test_erase_covers_retakes_and_teacher_reports(client: AsyncClient, local_photos: Path) -> None:
    from api.models.assignment import SubmissionAttempt
    from api.models.teacher_report import TeacherReport

    a, b = await _seed_two_schools()
    await _add_retake_and_reports(a, b)
    r = await client.post(f"/v1/admin/schools/{a['school_id']}/erase",
                          json={"confirm_name": "Erase Me High"}, headers=auth_headers(str(a["token"])))
    assert r.status_code == 200, r.text
    record = r.json()
    assert record["earlier_attempts_deleted"] == 1 and record["teacher_reports_deleted"] == 3
    assert record["photos_deleted"] == 2  # the live photo and the retake's replaced one
    assert not [p for p in local_photos.rglob("*") if p.is_file()]
    async with get_session_factory()() as s:
        assert (await s.execute(select(SubmissionAttempt))).first() is None
        [left] = (await s.execute(select(TeacherReport))).scalars().all()
        assert left.note == "other school"
