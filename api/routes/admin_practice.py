"""Admin "Practice" — is teacher-assigned practice reaching students,
and does it go with better homework?

GET /admin/practice?school_id=   — one row per published practice set

Per set, distinct enrolled (non-preview) students at each step:

  enrolled → opened → started → finished

- opened:   `practice.open` in the activity log. Counted from the
            release that added it (pr1000110); there is no history.
- started:  `practice.start`, or any recorded problem (Learn rows from
            before runs existed have no start event).
- finished: `practice.finish`. Historical practice runs got their
            start/finish backfilled by pr1000110, since before it a
            practice run left rows only once it finished.

Plus run counts by mode (started vs finished runs = drop-off), and
"next homework": the first published homework in the same course on a
shared unit, due after the set was published. Its teacher-approved
scores, split by whether the student practiced (answered a practice
problem) before turning it in. Correlation only — students who choose
to practice may differ from those who don't — so n is always shown.

Aggregates only: no student names, no answers.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime
from statistics import mean
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.database import get_db
from api.middleware.auth import CurrentUser, require_admin
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, AssignmentSection, Submission, SubmissionGrade
from api.models.course import Course
from api.models.practice_activity import MODE_PRACTICE, PracticeActivity
from api.models.school import School
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User
from api.services.bank import approved_practice_items

router = APIRouter()

_FUNNEL_ACTIONS = ("practice.open", "practice.start", "practice.finish")


class Funnel(BaseModel):
    enrolled: int
    opened: int
    started: int
    finished: int


class Runs(BaseModel):
    started: int
    finished: int


class ScoreGroup(BaseModel):
    n: int
    mean: float | None


class NextHomework(BaseModel):
    assignment_id: str
    title: str
    due_at: datetime | None
    # Approved scores only (the teacher stands behind them).
    practiced: ScoreGroup
    not_practiced: ScoreGroup


class PracticeSetRow(BaseModel):
    practice_id: str
    title: str
    course_id: str
    course_name: str
    school_id: str | None
    school_name: str | None
    teacher_name: str | None
    published_at: datetime | None
    problem_count: int
    funnel: Funnel
    practice_runs: Runs
    learn_runs: Runs
    next_homework: NextHomework | None


class PracticeOverview(BaseModel):
    sets: list[PracticeSetRow]


def _score_group(scores: list[float]) -> ScoreGroup:
    return ScoreGroup(n=len(scores), mean=round(mean(scores), 1) if scores else None)


@router.get("/practice", response_model=PracticeOverview)
async def practice_overview(
    school_id: uuid.UUID | None = Query(default=None),
    _admin: CurrentUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PracticeOverview:
    q = (
        select(
            Assignment,
            Course.name.label("course_name"),
            Course.school_id,
            School.name.label("school_name"),
            User.name.label("teacher_name"),
        )
        .join(Course, Course.id == Assignment.course_id)
        .outerjoin(School, School.id == Course.school_id)
        .outerjoin(User, User.id == Assignment.teacher_id)
        .where(Assignment.type == "practice", Assignment.status == "published")
    )
    if school_id is not None:
        q = q.where(Course.school_id == school_id)
    set_rows = (await db.execute(q)).all()
    if not set_rows:
        return PracticeOverview(sets=[])
    set_ids = [r.Assignment.id for r in set_rows]

    # Where each set was sent, and when.
    sections: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    published_at: dict[uuid.UUID, datetime] = {}
    for aid, sid, at in (await db.execute(
        select(AssignmentSection.assignment_id, AssignmentSection.section_id, AssignmentSection.published_at)
        .where(AssignmentSection.assignment_id.in_(set_ids))
    )).all():
        sections[aid].add(sid)
        if at is not None and (aid not in published_at or at < published_at[aid]):
            published_at[aid] = at

    # Enrolled, real students per section.
    all_sections = {s for ss in sections.values() for s in ss}
    roster_by_section: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if all_sections:
        for sec, sid in (await db.execute(
            select(SectionEnrollment.section_id, SectionEnrollment.student_id)
            .join(User, User.id == SectionEnrollment.student_id)
            .where(SectionEnrollment.section_id.in_(all_sections), User.is_preview.is_(False))
        )).all():
            roster_by_section[sec].add(sid)
    roster = {aid: set().union(*(roster_by_section[s] for s in sections[aid])) for aid in set_ids}

    # Funnel events, and run ids by mode for the run counts.
    events: dict[tuple[uuid.UUID, str], set[uuid.UUID]] = defaultdict(set)
    runs: dict[tuple[uuid.UUID, str, str], set[str]] = defaultdict(set)
    for aid, action, actor, meta in (await db.execute(
        select(ActivityLog.target_id, ActivityLog.action, ActivityLog.actor_user_id, ActivityLog.action_metadata)
        .where(ActivityLog.action.in_(_FUNNEL_ACTIONS), ActivityLog.target_id.in_(set_ids))
    )).all():
        if actor not in roster.get(aid, set()):
            continue
        events[(aid, action)].add(actor)
        m: dict[str, Any] = meta or {}
        if action != "practice.open" and m.get("run_id"):
            runs[(aid, str(m.get("mode")), action)].add(str(m["run_id"]))

    # Recorded problems: who has any (started), and when each student
    # first answered a practice problem (for "practiced before the HW").
    any_rows: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    first_practice: dict[tuple[uuid.UUID, uuid.UUID], datetime] = {}
    for aid, sid, mode, at in (await db.execute(
        select(
            PracticeActivity.practice_assignment_id, PracticeActivity.student_id,
            PracticeActivity.mode, PracticeActivity.created_at,
        ).where(PracticeActivity.practice_assignment_id.in_(set_ids))
    )).all():
        if sid not in roster.get(aid, set()):
            continue
        any_rows[aid].add(sid)
        if mode == MODE_PRACTICE:
            key = (aid, sid)
            if key not in first_practice or at < first_practice[key]:
                first_practice[key] = at

    out: list[PracticeSetRow] = []
    for r in set_rows:
        a: Assignment = r.Assignment
        students = roster[a.id]
        opened = events[(a.id, "practice.open")]
        started = events[(a.id, "practice.start")] | any_rows[a.id]
        finished = events[(a.id, "practice.finish")]
        out.append(PracticeSetRow(
            practice_id=str(a.id),
            title=a.title,
            course_id=str(a.course_id),
            course_name=r.course_name,
            school_id=str(r.school_id) if r.school_id else None,
            school_name=r.school_name,
            teacher_name=r.teacher_name,
            published_at=published_at.get(a.id),
            problem_count=len(await approved_practice_items(db, a)),
            funnel=Funnel(
                enrolled=len(students),
                opened=len(opened),
                started=len(started),
                finished=len(finished),
            ),
            practice_runs=Runs(
                started=len(runs[(a.id, "practice", "practice.start")]),
                finished=len(runs[(a.id, "practice", "practice.finish")]),
            ),
            learn_runs=Runs(
                started=len(runs[(a.id, "learn", "practice.start")]),
                finished=len(runs[(a.id, "learn", "practice.finish")]),
            ),
            next_homework=await _next_homework(
                db, a, published_at.get(a.id) or a.created_at, students, first_practice,
            ),
        ))
    out.sort(key=lambda s: s.published_at.timestamp() if s.published_at else 0.0, reverse=True)
    return PracticeOverview(sets=out)


async def _next_homework(
    db: AsyncSession,
    practice: Assignment,
    since: datetime,
    students: set[uuid.UUID],
    first_practice: dict[tuple[uuid.UUID, uuid.UUID], datetime],
) -> NextHomework | None:
    """The first published homework on one of the set's units, due after
    the set went out, and its approved scores split by whether the
    student had practiced before turning it in. None if there is no
    such homework yet (or the set has no unit)."""
    units = list(practice.unit_ids or [])
    if not units:
        return None
    hw = (await db.execute(
        select(Assignment)
        .where(
            Assignment.course_id == practice.course_id,
            Assignment.type == "homework",
            Assignment.status == "published",
            Assignment.unit_ids.overlap(units),
            Assignment.due_at.is_not(None),
            Assignment.due_at > since,
        )
        .order_by(Assignment.due_at)
        .limit(1)
    )).scalar_one_or_none()
    if hw is None:
        return None

    practiced: list[float] = []
    not_practiced: list[float] = []
    for sid, submitted_at, score in (await db.execute(
        select(Submission.student_id, Submission.submitted_at, SubmissionGrade.final_score)
        .join(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
        .where(
            Submission.assignment_id == hw.id,
            SubmissionGrade.reviewed_at.is_not(None),
            SubmissionGrade.final_score.is_not(None),
        )
    )).all():
        if sid not in students:
            continue
        first = first_practice.get((practice.id, sid))
        if first is not None and submitted_at is not None and first < submitted_at:
            practiced.append(float(score))
        else:
            not_practiced.append(float(score))

    return NextHomework(
        assignment_id=str(hw.id),
        title=hw.title,
        due_at=hw.due_at,
        practiced=_score_group(practiced),
        not_practiced=_score_group(not_practiced),
    )
