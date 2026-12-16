"""Teacher's "Nudge": email students who turned work in but never
confirmed its reading. Same email as the automatic one, naming the
teacher. See api/core/confirm_reminders.py."""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.confirm_reminders import (
    KIND_TEACHER,
    NUDGE_COOLDOWN,
    SEND_SPACING_SECONDS,
    Nudger,
    deliver_reminder,
    last_reminded_at,
    load_targets,
    reminders_since_turn_in,
)
from api.database import get_db
from api.middleware.auth import CurrentUser, get_current_user_full, require_teacher
from api.middleware.rate_limit import limiter
from api.models.assignment import Submission
from api.models.user import User
from api.routes.teacher_assignments import get_teacher_assignment

router = APIRouter()

# The most one "Nudge all" sends: a class, with room to spare.
MAX_NUDGE = 60

NudgeOutcome = Literal["sent", "failed", "recently_reminded", "nothing_to_confirm"]


class NudgeRequest(BaseModel):
    submission_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_NUDGE)


class NudgeResult(BaseModel):
    submission_id: str
    outcome: NudgeOutcome
    # The last reminder that reached the student, after this call.
    last_reminded_at: datetime | None


@router.post("/assignments/{assignment_id}/reminders")
@limiter.limit("10/minute")
async def nudge_students(
    request: Request,
    assignment_id: uuid.UUID,
    body: NudgeRequest,
    current_user: CurrentUser = Depends(require_teacher),
    teacher: User = Depends(get_current_user_full),
    db: AsyncSession = Depends(get_db),
) -> list[NudgeResult]:
    """Remind each of these students to confirm their reading. One per
    student per `NUDGE_COOLDOWN`, counting the automatic ones; a student
    with nothing left to confirm (confirmed, flagged, graded, left the
    class, a preview account) is left alone."""
    assignment = await get_teacher_assignment(db, assignment_id, current_user.user_id)
    owned = set((await db.execute(
        select(Submission.id).where(
            Submission.assignment_id == assignment.id,
            Submission.id.in_(body.submission_ids),
        )
    )).scalars().all())
    nudger = Nudger(id=teacher.id, role=teacher.role, name=teacher.name or "")
    results: list[NudgeResult] = []
    for sid in dict.fromkeys(body.submission_ids):
        if sid not in owned:
            results.append(NudgeResult(
                submission_id=str(sid), outcome="nothing_to_confirm", last_reminded_at=None,
            ))
            continue
        result = await _nudge_one(db, sid, nudger)
        results.append(result)
        if result.outcome in ("sent", "failed"):
            await asyncio.sleep(SEND_SPACING_SECONDS)
    return results


async def _nudge_one(db: AsyncSession, submission_id: uuid.UUID, teacher: Nudger) -> NudgeResult:
    """Locked like the sweep's send, so a nudge and an automatic reminder
    racing on one student can't both go out."""
    await db.execute(
        select(Submission.id).where(Submission.id == submission_id).with_for_update(key_share=True)
    )
    found = (await load_targets(db, [submission_id])).get(submission_id)
    if found is None:
        await db.rollback()
        return NudgeResult(
            submission_id=str(submission_id), outcome="nothing_to_confirm", last_reminded_at=None,
        )
    target, sub, _ = found
    now = datetime.now(UTC)
    reminders = (await reminders_since_turn_in(db, {submission_id: sub.submitted_at}))[submission_id]
    last = last_reminded_at(reminders)
    if last is not None and now - last < NUDGE_COOLDOWN:
        await db.rollback()
        return NudgeResult(
            submission_id=str(submission_id), outcome="recently_reminded", last_reminded_at=last,
        )
    delivered = await deliver_reminder(db, target, kind=KIND_TEACHER, teacher=teacher, now=now)
    await db.commit()
    return NudgeResult(
        submission_id=str(submission_id),
        outcome="sent" if delivered else "failed",
        last_reminded_at=now if delivered else last,
    )
