"""Teacher grades — roster + student detail for the Grades tab.

The Grades tab is a read-only "final record" view of published grades.
It never shows drafts: a grade appears here only once the teacher has
clicked "Publish grades" on the HW (i.e. SubmissionGrade.grade_published_at
is not null).

Four endpoints:
  GET /teacher/courses/{course_id}/grades                                        → roster
  GET /teacher/courses/{course_id}/sections/{section_id}/gradebook               → grid
  GET /teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/grades → detail
  GET /teacher/courses/{course_id}/grades/export.csv                             → CSV export
"""

import csv
import io
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import Select, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.audit_log import log_student_record_access
from api.core.homework_points import problem_points
from api.core.late_policy import section_due_column
from api.database import get_db
from api.middleware.auth import CurrentUser, require_teacher
from api.models.assignment import (
    Assignment,
    AssignmentSection,
    StudentDueDate,
    Submission,
    SubmissionGrade,
)
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User
from api.routes.teacher_assignments import _is_grade_dirty
from api.routes.teacher_courses import get_teacher_course
from api.services.bank import problem_ids_in_content

router = APIRouter()


def _avg(vals: list[float]) -> float | None:
    # Unrounded: the page rounds once, to the whole percent it shows.
    # Rounding here too would double-round — 69.45 → 69.5 → "70%".
    return sum(vals) / len(vals) if vals else None


async def _extended_open(
    db: AsyncSession, assignment_ids: set[uuid.UUID],
) -> set[tuple[uuid.UUID, uuid.UUID]]:
    """(assignment_id, student_id) pairs whose personal due date — the
    teacher reopened the homework for them — hasn't passed. Past the class
    date, but not missing for that student yet (late_policy._extended)."""
    if not assignment_ids:
        return set()
    rows = await db.execute(
        select(StudentDueDate.assignment_id, StudentDueDate.student_id).where(
            StudentDueDate.assignment_id.in_(assignment_ids),
            StudentDueDate.due_at > datetime.now(UTC),
        )
    )
    return {(aid, sid) for aid, sid in rows.all()}


def _in_section(query: Select[Any], section_id: uuid.UUID) -> Select[Any]:
    """Join each homework's row for this section, for section_due_column."""
    return query.outerjoin(
        AssignmentSection,
        and_(
            AssignmentSection.assignment_id == Assignment.id,
            AssignmentSection.section_id == section_id,
        ),
    )


async def _published_and_past_due(
    db: AsyncSession, course_id: uuid.UUID,
) -> tuple[dict[uuid.UUID, set[uuid.UUID]], dict[uuid.UUID, set[uuid.UUID]]]:
    """For a course, return two {section_id: {assignment_id, ...}} maps:
      1. all published HWs pushed to each section
      2. past-due subset (HWs the student "should have turned in by now")

    One query, bucketed in Python. Callers pick what they need:
      - Roster uses the first map for the Progress denominator
        (graded / all-published) and the second for the Missing pill.
      - Detail uses the first map so a HW the teacher just published
        (but hasn't fully graded) still shows up as "Not graded yet",
        and the second map to determine the Missing section.
    """
    now = datetime.now(UTC)
    rows = (await db.execute(
        select(
            AssignmentSection.assignment_id,
            AssignmentSection.section_id,
            # Each section's own date: a later section isn't Missing
            # before its date comes.
            section_due_column().label("due_at"),
        )
        .join(Assignment, Assignment.id == AssignmentSection.assignment_id)
        .where(
            Assignment.course_id == course_id,
            Assignment.status == "published",
            # Grades track homework only. Practice is ungraded by
            # design, so cloned practice assignments shouldn't inflate
            # the "graded / N" denominator on the teacher grades tab.
            Assignment.type == "homework",
            AssignmentSection.published_at.is_not(None),
        )
    )).all()
    assigned_by_sec: dict[uuid.UUID, set[uuid.UUID]] = {}
    past_due_by_sec: dict[uuid.UUID, set[uuid.UUID]] = {}
    for r in rows:
        assigned_by_sec.setdefault(r.section_id, set()).add(r.assignment_id)
        if r.due_at is not None and r.due_at <= now:
            past_due_by_sec.setdefault(r.section_id, set()).add(r.assignment_id)
    return assigned_by_sec, past_due_by_sec


