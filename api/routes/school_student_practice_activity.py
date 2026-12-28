"""Practice/Learn activity — the write side.

Three things a student's practice leaves behind, so a teacher (and the
admin console) can see how far students actually get:

- `practice.open` in the activity log when the student opens a set
  (recorded from the detail read; see `record_practice_opened`).
- `practice.start` / `practice.finish` in the activity log when a
  Practice or Learn run begins and reaches its summary
  (`POST /practice/{id}/events`).
- One `practice_activity` row per problem, written as the student
  resolves it rather than once at the end, so a run abandoned halfway
  still shows the problems answered (`POST /practice/{id}/activity`).

Every write carries the run's client-generated `run_id`. A re-sent row
or event is a no-op, so a retry can never count twice. (A row without
one, from a tab still on the previous runner, joins a run made for its
request — see ActivityRowIn.run_id.)

Ungraded and private by design: no answers, no scores — the coarse
outcome per problem is all that leaves the browser, as before.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.audit_log import record_student_activity
from api.database import get_db, get_session_factory
from api.middleware.auth import get_current_user_full
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment
from api.models.practice_activity import (
    MODE_LEARN,
    MODE_PRACTICE,
    OUTCOME_COMPLETED,
    PRACTICE_OUTCOMES,
    PracticeActivity,
)
from api.models.question_bank import QuestionBankItem
from api.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/school/student", tags=["school-student"])

# A single run can't realistically exceed this many problems; the cap
# just bounds a crafted payload.
_MAX_ACTIVITY_ROWS = 200

# Re-opening the same set within this window is one visit, not two —
# a reload or a back-and-forth shouldn't pad the open count.
OPEN_DEDUPE_WINDOW = timedelta(minutes=30)


class ActivityRowIn(BaseModel):
    """One problem's outcome in a practice/learn run."""

    bank_item_id: uuid.UUID
    # Required of current clients. Optional only for the deploy window: a
    # tab still running the previous runner posts a finished run in one
    # request without it, and those answers must not be lost to a 422.
    # Such a request is one run (see record_practice_activity).
    run_id: uuid.UUID | None = None
    mode: Literal["practice", "learn"]
    # practice → first_try | retry | revealed; learn → completed (or
    # null). Validated against mode below.
    outcome: str | None = None
    tutor_message_count: int = Field(default=0, ge=0, le=10_000)

    @model_validator(mode="after")
    def _check_outcome(self) -> ActivityRowIn:
        if self.mode == MODE_PRACTICE:
            if self.outcome not in PRACTICE_OUTCOMES:
                raise ValueError(
                    f"practice outcome must be one of {PRACTICE_OUTCOMES}",
                )
        elif self.mode == MODE_LEARN:
            # Learn rows are "completed" or unset — there's no
            # correctness signal for a walkthrough.
            if self.outcome not in (OUTCOME_COMPLETED, None):
                raise ValueError("learn outcome must be 'completed' or null")
        return self


class RecordActivityResponse(BaseModel):
    # Rows actually written. A row already recorded for its run is
    # skipped, so a retried POST reports 0 for it.
    recorded: int


async def _gate(
    db: AsyncSession, assignment_id: uuid.UUID, user: User,
) -> tuple[Assignment, uuid.UUID]:
    """The practice surface's own gate: a published practice the student
    is enrolled in (404/403 otherwise), plus the section the work is
    attributed to — derived from enrollment, never trusted from the body."""
    # Imported here: school_student_practice imports this module's
    # opener, so a top-level import would be circular.
    from api.routes.school_student_practice import (
        _load_assignment_for_student,
        _section_for_student_work,
    )

    assignment = await _load_assignment_for_student(
        db, assignment_id, user, expected_type="practice",
    )
    section_id = await _section_for_student_work(db, user, assignment)
    if section_id is None:
        # Unreachable for a real student (the loader confirmed
        # enrollment); reachable for a preview shadow with no seat in
        # this course at all, which has nothing to attribute activity to.
        raise HTTPException(status_code=403, detail="Not enrolled in this practice set")
    return assignment, section_id


