"""Move a self-serve teacher, with everything of theirs, into a paying school.

When a trial teacher's school or district signs up, an admin moves them
from their personal `individual` school into the institutional one in one
action (admin Trials page → POST /admin/trials/{school_id}/move). After
it, they're an ordinary school teacher: no trial clock, no plan limits,
the school's AI-grading bypass for them and their students.

What moves, re-stamped from the personal school to the target:
- every user on the personal school: the teacher, their students (whose
  `users.school_id` was stamped from the teacher's class when they
  joined), and the teacher's "Try as Student" preview shadow;
- the teacher's courses — and with them every section, enrollment,
  assignment, submission, grade and question-bank item, all of which hang
  off the course, not the school;
- teacher reports and question-edit records, which are the course's
  working data.

What stays, deliberately (snapshot records of what happened where):
LLM call spend, the activity log, and FERPA record-access logs keep the
personal school. The target school's cost and activity views start at
the move, so a school isn't billed in unit economics for its teacher's
free trial.

Students who also belong to another school keep their own `school_id`
(only rows equal to the personal school move). The personal school is
kept, deactivated, with a note pointing at the target, so the snapshot
rows above still resolve.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.entitlements import is_pro
from api.models.course import Course
from api.models.question_edit import QuestionEdit
from api.models.school import SCHOOL_KIND_INSTITUTIONAL, School
from api.models.teacher_report import TeacherReport
from api.models.user import User


@dataclass
class MoveResult:
    target_school_id: uuid.UUID
    target_school_name: str
    teachers: int
    students: int
    courses: int
    # The teacher pays for the Teacher plan in Stripe: the school now
    # covers them, so someone should cancel it (not done automatically).
    teacher_plan_still_billing: bool


async def move_trial_to_school(
    db: AsyncSession, trial_school_id: uuid.UUID, target_school_id: uuid.UUID,
) -> MoveResult:
    """Do the move in the caller's transaction (the caller commits)."""
    if trial_school_id == target_school_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Pick a different school.")
    # Lock both rows: two admins moving the same trial at once must not
    # leave it half in each school.
    schools = {
        s.id: s for s in (await db.execute(
            select(School)
            .where(School.id.in_([trial_school_id, target_school_id]))
            .order_by(School.id)
            .with_for_update()
        )).scalars().all()
    }
    trial = schools.get(trial_school_id)
    target = schools.get(target_school_id)
    if trial is None or trial.trial_ends_at is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trial not found")
    if not trial.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This trial was already moved.")
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="School not found")
    if target.kind != SCHOOL_KIND_INSTITUTIONAL or not target.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Move trials into an active partner school.",
        )

    users = (await db.execute(select(User).where(User.school_id == trial.id))).scalars().all()
    teachers = [u for u in users if u.role == "teacher"]
    students = [u for u in users if u.role == "student" and not u.is_preview]
    courses = int((await db.execute(
        select(func.count(Course.id)).where(Course.school_id == trial.id)
    )).scalar_one())

    await db.execute(update(User).where(User.school_id == trial.id).values(school_id=target.id))
    await db.execute(update(Course).where(Course.school_id == trial.id).values(school_id=target.id))
    await db.execute(update(TeacherReport).where(TeacherReport.school_id == trial.id).values(school_id=target.id))
    await db.execute(update(QuestionEdit).where(QuestionEdit.school_id == trial.id).values(school_id=target.id))

    trial.is_active = False
    note = f"Moved to {target.name} ({target.id}) on {datetime.now(UTC):%Y-%m-%d}."
    trial.notes = f"{trial.notes}\n{note}" if trial.notes else note

    return MoveResult(
        target_school_id=target.id,
        target_school_name=target.name,
        teachers=len(teachers),
        students=len(students),
        courses=courses,
        teacher_plan_still_billing=any(is_pro(t) and t.stripe_subscription_id for t in teachers),
    )