@router.get("/courses/{course_id}/grades")
async def get_course_grades(
    course_id: uuid.UUID,
    request: Request,
    section_id: uuid.UUID | None = None,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Grades tab roster. One row per enrolled student with
    graded/assigned/missing counts + avg of published grades.
    Missing = past-due HW with no submission; excluded from avg."""
    course = await get_teacher_course(db, course_id, current_user.user_id)
    school_id = course.school_id

    sections = (await db.execute(
        select(Section.id, Section.name)
        .where(Section.course_id == course_id)
        .order_by(Section.name)
    )).all()
    sections_out = [{"id": str(s.id), "name": s.name} for s in sections]

    enrollments_q = (
        select(
            User.id,
            User.name,
            Section.id.label("section_id"),
            Section.name.label("section_name"),
        )
        .join(SectionEnrollment, SectionEnrollment.student_id == User.id)
        .join(Section, Section.id == SectionEnrollment.section_id)
        .where(Section.course_id == course_id, User.is_preview.is_(False))
    )
    if section_id is not None:
        enrollments_q = enrollments_q.where(Section.id == section_id)
    enrollments = (await db.execute(enrollments_q.order_by(User.name))).all()

    assigned_by_section, past_due_by_section = await _published_and_past_due(db, course_id)
    # Flatten to a single set so the per-student grade/submission
    # queries below only pull rows for HWs in this course. Without
    # this, students enrolled in multiple teacher courses would have
    # their other-course rows fetched and discarded.
    all_assigned_aids: set[uuid.UUID] = set().union(*assigned_by_section.values()) \
        if assigned_by_section else set()

    student_ids = [e.id for e in enrollments]
    if not student_ids or not all_assigned_aids:
        return {"sections": sections_out, "students": [
            {
                "student_id": str(e.id),
                "name": e.name,
                "section_id": str(e.section_id),
                "section_name": e.section_name,
                "assigned_count": 0,
                "graded_count": 0,
                "missing_count": 0,
                "avg_percent": None,
            }
            for e in enrollments
        ]}

    # Students see the published snapshot, not the live teacher draft.
    # Filter on the snapshot column too — guards against rows where
    # `grade_published_at` is set but the snapshot somehow is null
    # (shouldn't happen via the normal flow, but be explicit).
    published_rows = (await db.execute(
        select(
            Submission.student_id,
            Submission.assignment_id,
            SubmissionGrade.published_final_score.label("final_score"),
        )
        .join(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
        .where(
            Submission.student_id.in_(student_ids),
            Submission.assignment_id.in_(all_assigned_aids),
            SubmissionGrade.grade_published_at.is_not(None),
            SubmissionGrade.published_final_score.is_not(None),
        )
    )).all()
    graded_by_student: dict[uuid.UUID, dict[uuid.UUID, float]] = {}
    for pr in published_rows:
        graded_by_student.setdefault(pr.student_id, {})[pr.assignment_id] = pr.final_score

    submitted_rows = (await db.execute(
        select(Submission.student_id, Submission.assignment_id)
        .where(
            Submission.student_id.in_(student_ids),
            Submission.assignment_id.in_(all_assigned_aids),
        )
    )).all()
    submitted_by_student: dict[uuid.UUID, set[uuid.UUID]] = {}
    for sr in submitted_rows:
        submitted_by_student.setdefault(sr.student_id, set()).add(sr.assignment_id)

    extended = await _extended_open(db, set().union(*past_due_by_section.values()))
    students_out = []
    for e in enrollments:
        assigned = assigned_by_section.get(e.section_id, set())
        past_due = past_due_by_section.get(e.section_id, set())
        graded = graded_by_student.get(e.id, {})
        submitted = submitted_by_student.get(e.id, set())
        # Progress counts every published HW (including not-yet-due)
        # as the denominator so the roster doesn't hide work you've
        # already graded just because it isn't due yet.
        graded_ids = set(graded.keys()) & assigned
        # Missing is narrower — past-due and student didn't submit.
        # A future-due HW with no submission isn't "missing" yet.
        # A reopen's personal date still ahead isn't missing either.
        missing_ids = {a for a in past_due - submitted if (a, e.id) not in extended}
        students_out.append({
            "student_id": str(e.id),
            "name": e.name,
            "section_id": str(e.section_id),
            "section_name": e.section_name,
            "assigned_count": len(assigned),
            "graded_count": len(graded_ids),
            "missing_count": len(missing_ids),
            "avg_percent": _avg([graded[aid] for aid in graded_ids]),
        })

    # FERPA: each enrolled student's average of published grades, so one
    # course-wide access row, like the gradebook. The early return above
    # shows no grade, so it logs nothing.
    await log_student_record_access(
        db,
        accessor_user_id=current_user.user_id,
        accessor_role=current_user.role,
        target_student_id=None,
        record_type="grades_roster",
        # The section when the roster is filtered to one, as the gradebook.
        record_id=section_id or course_id,
        school_id=school_id,
        request=request,
    )
    return {"sections": sections_out, "students": students_out}


# Gradebook cell states. Only `published` carries a score — the Grades
# tab is the final record, so a draft number never appears in it.
CELL_PUBLISHED = "published"
CELL_NOT_PUBLISHED = "not_published"   # graded, not released yet
CELL_TURNED_IN = "turned_in"           # submitted, not graded yet
CELL_MISSING = "missing"               # past due, nothing submitted
CELL_NOT_TURNED_IN = "not_turned_in"   # not due yet, nothing submitted


@router.get("/courses/{course_id}/sections/{section_id}/gradebook")
async def get_section_gradebook(
    course_id: uuid.UUID,
    section_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """One section's gradebook: every enrolled student × every homework
    published to the section, newest homework first.

    Same rules as the roster, so the two never disagree: averages are
    the mean of *published* scores over the section's homework, and
    missing work (past due, nothing submitted) is counted separately,
    never as a zero. Each cell also carries what the teacher needs to
    audit it — when it was published, whether it was late, the AI's
    original score, and whether she has edited it since publishing.
    Read-only; no model calls.
    """
    course = await get_teacher_course(db, course_id, current_user.user_id)
    section = (await db.execute(
        select(Section.id, Section.name)
        .where(Section.id == section_id, Section.course_id == course_id)
    )).one_or_none()
    if section is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found")

    # FERPA: the grid discloses every student's per-homework record at
    # once, like the CSV export — log it as one section-wide access.
    await log_student_record_access(
        db,
        accessor_user_id=current_user.user_id,
        accessor_role=current_user.role,
        target_student_id=None,
        record_type="gradebook",
        record_id=section_id,
        school_id=course.school_id,
        request=request,
    )

    assigned_by_section, past_due_by_section = await _published_and_past_due(db, course_id)
    assigned = assigned_by_section.get(section_id, set())
    past_due = past_due_by_section.get(section_id, set())

    assignments = (await db.execute(
        _in_section(select(
            Assignment.id, Assignment.title, section_due_column().label("due_at"),
            Assignment.total_points, Assignment.problem_points, Assignment.content,
        ), section_id)
        .where(Assignment.id.in_(assigned))
        .order_by(section_due_column().desc().nulls_last(), Assignment.title)
    )).all() if assigned else []

    students = (await db.execute(
        select(User.id, User.name)
        .join(SectionEnrollment, SectionEnrollment.student_id == User.id)
        .where(SectionEnrollment.section_id == section_id, User.is_preview.is_(False))
        .order_by(User.name)
    )).all()

    # Named columns only. A Submission row carries the student's photos
    # (base64, in `files`) and a grade row the AI's full read — loading
    # whole rows here would pull every photo in the section to read five
    # small fields.
    work: dict[tuple[uuid.UUID, uuid.UUID], Any] = {}
    if students and assigned:
        rows = (await db.execute(
            select(
                Submission.id,
                Submission.student_id,
                Submission.assignment_id,
                Submission.is_late,
                SubmissionGrade.ai_score,
                SubmissionGrade.final_score,
                SubmissionGrade.teacher_notes,
                SubmissionGrade.breakdown,
                SubmissionGrade.grade_published_at,
                SubmissionGrade.published_final_score,
                SubmissionGrade.published_late_penalty,
                SubmissionGrade.published_teacher_notes,
                SubmissionGrade.published_breakdown,
            )
            .outerjoin(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
            .where(
                Submission.student_id.in_([st.id for st in students]),
                Submission.assignment_id.in_(assigned),
            )
        )).all()
        for r in rows:
            work[(r.student_id, r.assignment_id)] = r

    extended = await _extended_open(db, past_due)

    def cell(student_id: uuid.UUID, assignment_id: uuid.UUID) -> dict[str, Any]:
        r = work.get((student_id, assignment_id))
        if r is None:
            missing = assignment_id in past_due and (assignment_id, student_id) not in extended
            return {"state": CELL_MISSING if missing else CELL_NOT_TURNED_IN}
        base: dict[str, Any] = {"submission_id": str(r.id), "is_late": r.is_late}
        if r.grade_published_at is not None and r.published_final_score is not None:
            return {
                **base,
                "state": CELL_PUBLISHED,
                "score": r.published_final_score,
                # Already out of `score` (late_policy); the score before
                # it is score + late_penalty.
                "late_penalty": r.published_late_penalty,
                "published_at": r.grade_published_at.isoformat(),
                "ai_score": r.ai_score,
                "edited_since_publish": _is_grade_dirty(r),
            }
        return {**base, "state": CELL_NOT_PUBLISHED if r.final_score is not None else CELL_TURNED_IN}

    column_scores: dict[uuid.UUID, list[float]] = {a.id: [] for a in assignments}
    students_out = []
    for st in students:
        cells = {str(a.id): cell(st.id, a.id) for a in assignments}
        published = []
        for a in assignments:
            c = cells[str(a.id)]
            if c["state"] == CELL_PUBLISHED:
                published.append(c["score"])
                column_scores[a.id].append(c["score"])
        students_out.append({
            "student_id": str(st.id),
            "name": st.name,
            "avg_percent": _avg(published),
            "counted_count": len(published),
            "assigned_count": len(assignments),
            "missing_count": sum(1 for c in cells.values() if c["state"] == CELL_MISSING),
            "cells": cells,
        })

    return {
        "section": {"id": str(section.id), "name": section.name},
        "assignments": [
            {
                "id": str(a.id),
                "title": a.title,
                "due_at": a.due_at.isoformat() if a.due_at else None,
                "avg_percent": _avg(column_scores[a.id]),
                "counted_count": len(column_scores[a.id]),
                "total_points": sum(problem_points(
                    a.total_points, a.problem_points, problem_ids_in_content(a.content),
                ).values()),
            }
            for a in assignments
        ],
        "students": students_out,
    }


@router.get("/courses/{course_id}/sections/{section_id}/students/{student_id}/grades")
async def get_student_grades(
    course_id: uuid.UUID,
    section_id: uuid.UUID,
    student_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Full published-grade record for one student in one section.
    section_id is in the path (not inferred) so dual-enrolled
    students get the right view and the URL is bookmark-stable.

    class_avg uses Submission.section_id (the section the submission
    was made in) rather than current SectionEnrollment, so a student
    who moved sections keeps their old-section grades attached to the
    old section's class average — which is the historical truth."""
    course = await get_teacher_course(db, course_id, current_user.user_id)

    # Verify section belongs to course AND student is enrolled in this
    # specific section. Both in one query — a missing row (no match)
    # means either: wrong course, wrong section, or student not enrolled.
    student_row = (await db.execute(
        select(
            User.id,
            User.name,
            Section.id.label("section_id"),
            Section.name.label("section_name"),
        )
        .join(SectionEnrollment, SectionEnrollment.student_id == User.id)
        .join(Section, Section.id == SectionEnrollment.section_id)
        .where(
            User.id == student_id,
            Section.id == section_id,
            Section.course_id == course_id,
        )
    )).first()
    if not student_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not enrolled in this section",
        )

    # FERPA: a teacher just read one student's full grade record.
    # Authorization is confirmed above (teacher owns the course, student
    # is enrolled in the section), so log the access before returning.
    # The helper commits its row and never raises.
    await log_student_record_access(
        db,
        accessor_user_id=current_user.user_id,
        accessor_role=current_user.role,
        target_student_id=student_id,
        record_type="grades",
        school_id=course.school_id,
        request=request,
    )

    # Detail view shows every published HW assigned to this section —
    # including ones still mid-grading — so a teacher who's partway
    # through publishing grades doesn't see the HW vanish on unfinished
    # students. Past-due/no-submission work lands in missing_hws; the
    # rest appears in published_hws with final_score=null when the
    # grade isn't published yet.
    assigned_by_section, past_due_by_section = await _published_and_past_due(db, course_id)
    assigned_aids = assigned_by_section.get(section_id, set())
    past_due_aids = past_due_by_section.get(section_id, set())

    if not assigned_aids:
        return {
            "student": {
                "id": str(student_row.id),
                "name": student_row.name,
                "section_id": str(student_row.section_id),
                "section_name": student_row.section_name,
            },
            "overall_avg": None,
            "class_avg": None,
            "graded_count": 0,
            "missing_count": 0,
            "published_hws": [],
            "missing_hws": [],
        }

    assignments = (await db.execute(
        _in_section(
            select(Assignment.id, Assignment.title, section_due_column().label("due_at")), section_id,
        )
        .where(Assignment.id.in_(assigned_aids))
    )).all()
    assignment_meta = {a.id: a for a in assignments}

    # Show the published snapshot, not the teacher's live draft.
    published_rows = (await db.execute(
        select(
            Submission.assignment_id,
            SubmissionGrade.published_final_score.label("final_score"),
            SubmissionGrade.published_teacher_notes.label("teacher_notes"),
            SubmissionGrade.grade_published_at.label("graded_at"),
        )
        .join(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
        .where(
            Submission.student_id == student_id,
            Submission.assignment_id.in_(assigned_aids),
            SubmissionGrade.grade_published_at.is_not(None),
            SubmissionGrade.published_final_score.is_not(None),
        )
    )).all()
    published_by_aid = {r.assignment_id: r for r in published_rows}
    # A grade that exists but isn't out yet, so the row doesn't read "Not
    # graded yet" for it, in the states the review page marks:
    # approved (reviewed_at) or a complete hand grade is waiting only on
    # Publish ("graded_unpublished"); an AI grade nobody has approved is the
    # teacher's to-do ("awaiting_review"); a hand grade covering only some
    # problems is never stamped and is "partly_graded". The score is the
    # draft that would publish, late penalty and edits included. A cleared
    # grade keeps its ai_score but has no final_score, so it is none of these.
    draft_by_aid = {
        r.assignment_id: (
            "graded_unpublished" if r.reviewed_at is not None
            else "awaiting_review" if r.ai_score is not None
            else "partly_graded",
            r.final_score,
        )
        for r in (await db.execute(
            select(
                Submission.assignment_id, SubmissionGrade.ai_score,
                SubmissionGrade.final_score, SubmissionGrade.reviewed_at,
            )
            .join(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
            .where(
                Submission.student_id == student_id,
                Submission.assignment_id.in_(assigned_aids),
                SubmissionGrade.final_score.is_not(None),
                SubmissionGrade.grade_published_at.is_(None),
            )
        )).all()
    }
    submitted_aids = {r.assignment_id for r in (await db.execute(
        select(Submission.assignment_id)
        .where(
            Submission.student_id == student_id,
            Submission.assignment_id.in_(assigned_aids),
        )
    )).all()}

    # Missing = past-due AND student didn't submit. Computed first so
    # we can exclude those HWs from the main list (no double-display).
    extended = await _extended_open(db, past_due_aids)
    missing_aids = {
        aid for aid in past_due_aids - submitted_aids if (aid, student_id) not in extended
    }

    published_hws = []
    for aid in assigned_aids - missing_aids:
        a = assignment_meta.get(aid)
        if not a:
            continue
        grade = published_by_aid.get(aid)
        published_hws.append({
            "assignment_id": str(a.id),
            "title": a.title,
            "due_at": a.due_at.isoformat() if a.due_at else None,
            "graded_at": grade.graded_at.isoformat() if grade and grade.graded_at else None,
            "final_score": round(grade.final_score, 1) if grade else None,
            "teacher_notes": grade.teacher_notes if grade else None,
            "draft_state": draft_by_aid[aid][0] if not grade and aid in draft_by_aid else None,
            "draft_score": (
                round(draft_by_aid[aid][1], 1) if not grade and aid in draft_by_aid else None
            ),
            "section_id": str(section_id),
        })
    published_hws.sort(key=lambda h: h["due_at"] or "", reverse=True)

    missing_hws = []
    for aid in missing_aids:
        a = assignment_meta.get(aid)
        if not a:
            continue
        missing_hws.append({
            "assignment_id": str(a.id),
            "title": a.title,
            "due_at": a.due_at.isoformat() if a.due_at else None,
        })
    missing_hws.sort(key=lambda h: h["due_at"] or "", reverse=True)

    class_avg_val = (await db.execute(
        select(func.avg(SubmissionGrade.published_final_score))
        .join(Submission, Submission.id == SubmissionGrade.submission_id)
        .join(User, User.id == Submission.student_id)
        .where(
            Submission.section_id == section_id,
            Submission.assignment_id.in_(assigned_aids),
            SubmissionGrade.grade_published_at.is_not(None),
            SubmissionGrade.published_final_score.is_not(None),
            User.is_preview.is_(False),
        )
    )).scalar()

    graded_scores = [h["final_score"] for h in published_hws if h["final_score"] is not None]
    return {
        "student": {
            "id": str(student_row.id),
            "name": student_row.name,
            "section_id": str(student_row.section_id),
            "section_name": student_row.section_name,
        },
        "overall_avg": _avg(graded_scores),
        "class_avg": round(class_avg_val, 1) if class_avg_val is not None else None,
        "graded_count": len(graded_scores),
        "missing_count": len(missing_hws),
        "published_hws": published_hws,
        "missing_hws": missing_hws,
    }


def _split_name(name: str | None) -> tuple[str, str]:
    """Best-effort first / last split for CSV column conventions used
    by Canvas, Schoology, PowerTeacher Pro, etc. We only have a single
    `name` field on User, so split on the last whitespace and take the
    tail as the last name. Single-token names go in `first` with an
    empty `last` so the CSV stays well-formed."""
    if not name:
        return ("", "")
    parts = name.strip().split()
    if len(parts) == 1:
        return (parts[0], "")
    return (" ".join(parts[:-1]), parts[-1])


# Strip non-alphanumerics down to dashes for filename hygiene (avoids
# spaces / quotes / slashes in Content-Disposition that some clients
# misinterpret).
_FILENAME_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slug(text: str) -> str:
    out = _FILENAME_SLUG_RE.sub("-", text.lower()).strip("-")
    return out or "course"


@router.get("/courses/{course_id}/grades/export.csv")
async def export_course_grades_csv(
    course_id: uuid.UUID,
    request: Request,
    section_id: uuid.UUID | None = None,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Download published HW grades as CSV. One row per enrolled
    student, one column per published HW (ordered by due_at), cells
    contain the published final score. Blank cells for HWs the
    student didn't submit or that aren't graded yet.

    Generic format that imports into Canvas / Schoology / PowerSchool
    grade-import flows — First Name / Last Name / Email / Section /
    per-assignment columns / Average. The `(YYYY-MM-DD)` due-date
    suffix on each assignment column makes re-imports stable across
    HW renames.

    Respects the same section filter the roster endpoint accepts so
    a teacher viewing one period exports just that period.
    """
    course = await get_teacher_course(db, course_id, current_user.user_id)

    # Roster (re-using the same shape as /grades for consistency).
    enrollments_q = (
        select(
            User.id,
            User.name,
            User.email,
            Section.id.label("section_id"),
            Section.name.label("section_name"),
        )
        .join(SectionEnrollment, SectionEnrollment.student_id == User.id)
        .join(Section, Section.id == SectionEnrollment.section_id)
        .where(Section.course_id == course_id, User.is_preview.is_(False))
    )
    if section_id is not None:
        enrollments_q = enrollments_q.where(Section.id == section_id)
    # Sort by section then last name so the CSV opens already grouped
    # the way a teacher reads a gradebook.
    enrollments = (await db.execute(
        enrollments_q.order_by(Section.name, User.name)
    )).all()

    assigned_by_section, _ = await _published_and_past_due(db, course_id)
    # One section's export carries that section's homework only — the
    # columns its gradebook shows. The whole-course export spans every
    # section's homework.
    if section_id is not None:
        all_assigned_aids = assigned_by_section.get(section_id, set())
    else:
        all_assigned_aids = set().union(*assigned_by_section.values()) \
            if assigned_by_section else set()

    # Pull assignment metadata for column headers, ordered by due_at
    # (oldest first). due_at NULLs land last so dateless HWs trail
    # the dated ones rather than splitting them.
    # A section's export dates its columns by that section's dates; the
    # whole-course one by each homework's own.
    due_col = section_due_column() if section_id is not None else Assignment.due_at
    query = select(Assignment.id, Assignment.title, due_col.label("due_at"))
    if section_id is not None:
        query = _in_section(query, section_id)
    assignments = (await db.execute(
        query
        .where(Assignment.id.in_(all_assigned_aids))
        .order_by(due_col.asc().nulls_last(), Assignment.title)
    )).all() if all_assigned_aids else []

    # Per-(student, assignment) published score map for O(1) cell
    # lookup in the row build below.
    student_ids = [e.id for e in enrollments]
    scores: dict[tuple[uuid.UUID, uuid.UUID], float] = {}
    if student_ids and all_assigned_aids:
        rows = (await db.execute(
            select(
                Submission.student_id,
                Submission.assignment_id,
                SubmissionGrade.published_final_score.label("final_score"),
            )
            .join(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
            .where(
                Submission.student_id.in_(student_ids),
                Submission.assignment_id.in_(all_assigned_aids),
                SubmissionGrade.grade_published_at.is_not(None),
                SubmissionGrade.published_final_score.is_not(None),
            )
        )).all()
        for r in rows:
            scores[(r.student_id, r.assignment_id)] = r.final_score

    # Per-student set of assignments scoped to their section, used to
    # compute the per-student average over the right denominator.
    enrollment_assigned: dict[uuid.UUID, set[uuid.UUID]] = {
        e.id: assigned_by_section.get(e.section_id, set()) for e in enrollments
    }

    output = io.StringIO()
    writer = csv.writer(output)

    header = ["First Name", "Last Name", "Email", "Section"]
    for a in assignments:
        suffix = a.due_at.date().isoformat() if a.due_at else "no-due-date"
        header.append(f"{a.title} ({suffix})")
    header.append("Average")
    writer.writerow(header)

    for e in enrollments:
        first, last = _split_name(e.name)
        row: list[str] = [first, last, e.email or "", e.section_name]
        student_assigned = enrollment_assigned.get(e.id, set())
        graded_scores: list[float] = []
        for a in assignments:
            score = scores.get((e.id, a.id))
            if score is None:
                # Blank for unsubmitted / ungraded — most LMS importers
                # treat blank as "no grade yet" rather than zero, which
                # is the right default. Teachers who want zeros for
                # missing work can fill them in manually.
                row.append("")
            else:
                row.append(str(round(score, 1)))
                if a.id in student_assigned:
                    graded_scores.append(score)
        avg = round(sum(graded_scores) / len(graded_scores), 1) if graded_scores else ""
        row.append(str(avg))
        writer.writerow(row)

    # Prepend a UTF-8 BOM. Excel on Windows assumes legacy codepage
    # (CP-1252) for unmarked CSVs and mojibakes accented characters
    # in student names ("José" → "JosÃ©") on import. The BOM forces
    # Excel to read the file as UTF-8. Modern apps (Numbers, Google
    # Sheets, Schoology/Canvas import flows) tolerate the BOM
    # transparently, so it's net-positive across the board.
    csv_text = "﻿" + output.getvalue()
    # Course exposes `name`, not `title` — different convention from
    # Assignment.title. Slug it for filename safety.
    filename = f"grades-{_slug(course.name)}-{datetime.now(UTC).date().isoformat()}.csv"
    # FERPA: exporting the gradebook is a bulk disclosure of student
    # records. Log it as a single export event (target_student_id=None
    # since it spans the roster), once the file is built.
    await log_student_record_access(
        db,
        accessor_user_id=current_user.user_id,
        accessor_role=current_user.role,
        target_student_id=None,
        record_type="grades_export",
        school_id=course.school_id,
        request=request,
    )

    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            # Tell the browser/AT this is a fresh download every time
            # rather than letting an old export get cached.
            "Cache-Control": "no-store",
        },
    )
