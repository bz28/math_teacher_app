"""A district's data, handed back or erased, as its data agreement requires.

The PA student data privacy agreement (NDPA 2.2, 4.6) has two obligations
this module meets, both run by Veradic staff from the admin dashboard
when a district asks:

* **Export** (`build_export`): a ZIP of a school's student data, or one
  student's (a parent's request reaches us through the school).
* **Erase** (`erase_school`): delete every course and everything under it
  (sections, homework, submissions with their earlier attempts, grades,
  understanding checks), its homework photos, tutoring sessions, the
  teachers' problem reports, the text of the school's AI call log, and
  the accounts of the people who belong only to this school. The school
  record itself is kept, deactivated, as the customer record and for cost
  history; the existing "Delete school" button removes it.

**Who belongs to a school** is read from its courses, not `users.school_id`
(which is stamped once, at the first join): a student enrolled in one of
its sections, a teacher on one of its courses, and anyone stamped with the
school who isn't in another school's course. Someone who is also in
another school's course keeps their account; they lose only this school's
work, and the other school's stays theirs.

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
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from api.core import photo_store
from api.core.deidentify import deidentify_llm_calls, erase_user_content, scrub_activity_emails
from api.models.assignment import Assignment, Submission, SubmissionAttempt, SubmissionGrade
from api.models.course import Course, CourseTeacher
from api.models.integrity_check import IntegrityCheckSubmission, IntegrityConversationTurn
from api.models.llm_call import LLMCall
from api.models.school import School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.session import Session
from api.models.teacher_invite import TeacherInvite
from api.models.teacher_report import TeacherReport
from api.models.user import User


class NothingToEraseError(Exception):
    """The school has no people, coursework, reports or AI log text left."""


@dataclass
class Members:
    """The school's people, from its courses. `only_here` lose their
    accounts in an erase; `shared` (also in another school's course) keep
    theirs."""

    only_here: list[User]
    shared: list[User]

    @property
    def everyone(self) -> list[User]:
        return [*self.only_here, *self.shared]

    def students(self) -> list[User]:
        return [u for u in self.everyone if u.role == "student"]


def _courses(school: School) -> Any:
    return select(Course.id).where(Course.school_id == school.id)


def _sections(school: School) -> Any:
    return select(Section.id).where(Section.course_id.in_(_courses(school)))


def _assignments(school: School) -> Any:
    return select(Assignment.id).where(Assignment.course_id.in_(_courses(school)))


async def school_members(db: AsyncSession, school: School) -> Members:
    courses = _courses(school)
    enrolled_here = select(SectionEnrollment.student_id).where(SectionEnrollment.course_id.in_(courses))
    teaching_here = select(CourseTeacher.teacher_id).where(CourseTeacher.course_id.in_(courses))
    elsewhere_courses = select(Course.id).where(Course.school_id.is_distinct_from(school.id))
    enrolled_elsewhere = select(SectionEnrollment.student_id).where(
        SectionEnrollment.course_id.in_(elsewhere_courses))
    teaching_elsewhere = select(CourseTeacher.teacher_id).where(
        CourseTeacher.course_id.in_(elsewhere_courses))
    # Homework a teacher wrote in another school's course goes with their
    # account (assignments.teacher_id cascades), so they're not only ours.
    homework_elsewhere = select(Assignment.teacher_id).where(Assignment.course_id.in_(elsewhere_courses))

    students = (await db.execute(
        select(User).where(
            User.role == "student",
            # A teacher's preview "student" is the teacher's own sandbox.
            User.preview_owner_id.is_(None),
            or_(User.id.in_(enrolled_here), User.school_id == school.id),
        ).order_by(User.name)
    )).scalars().all()
    teachers = (await db.execute(
        select(User).where(
            User.role == "teacher",
            or_(User.id.in_(teaching_here), User.school_id == school.id),
        ).order_by(User.name)
    )).scalars().all()
    shared_ids = set((await db.execute(
        select(User.id).where(
            User.id.in_([u.id for u in [*students, *teachers]]),
            or_(
                User.id.in_(enrolled_elsewhere), User.id.in_(teaching_elsewhere),
                User.id.in_(homework_elsewhere),
                and_(User.school_id.is_not(None), User.school_id != school.id),
            ),
        )
    )).scalars())
    people = [*students, *teachers]
    return Members(
        only_here=[u for u in people if u.id not in shared_ids],
        shared=[u for u in people if u.id in shared_ids],
    )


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
    members = await school_members(db, school)
    students = [u for u in members.students() if student_id is None or u.id == student_id]
    names = {s.id: s.name for s in students}
    ids = list(names)
    only_here = [u.id for u in members.only_here if u.id in names]

    rows = (await db.execute(
        select(Submission, Assignment.title, SubmissionGrade)
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .outerjoin(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
        # This school's homework only: a student also at another school
        # has work there that isn't this school's to hand over.
        .where(Submission.student_id.in_(ids), Submission.assignment_id.in_(_assignments(school)))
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
        select(Session).where(_sessions_of(school, ids, only_here)).order_by(Session.created_at)
    )).scalars().all()
    attempts = (await db.execute(
        select(SubmissionAttempt)
        .where(SubmissionAttempt.submission_id.in_([sub.id for sub, _, _ in rows]))
        .options(undefer(SubmissionAttempt.files), undefer(SubmissionAttempt.extraction),
                 undefer(SubmissionAttempt.extraction_edits), undefer(SubmissionAttempt.integrity))
        .order_by(SubmissionAttempt.submission_id, SubmissionAttempt.number)
    )).scalars().all()
    reports = (await db.execute(
        select(TeacherReport).where(_reports_of(school, members, ids, student_id is None))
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


def _sessions_of(school: School, student_ids: list[uuid.UUID], only_here: list[uuid.UUID]) -> Any:
    """Tutoring sessions that are this school's: in one of its sections, or
    unsectioned ones of a student who belongs to no other school."""
    return or_(
        and_(Session.user_id.in_(student_ids), Session.section_id.in_(_sections(school))),
        and_(Session.user_id.in_(only_here), Session.section_id.is_(None)),
    )


def _reports_of(school: School, members: Members, student_ids: list[uuid.UUID], whole_school: bool) -> Any:
    """The teacher reports that are this school's data: filed from it or on
    its courses, and any about (or, for the school, by) someone who
    belongs only to it. Export and erase both read this, so nothing is
    erased that the school wasn't handed."""
    only_here = [u.id for u in members.only_here]
    shared = [u.id for u in members.shared]
    # A report's school is its teacher's stamp, so one a shared teacher
    # filed counts here only when it's on this school's course.
    here = or_(
        TeacherReport.course_id.in_(_courses(school)),
        and_(
            TeacherReport.school_id == school.id, TeacherReport.course_id.is_(None),
            or_(TeacherReport.teacher_id.is_(None), TeacherReport.teacher_id.not_in(shared)),
        ),
    )
    about = TeacherReport.student_id.in_(student_ids)
    if not whole_school:
        return and_(about, or_(here, TeacherReport.student_id.in_(only_here)))
    return or_(
        here,
        TeacherReport.student_id.in_(only_here),
        TeacherReport.teacher_id.in_(only_here),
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
    """Delete the school's coursework and the people who belong only to it.
    Returns the deletion record to send the district. Commits; photos go
    after the commit and are counted only as storage confirms them.
    Raises NothingToEraseError when there is nothing left, so a second erase
    doesn't write an empty record."""
    members = await school_members(db, school)
    only_here = [u.id for u in members.only_here]
    shared_students = [u.id for u in members.shared if u.role == "student"]
    in_school = or_(
        Submission.assignment_id.in_(_assignments(school)),
        Submission.student_id.in_(only_here),
    )
    school_subs = select(Submission.id).where(in_school)
    school_sessions = select(Session.id).where(
        or_(Session.section_id.in_(_sections(school)), Session.user_id.in_(only_here)))
    # The AI log rows that are this school's: on its homework or sessions,
    # made by someone who belongs only to it, or stamped with it. A call's
    # school is its user's stamp, so a shared person's stamped call counts
    # only through its homework or session.
    shared_ids = [u.id for u in members.shared]
    school_calls = or_(
        and_(LLMCall.school_id == school.id,
             or_(LLMCall.user_id.is_(None), LLMCall.user_id.not_in(shared_ids))),
        LLMCall.submission_id.in_(school_subs),
        LLMCall.session_id.in_(school_sessions),
        LLMCall.user_id.in_(only_here),
    )
    reports_here = _reports_of(school, members, [u.id for u in members.students()], whole_school=True)

    async def count(model: Any, *where: Any) -> int:
        return int((await db.execute(select(func.count()).select_from(model).where(*where))).scalar_one())

    courses = await count(Course, Course.school_id == school.id)
    submissions = await count(Submission, in_school)
    attempts = await count(SubmissionAttempt, SubmissionAttempt.submission_id.in_(school_subs))
    calls_left = await count(LLMCall, school_calls, or_(
        LLMCall.input_text.is_not(None), LLMCall.output_text.is_not(None),
        LLMCall.user_id.is_not(None), LLMCall.session_id.is_not(None), LLMCall.submission_id.is_not(None),
    ))
    reports_left = await count(TeacherReport, reports_here)
    if not (members.everyone or courses or submissions or calls_left or reports_left):
        raise NothingToEraseError

    pages = await photo_store.pages_of_submissions(db, in_school)
    for person_id in only_here:
        pages += await photo_store.pages_of_user(db, person_id)

    # The AI log first, while its links still say whose rows they are: the
    # text deleted, then every link to a person cleared.
    erased_calls = (await db.execute(select(LLMCall.id).where(school_calls))).scalars().all()
    await db.execute(
        update(LLMCall).where(LLMCall.id.in_(erased_calls))
        .values(input_text=None, output_text=None)
        .execution_options(synchronize_session=False)
    )
    await deidentify_llm_calls(db, LLMCall.id.in_(erased_calls))
    for person in members.only_here:
        # The activity log is scanned once below for everyone, not per person.
        await erase_user_content(db, person, scrub_activity=False, scrub_classes=False)
    await scrub_activity_emails(db, [p.email for p in members.only_here if p.email])
    # Someone who stays loses this school's tutoring sessions only.
    await db.execute(delete(Session).where(
        Session.user_id.in_(shared_students), Session.section_id.in_(_sections(school))))
    # Reports only detach from what they point at, and carry names and
    # grades in their snapshot, so they go explicitly.
    reports = await db.execute(delete(TeacherReport).where(reports_here))
    # Courses cascade to sections, enrollments, homework, submissions,
    # their attempts, grades and understanding checks.
    await db.execute(delete(Course).where(Course.school_id == school.id))
    await db.execute(delete(TeacherInvite).where(TeacherInvite.school_id == school.id))
    await db.execute(delete(User).where(User.id.in_(only_here)))
    # A kept account stamped with this school moves to the school of one of
    # its other courses (or none).
    for person in members.shared:
        if person.school_id == school.id:
            person.school_id = (await db.execute(
                select(Course.school_id).where(Course.school_id.is_not(None), Course.id.in_(
                    select(SectionEnrollment.course_id).where(SectionEnrollment.student_id == person.id)
                    .union(select(CourseTeacher.course_id).where(CourseTeacher.teacher_id == person.id))
                )).limit(1)
            )).scalar_one_or_none()
    school.is_active = False
    remaining_calls = len(erased_calls)

    erased_at = datetime.now(UTC)
    await db.commit()
    keys = list({p["key"]: p for p in pages}.values())
    photos_deleted = await photo_store.delete_pages(keys)

    kept = len(members.shared)
    record = {
        "school": school.name,
        "school_id": str(school.id),
        "erased_at": erased_at.isoformat(),
        "erased_by": erased_by,
        "students_deleted": sum(1 for p in members.only_here if p.role == "student"),
        "teachers_deleted": sum(1 for p in members.only_here if p.role != "student"),
        "accounts_kept": kept,
        "courses_deleted": courses,
        "submissions_deleted": submissions,
        "earlier_attempts_deleted": attempts,
        "teacher_reports_deleted": int(reports.rowcount or 0),  # type: ignore[attr-defined]
        "photos_deleted": photos_deleted,
        "photos_not_deleted": len(keys) - photos_deleted,
        "ai_log_entries_scrubbed": calls_left,
        "ai_log_rows_remaining": remaining_calls,
        "statement": _statement(school.name, erased_at, kept, len(keys) - photos_deleted, remaining_calls),
    }
    return record


def _statement(name: str, erased_at: datetime, kept: int, photos_left: int, calls_left: int) -> str:
    parts = [
        f"On {erased_at:%B %d, %Y}, Veradic permanently deleted {name}'s courses, homework, "
        "submissions and their earlier attempts (retakes and reopened homework), grades, "
        "understanding-check conversations, tutoring sessions, teachers' problem reports and "
        "homework photos, and the accounts of every student and teacher who belonged only to it."
    ]
    if kept:
        parts.append(
            f"{kept} account{'s' if kept != 1 else ''} also used at another school "
            f"{'were' if kept != 1 else 'was'} kept, with this school's work removed from "
            f"{'them' if kept != 1 else 'it'}."
        )
    if photos_left:
        parts.append(
            f"{photos_left} homework photo{'s' if photos_left != 1 else ''} could not be confirmed "
            "deleted from storage; Veradic will retry and confirm in writing."
        )
    parts.append(
        f"{calls_left} of the school's AI call log rows remain, holding only the model, token counts "
        "and cost: their text is deleted and they link to no person."
        if calls_left else "None of the school's AI call log rows remain."
    )
    return " ".join(parts)