@router.post("/practice/{assignment_id}/activity")
async def record_practice_activity(
    assignment_id: uuid.UUID,
    rows: list[ActivityRowIn],
    user: User = Depends(get_current_user_full),
    db: AsyncSession = Depends(get_db),
) -> RecordActivityResponse:
    """Record problems a student resolved in a practice/learn run.

    The runner posts each problem as it's resolved. Idempotent per
    (student, run, problem, mode): a row already recorded is skipped,
    so a retry or a double-fire can't count a problem twice.

    Every `bank_item_id` must be an approved item of THIS practice set
    (a row pointing elsewhere is rejected 404).
    """
    if not rows:
        return RecordActivityResponse(recorded=0)
    if len(rows) > _MAX_ACTIVITY_ROWS:
        raise HTTPException(status_code=400, detail="Too many activity rows")

    _assignment, section_id = await _gate(db, assignment_id, user)

    # The set of approved bank items that belong to this practice set.
    # Items attach via originating_assignment_id (not content) in the
    # clone+approve flow, mirroring practice_detail.
    valid_item_ids = set((await db.execute(
        select(QuestionBankItem.id).where(
            QuestionBankItem.originating_assignment_id == assignment_id,
            QuestionBankItem.status == "approved",
        )
    )).scalars().all())

    for row in rows:
        if row.bank_item_id not in valid_item_ids:
            # Opaque 404 — don't reveal whether the id exists elsewhere.
            raise HTTPException(
                status_code=404,
                detail="Problem is not part of this practice set",
            )

    # A row without a run (a pre-deploy tab) joins this request's run:
    # the previous runner posted a whole run per request, so this
    # reproduces exactly what it used to record.
    request_run = uuid.uuid4()
    stmt = (
        insert(PracticeActivity)
        .values([
            {
                "id": uuid.uuid4(),
                "student_id": user.id,
                "section_id": section_id,
                "practice_assignment_id": assignment_id,
                "bank_item_id": row.bank_item_id,
                "run_id": row.run_id or request_run,
                "mode": row.mode,
                "outcome": row.outcome,
                "tutor_message_count": row.tutor_message_count,
            }
            for row in rows
        ])
        .on_conflict_do_nothing(constraint="uq_practice_activity_run_problem")
        .returning(PracticeActivity.id)
    )
    written = len((await db.execute(stmt)).all())
    await db.commit()
    return RecordActivityResponse(recorded=written)


class PracticeEventIn(BaseModel):
    """A run beginning or reaching its summary."""

    event: Literal["started", "finished"]
    mode: Literal["practice", "learn"]
    run_id: uuid.UUID
    # Problems in the run (started) or resolved in it (finished). A count
    # only — never which problems or how they went.
    problem_count: int = Field(default=0, ge=0, le=_MAX_ACTIVITY_ROWS)


class PracticeEventResponse(BaseModel):
    recorded: bool


async def _already_logged(
    db: AsyncSession, user: User, action: str, assignment_id: uuid.UUID,
    *, run_id: uuid.UUID | None = None, since: datetime | None = None,
) -> bool:
    q = select(ActivityLog.id).where(
        ActivityLog.actor_user_id == user.id,
        ActivityLog.action == action,
        ActivityLog.target_id == assignment_id,
    )
    if run_id is not None:
        q = q.where(ActivityLog.action_metadata["run_id"].astext == str(run_id))
    if since is not None:
        q = q.where(ActivityLog.performed_at >= since)
    return (await db.execute(q.limit(1))).first() is not None


@router.post("/practice/{assignment_id}/events")
async def record_practice_event(
    assignment_id: uuid.UUID,
    body: PracticeEventIn,
    user: User = Depends(get_current_user_full),
    db: AsyncSession = Depends(get_db),
) -> PracticeEventResponse:
    """Log `practice.start` / `practice.finish` for one run. Once per
    run per event: a repeat (a re-render, a retry) records nothing."""
    assignment, section_id = await _gate(db, assignment_id, user)
    action = "practice.start" if body.event == "started" else "practice.finish"
    if await _already_logged(db, user, action, assignment_id, run_id=body.run_id):
        return PracticeEventResponse(recorded=False)
    from api.routes.school_student_practice import _school_id_for

    # The action is spelled out at the call: the activity-registry parity
    # test reads action names from the writer's source line.
    await record_student_activity(
        db, user, "practice.start" if body.event == "started" else "practice.finish",
        "assignment", assignment_id,
        {
            "mode": body.mode,
            "run_id": str(body.run_id),
            "problem_count": body.problem_count,
            "section_id": str(section_id),
        },
        school_id=await _school_id_for(db, course_id=assignment.course_id),
    )
    await db.commit()
    return PracticeEventResponse(recorded=True)


async def record_practice_opened(
    user: User, assignment_id: uuid.UUID, school_id: uuid.UUID | None,
) -> None:
    """Log `practice.open` when a student opens a set's detail. Called
    from the detail read, so every client (web and mobile) is counted.

    Best-effort, and isolated: it runs in a session of its own, so a
    failed read, insert or commit here can never leave the detail
    request's session in a failed transaction — the page renders either
    way. Reopening within OPEN_DEDUPE_WINDOW is the same visit and
    records nothing.
    """
    try:
        async with get_session_factory()() as own:
            since = datetime.now(UTC) - OPEN_DEDUPE_WINDOW
            if await _already_logged(own, user, "practice.open", assignment_id, since=since):
                return
            await record_student_activity(
                own, user, "practice.open", "assignment", assignment_id, {}, school_id=school_id,
            )
            await own.commit()
    except Exception:
        logger.warning("practice.open activity write failed", exc_info=True)
