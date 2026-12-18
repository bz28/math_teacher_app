"""A district's data, handed back or erased, as its data agreement requires.

The PA student data privacy agreement (NDPA 2.2, 4.6) has two obligations
this module meets, both run by Veradic staff from the admin dashboard
when a district asks:

* **Export** (`build_export`): a ZIP of a school's student data, or one
  student's (a parent's request reaches us through the school).
* **Erase** (`erase_school`): delete every student and teacher account in
  the school, every course and everything under it (sections, homework,
  submissions with their earlier attempts, grades, understanding checks),
  their homework photos, the teachers' problem reports, and the text of
  the school's AI call log. The school record itself is kept,
  deactivated, as the customer record and for cost history; the existing
  "Delete school" button removes it.

Erase is not the existing school delete, which deliberately *detaches*
(students, courses and grades survive with no school). This is the
contract-end deletion, and it can't be undone.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import tempfile
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from api.core import photo_store
from api.core.deidentify import deidentify_llm_calls, erase_user_content
from api.models.assignment import Assignment, Submission, SubmissionAttempt, SubmissionGrade
from api.models.course import Course
from api.models.integrity_check import IntegrityCheckSubmission, IntegrityConversationTurn
from api.models.llm_call import LLMCall
from api.models.school import School
from api.models.session import Session
from api.models.teacher_invite import TeacherInvite
from api.models.teacher_report import TeacherReport
from api.models.user import User


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _csv(rows: list[dict[str, Any]], fields: list[str]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


async def build_export(
    db: AsyncSession, school: School, student_id: uuid.UUID | None = None,
) -> str:
    """A ZIP of the school's student data, or one student's, as a temp file path
    the caller must delete.

    students.csv, grades.csv, submissions.json (what the AI read from the
    handwriting, the answers, the grade and the teacher's notes),
    earlier_attempts.json (turn-ins a retake or a reopen replaced, with the
    grade and understanding check each had), understanding_checks.json (the
    full conversations), tutoring_sessions.json, teacher_reports.json (the
    teachers' "report a problem" notes about this school's work) and photos/.
    """
    # A teacher's preview "student" is the teacher's own sandbox, not a student.
    student_filter = [User.school_id == school.id, User.role == "student", User.preview_owner_id.is_(None)]
    if student_id is not None:
        student_filter.append(User.id == student_id)
    students = (await db.execute(select(User).where(*student_filter).order_by(User.name))).scalars().all()
    names = {s.id: s.name for s in students}
    ids = list(names)

    rows = (await db.execute(
        select(Submission, Assignment.title, SubmissionGrade)
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .outerjoin(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
        .where(Submission.student_id.in_(ids))
        .options(undefer(Submission.files))  # deferred + raiseload on the model
        .order_by(Submission.submitted_at)
    )).all()

    checks = (await db.execute(
        select(IntegrityCheckSubmission).where(
            IntegrityCheckSubmission.submission_id.in_([sub.id for sub, _, _ in rows]))
    )).scalars().all()
    turns = (await db.execute(
        select(IntegrityConversationTurn)
        .where(IntegrityConversationTurn.integrity_check_submission_id.in_([c.id for c in checks]))
        .order_by(IntegrityConversationTurn.ordinal)
    )).scalars().all()
    sessions = (await db.execute(
        select(Session).where(Session.user_id.in_(ids)).order_by(Session.created_at)
    )).scalars().all()
    attempts = (await db.execute(
        select(SubmissionAttempt)
        .where(SubmissionAttempt.submission_id.in_([sub.id for sub, _, _ in rows]))
        .options(undefer(SubmissionAttempt.files), undefer(SubmissionAttempt.extraction),
                 undefer(SubmissionAttempt.extraction_edits), undefer(SubmissionAttempt.integrity))
        .order_by(SubmissionAttempt.submission_id, SubmissionAttempt.number)
    )).scalars().all()
    reports = (await db.execute(
        select(TeacherReport).where(_reports_of(school, ids, student_id is None))
        .order_by(TeacherReport.created_at)
    )).scalars().all()

    grades_csv: list[dict[str, Any]] = []
    submissions: list[dict[str, Any]] = []
    photos: list[tuple[str, dict[str, Any]]] = []
    for sub, title, grade in rows:
        student = names[sub.student_id]
        grades_csv.append({
            "student_id": str(sub.student_id), "student_name": student, "assignment": title,
            "submitted_at": _iso(sub.submitted_at),
            "final_score": grade.final_score if grade else None,
            "teacher_score": grade.teacher_score if grade else None,
            "ai_score": grade.ai_score if grade else None,
            "published_score": grade.published_final_score if grade else None,
            "teacher_notes": grade.teacher_notes if grade else None,
        })
        sub_photos = []
        for n, entry in enumerate(sub.files or [], start=1):
            ext = str(entry.get("media_type") or "image/jpeg").rsplit("/", 1)[-1]
            path = f"photos/{sub.student_id}/{sub.id}-{n}.{ext}"
            photos.append((path, entry))
            sub_photos.append(path)
        submissions.append({
            "submission_id": str(sub.id), "student_id": str(sub.student_id), "student_name": student,
            "assignment": title, "status": sub.status, "submitted_at": _iso(sub.submitted_at),
            "photos": sub_photos, "extraction": sub.extraction, "final_answers": sub.final_answers,
            "grade": None if grade is None else {
                "final_score": grade.final_score, "teacher_score": grade.teacher_score,
                "ai_score": grade.ai_score, "teacher_notes": grade.teacher_notes,
                "breakdown": grade.breakdown,
            },
        })

    titles = {sub.id: title for sub, title, _ in rows}
    owners = {sub.id: sub.student_id for sub, _, _ in rows}
    attempts_out: list[dict[str, Any]] = []
    for a in attempts:
        owner = owners[a.submission_id]
        attempt_photos = []
        for n, entry in enumerate(a.files or [], start=1):
            ext = str(entry.get("media_type") or "image/jpeg").rsplit("/", 1)[-1]
            path = f"photos/{owner}/{a.submission_id}-attempt{a.number}-{n}.{ext}"
            photos.append((path, entry))
            attempt_photos.append(path)
        attempts_out.append({
            "submission_id": str(a.submission_id), "student_id": str(owner),
            "student_name": names[owner], "assignment": titles[a.submission_id],
            "attempt": a.number, "reason": a.reason, "submitted_at": _iso(a.submitted_at),
            "replaced_at": _iso(a.replaced_at), "photos": attempt_photos,
            "extraction": a.extraction, "extraction_edits": a.extraction_edits,
            "flag_note": a.extraction_flag_note, "grade": a.grade, "understanding_check": a.integrity,
        })
    reports_out = [{
        "report_id": str(r.id), "created_at": _iso(r.created_at), "kind": r.kind, "note": r.note,
        "teacher_name": r.teacher_name, "student_name": r.student_name,
        "course": r.course_name, "assignment": r.assignment_title,
        "problem": r.problem_question, "ai_grade": r.ai_grade, "teacher_grade": r.teacher_grade,
        "status": r.status, "resolution_note": r.resolution_note, "resolved_at": _iso(r.resolved_at),
    } for r in reports]

    turns_by_check: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for t in turns:
        turns_by_check.setdefault(t.integrity_check_submission_id, []).append(
            {"role": t.role, "content": t.content})
    checks_out = [{
        "submission_id": str(c.submission_id), "status": c.status, "disposition": c.disposition,
        "summary": c.overall_summary, "conversation": turns_by_check.get(c.id, []),
    } for c in checks]
    sessions_out = [{
        "student_id": str(s.user_id), "student_name": names.get(s.user_id) if s.user_id else None,
        "problem": s.problem, "started_at": _iso(s.created_at), "conversation": s.exchanges,
    } for s in sessions]

    # Built off the event loop in one worker thread, into a temporary file,
    # so neither memory nor other requests suffer. Photos are fetched a few at
    # a time and stored uncompressed (JPEG/PNG don't shrink). A photo missing
    # from storage is listed in the README instead of failing the export; if
    # every one of several photos fails, storage itself is broken and the
    # export fails.
    files = {
        "students.csv": _csv(
            [{"student_id": str(s.id), "name": s.name, "email": s.email, "grade_level": s.grade_level,
              "joined_at": _iso(s.created_at)} for s in students],
            ["student_id", "name", "email", "grade_level", "joined_at"]),
        "grades.csv": _csv(grades_csv, [
            "student_id", "student_name", "assignment", "submitted_at", "final_score",
            "teacher_score", "ai_score", "published_score", "teacher_notes"]),
        "submissions.json": json.dumps(submissions, indent=2, default=str),
        "earlier_attempts.json": json.dumps(attempts_out, indent=2, default=str),
        "teacher_reports.json": json.dumps(reports_out, indent=2, default=str),
        "understanding_checks.json": json.dumps(checks_out, indent=2, default=str),
        "tutoring_sessions.json": json.dumps(sessions_out, indent=2, default=str),
    }
    header = [
        f"Student data export for {school.name}",
        f"Generated {datetime.now(UTC).isoformat()} by Veradic",
        f"Students: {len(students)}; submissions: {len(submissions)}; "
        f"earlier attempts: {len(attempts_out)}; teacher reports: {len(reports_out)}",
    ]
    return await asyncio.to_thread(_write_zip, files, photos, header)


def _reports_of(school: School, student_ids: list[uuid.UUID], whole_school: bool) -> Any:
    """The teacher reports that are this school's data. For one student,
    only the reports about them; for the school, also every report filed
    from it, by its teachers, or on its courses. Export and erase both read
    this, so nothing is erased that the school wasn't handed."""
    about = TeacherReport.student_id.in_(student_ids)
    if not whole_school:
        return about
    teachers = select(User.id).where(User.school_id == school.id)
    courses = select(Course.id).where(Course.school_id == school.id)
    return or_(
        about, TeacherReport.school_id == school.id,
        TeacherReport.teacher_id.in_(teachers), TeacherReport.course_id.in_(courses),
    )


_PHOTO_FETCH_BATCH = 8


def _write_zip(files: dict[str, str], photos: list[tuple[str, dict[str, Any]]], header: list[str]) -> str:
    fd, path = tempfile.mkstemp(prefix="veradic-export-", suffix=".zip")
    os.close(fd)
    missing: list[str] = []

    def fetch(entry: dict[str, Any]) -> bytes | None:
        try:
            return photo_store.backend().get(entry["key"])
        except Exception:  # noqa: BLE001 - one lost object must not sink the export
            return None

    try:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z, ThreadPoolExecutor(_PHOTO_FETCH_BATCH) as pool:
            for name, text in files.items():
                z.writestr(name, text)
            for start in range(0, len(photos), _PHOTO_FETCH_BATCH):
                batch = photos[start:start + _PHOTO_FETCH_BATCH]
                for (zip_path, _), data in zip(batch, pool.map(fetch, [e for _, e in batch]), strict=True):
                    if data is None:
                        missing.append(zip_path)
                    else:
                        z.writestr(zip_path, data, compress_type=zipfile.ZIP_STORED)
            if len(photos) >= 3 and len(missing) == len(photos):
                raise RuntimeError("No homework photo could be read from storage; export aborted.")
            readme = [*header, f"Photos: {len(photos) - len(missing)}"]
            if missing:
                readme.append(f"Photos that could not be read from storage: {', '.join(missing)}")
            z.writestr("README.txt", "\n".join(readme) + "\n")
    except BaseException:
        os.unlink(path)
        raise
    return path


async def erase_school(db: AsyncSession, school: School, erased_by: str) -> dict[str, Any]:
    """Delete all of a school's people and coursework. Returns the deletion
    record to send the district. Commits; photos go after the commit."""
    people = (await db.execute(select(User).where(User.school_id == school.id))).scalars().all()
    people_ids = [p.id for p in people]
    course_ids = select(Course.id).where(Course.school_id == school.id)
    in_school = or_(
        Submission.student_id.in_(people_ids),
        Submission.assignment_id.in_(select(Assignment.id).where(Assignment.course_id.in_(course_ids))),
    )
    submissions = (await db.execute(select(func.count()).select_from(Submission).where(in_school))).scalar_one()
    attempts = (await db.execute(
        select(func.count()).select_from(SubmissionAttempt)
        .where(SubmissionAttempt.submission_id.in_(select(Submission.id).where(in_school)))
    )).scalar_one()
    pages = await photo_store.pages_of_submissions(db, in_school)
    for person_id in people_ids:
        pages += await photo_store.pages_of_user(db, person_id)
    courses = (await db.execute(select(func.count()).select_from(Course).where(Course.school_id == school.id))
               ).scalar_one()

    for person in people:
        await erase_user_content(db, person)
    # The school's AI log: links cleared (above, per person) and the text deleted.
    await deidentify_llm_calls(db, LLMCall.school_id == school.id)
    calls = await db.execute(
        update(LLMCall).where(LLMCall.school_id == school.id)
        .values(input_text=None, output_text=None)
        .execution_options(synchronize_session=False)
    )
    # Reports only detach from what they point at, and carry names and
    # grades in their snapshot, so they go explicitly.
    reports = await db.execute(
        delete(TeacherReport).where(_reports_of(school, people_ids, whole_school=True))
    )
    await db.execute(delete(Course).where(Course.school_id == school.id))
    await db.execute(delete(TeacherInvite).where(TeacherInvite.school_id == school.id))
    await db.execute(delete(User).where(User.id.in_(people_ids)))
    school.is_active = False

    erased_at = datetime.now(UTC)
    record = {
        "school": school.name,
        "school_id": str(school.id),
        "erased_at": erased_at.isoformat(),
        "erased_by": erased_by,
        "students_deleted": sum(1 for p in people if p.role == "student"),
        "teachers_deleted": sum(1 for p in people if p.role != "student"),
        "courses_deleted": courses,
        "submissions_deleted": submissions,
        "earlier_attempts_deleted": attempts,
        "teacher_reports_deleted": int(reports.rowcount or 0),  # type: ignore[attr-defined]
        "photos_deleted": len({p["key"] for p in pages}),
        "ai_log_entries_scrubbed": int(calls.rowcount or 0),  # type: ignore[attr-defined]
        "statement": (
            f"On {erased_at:%B %d, %Y}, Veradic permanently deleted all student and teacher accounts, "
            f"coursework, submissions and their earlier attempts (retakes and reopened homework), grades, "
            f"understanding-check conversations, tutoring sessions, teachers' problem reports and "
            f"homework photos belonging to {school.name}, and deleted the text of its AI call log. "
            "Remaining AI call log rows hold only model, token and cost figures, linked to no person."
        ),
    }
    await db.commit()
    await photo_store.delete_pages(list({p["key"]: p for p in pages}.values()))
    return record
