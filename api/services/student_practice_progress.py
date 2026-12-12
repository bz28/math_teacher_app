"""Where a student stands on each practice set: never opened, read the
walkthroughs only, or practiced, with how the last run went.

Built only from `practice_activity`, which the runner writes once per
FINISHED session (one row per problem, all in one request, so one
transaction and one `created_at`). A run the student abandoned leaves
no rows, so "in progress" can't be told apart from "new"; both read as
not practiced yet. Learn walkthroughs are recorded the same way.

Feeds the course's Practice list badges and the dashboard's "Practice
waiting" card, so a published set doesn't sit unseen behind a tab.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.assignment import Assignment, AssignmentSection
from api.models.course import Course
from api.models.practice_activity import (
    MODE_PRACTICE,
    OUTCOME_FIRST_TRY,
    PracticeActivity,
)
from api.models.question_bank import QuestionBankItem
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment

PracticeStatus = Literal["new", "learned", "practiced"]

# How long an unpracticed set stays on the dashboard after it reaches the
# student's section. Long enough to span a unit; short enough that a set
# from last month doesn't nag forever (it stays on the course's list).
DASHBOARD_WINDOW = timedelta(days=21)


@dataclass(frozen=True)
class PracticeProgress:
    status: PracticeStatus
    # The most recent finished run: how many problems it covered and how
    # many were right on the first pick. None until the set is practiced.
    last_run_first_try: int | None = None
    last_run_total: int | None = None


async def practice_progress(
    db: AsyncSession,
    student_id: uuid.UUID,
    assignment_ids: Iterable[uuid.UUID],
) -> dict[uuid.UUID, PracticeProgress]:
    """Progress for each given practice set, for one student. Every id
    gets an entry; a set with no activity is `new`."""
    ids = list(assignment_ids)
    if not ids:
        return {}
    rows = (await db.execute(
        select(
            PracticeActivity.practice_assignment_id,
            PracticeActivity.mode,
            PracticeActivity.outcome,
            PracticeActivity.created_at,
        ).where(
            PracticeActivity.student_id == student_id,
            PracticeActivity.practice_assignment_id.in_(ids),
        )
    )).all()
    return summarize(ids, [(r[0], r[1], r[2], r[3]) for r in rows])


def summarize(
    ids: Iterable[uuid.UUID],
    rows: Iterable[tuple[uuid.UUID, str, str | None, datetime]],
) -> dict[uuid.UUID, PracticeProgress]:
    """Pure fold of activity rows into progress. A finished run's rows share
    one `created_at` (one insert, one transaction), so the latest run is
    the practice rows carrying the newest timestamp for that set."""
    learned: set[uuid.UUID] = set()
    latest: dict[uuid.UUID, datetime] = {}
    by_set: dict[uuid.UUID, list[tuple[str | None, datetime]]] = {}
    for aid, mode, outcome, created_at in rows:
        if mode != MODE_PRACTICE:
            learned.add(aid)
            continue
        by_set.setdefault(aid, []).append((outcome, created_at))
        if aid not in latest or created_at > latest[aid]:
            latest[aid] = created_at

    out: dict[uuid.UUID, PracticeProgress] = {}
    for aid in ids:
        if aid in latest:
            run = [o for o, at in by_set[aid] if at == latest[aid]]
            out[aid] = PracticeProgress(
                status="practiced",
                last_run_first_try=sum(1 for o in run if o == OUTCOME_FIRST_TRY),
                last_run_total=len(run),
            )
        elif aid in learned:
            out[aid] = PracticeProgress(status="learned")
        else:
            out[aid] = PracticeProgress(status="new")
    return out


@dataclass(frozen=True)
class WaitingPractice:
    assignment_id: uuid.UUID
    course_id: uuid.UUID
    course_name: str
    title: str
    problem_count: int
    status: PracticeStatus  # "new" or "learned": never practiced
    published_at: datetime


async def waiting_practice(
    db: AsyncSession, student_id: uuid.UUID, now: datetime,
) -> list[WaitingPractice]:
    """Published practice sets in the student's sections, reached within
    DASHBOARD_WINDOW, that the student hasn't practiced yet. Newest first.

    Visibility mirrors the course Practice list: published, type practice,
    pushed to a section the student is enrolled in. A set with no approved
    problems is skipped (nothing to do there).

    The window runs from when the set reached one of the student's
    sections: AssignmentSection.published_at, stamped on Publish."""
    published = AssignmentSection.published_at
    rows = (await db.execute(
        select(
            Assignment.id,
            Assignment.course_id,
            Course.name,
            Assignment.title,
            func.min(published),
        )
        .join(AssignmentSection, AssignmentSection.assignment_id == Assignment.id)
        .join(SectionEnrollment, SectionEnrollment.section_id == AssignmentSection.section_id)
        .join(Section, Section.id == AssignmentSection.section_id)
        .join(Course, Course.id == Assignment.course_id)
        .where(
            SectionEnrollment.student_id == student_id,
            Section.course_id == Assignment.course_id,
            Assignment.status == "published",
            Assignment.type == "practice",
        )
        .group_by(Assignment.id, Assignment.course_id, Course.name, Assignment.title)
        .having(func.min(published) >= now - DASHBOARD_WINDOW)
    )).all()
    if not rows:
        return []

    ids = [r[0] for r in rows]
    count_rows = (await db.execute(
        select(QuestionBankItem.originating_assignment_id, func.count(QuestionBankItem.id))
        .where(
            QuestionBankItem.originating_assignment_id.in_(ids),
            QuestionBankItem.status == "approved",
        )
        .group_by(QuestionBankItem.originating_assignment_id)
    )).all()
    counts: dict[uuid.UUID, int] = {aid: int(n) for aid, n in count_rows}
    progress = await practice_progress(db, student_id, ids)

    waiting = [
        WaitingPractice(
            assignment_id=aid,
            course_id=course_id,
            course_name=course_name,
            title=title,
            problem_count=counts.get(aid, 0),
            status=progress[aid].status,
            published_at=published_at,
        )
        for aid, course_id, course_name, title, published_at in rows
        if counts.get(aid, 0) > 0 and progress[aid].status != "practiced"
    ]
    waiting.sort(key=lambda w: w.published_at, reverse=True)
    return waiting
