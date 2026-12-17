"""Email reminders for homework whose reading the student never confirmed.

A student turns in photos, the AI reads them, and nothing more happens —
no AI grade, no understanding check — until they tap "Looks right" (or
"Something's wrong") on the confirm screen. A student who leaves during
the 30–60s read sees "Confirm your reading" next time they open the app,
but nothing reaches them outside it, so some never come back and the
teacher grades by hand. This sends them an email instead.

Who: anyone `student_next_step` says owes `confirm_reading` — the same
rule as the in-app nudge, so confirming, flagging the reading, a
published grade, or both AI toggles switched off all stop it. Preview
students, deactivated accounts and students who left the class are
skipped.

When (automatic, at most two per turn-in):

1. 15 minutes after the reading finished.
2. 3 hours before the student's own due date (`late_policy`, section or
   personal), so a 11:59pm homework gets its second one at 8:59pm. When
   the work came in after that point, or there's no due date, or that
   point isn't at least an hour after the first, the second goes 3 hours
   after the first instead.

Quiet hours are 10pm–7am Eastern (no time zone is stored for schools).
A reminder that would land in them goes at 9:59pm the evening before
when that's still after it could go at all (so it isn't pushed past a
deadline), and otherwise at 7am. The sweep that sends them runs every
five minutes from a cron that can run late, so one that comes due just
before 10pm may still go out up to `SEND_GRACE` after its time.

A teacher can also nudge from the review page (one student or all). A
student gets at most one reminder of either kind per `NUDGE_COOLDOWN`
from a teacher; an automatic one that comes due within `NUDGE_COOLDOWN`
of a teacher's nudge is skipped (recorded, not sent) — they were just
reminded.

Every reminder is an `ActivityLog` row (`submission.reminder`) on the
submission: the record the teacher sees ("Reminded 3h ago"), the count
that caps the automatic ones, and the audit trail. Metadata carries only
ids and flags — never the email's content.

The email names no grade and no work: the course, the homework title,
and a link to the homework page, which opens straight on the confirm
screen (signing in first if needed). Only a teacher's nudge names the
teacher.
"""

from __future__ import annotations

import asyncio
import html
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from time import monotonic
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import settings
from api.core.email import deliver_email
from api.core.integrity_pipeline import NEXT_STEP_CONFIRM_READING
from api.core.late_policy import effective_due_dates
from api.core.student_next_steps import next_steps_for
from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, Submission
from api.models.course import Course
from api.models.extraction_job import ExtractionJob
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User

logger = logging.getLogger(__name__)

REMINDER_ACTION = "submission.reminder"
KIND_AUTO: Literal["auto"] = "auto"
KIND_TEACHER: Literal["teacher"] = "teacher"
ReminderKind = Literal["auto", "teacher"]

FIRST_DELAY = timedelta(minutes=15)
BEFORE_DUE = timedelta(hours=3)
FALLBACK_GAP = timedelta(hours=3)
# The before-due reminder has to be at least this long after the first,
# or the two arrive back to back.
MIN_GAP = timedelta(hours=1)
MAX_AUTO = 2
NUDGE_COOLDOWN = timedelta(hours=12)
# Only turn-ins this recent get a FIRST automatic reminder, so the first
# deploy doesn't email everyone who left a reading unconfirmed months
# ago. A teacher can still nudge them. The second, once the first went,
# may come later (work turned in well ahead of its due date).
AUTO_WINDOW = timedelta(days=7)
# How far back the sweep looks at all.
SWEEP_LOOKBACK = timedelta(days=30)
# Between sends, so a batch stays under Resend's per-second rate limit
# (a refused send is recorded as failed and not retried).
SEND_SPACING_SECONDS = 0.6
REMINDER_COUNTERS = ("reminders_sent", "reminders_failed", "reminders_skipped")
SEND_GRACE = timedelta(minutes=30)
SWEEP_LIMIT = 100
# Wall-clock cap per sweep: it runs ahead of grading in the same request,
# and a Resend that's timing out mustn't eat the drain's time. Whatever's
# left goes on the next run, five minutes later.
SWEEP_BUDGET_SECONDS = 120.0

_ET = ZoneInfo("America/New_York")
QUIET_START = time(22, 0)
QUIET_END = time(7, 0)
LAST_BEFORE_QUIET = time(21, 59)


# ── Timing (pure) ──


def in_quiet_hours(at: datetime) -> bool:
    local = at.astimezone(_ET).time()
    return local >= QUIET_START or local < QUIET_END


def fit_to_waking_hours(at: datetime, *, not_before: datetime) -> datetime:
    """`at`, moved out of quiet hours: to 9:59pm the evening before when
    that's no earlier than `not_before`, else to 7am that morning."""
    if not in_quiet_hours(at):
        return at
    local = at.astimezone(_ET)
    evening = local.date() if local.time() >= QUIET_START else local.date() - timedelta(days=1)
    earlier = datetime.combine(evening, LAST_BEFORE_QUIET, tzinfo=_ET).astimezone(UTC)
    if earlier >= not_before:
        return earlier
    morning = evening + timedelta(days=1)
    return datetime.combine(morning, QUIET_END, tzinfo=_ET).astimezone(UTC)


def next_auto_at(
    *,
    ready_at: datetime,
    turned_in_at: datetime,
    due_at: datetime | None,
    auto_at: list[datetime],
) -> datetime | None:
    """When the next automatic reminder is due, or None once both went.
    `auto_at` is when each earlier automatic one went (or was skipped)."""
    if len(auto_at) >= MAX_AUTO:
        return None
    if not auto_at:
        # Never pulled earlier than its 15 minutes: they may still be on
        # the confirm screen.
        first = ready_at + FIRST_DELAY
        return fit_to_waking_hours(first, not_before=first)
    first = min(auto_at)
    floor = first + MIN_GAP
    before_due = due_at - BEFORE_DUE if due_at is not None else None
    if before_due is not None and turned_in_at < before_due and before_due >= floor:
        return fit_to_waking_hours(before_due, not_before=floor)
    return fit_to_waking_hours(first + FALLBACK_GAP, not_before=floor)


def is_due(at: datetime, now: datetime) -> bool:
    """Send now? Never in quiet hours, except a little past a 9:59pm slot
    the cron reached late."""
    return now >= at and (not in_quiet_hours(now) or now - at <= SEND_GRACE)


# ── The record ──


@dataclass(frozen=True)
class SentReminder:
    at: datetime
    kind: str
    delivered: bool


async def reminders_since_turn_in(
    db: AsyncSession, turned_in: dict[uuid.UUID, datetime],
) -> dict[uuid.UUID, list[SentReminder]]:
    """Each submission's reminders on its current turn-in (keyed by its
    `submitted_at`, which a retake and a resubmit both move), oldest
    first: a new reading to check starts the count over."""
    out: dict[uuid.UUID, list[SentReminder]] = {sid: [] for sid in turned_in}
    if not turned_in:
        return out
    rows = (await db.execute(
        select(ActivityLog.target_id, ActivityLog.performed_at, ActivityLog.action_metadata)
        .where(
            ActivityLog.action == REMINDER_ACTION,
            ActivityLog.target_type == "submission",
            ActivityLog.target_id.in_(list(turned_in)),
        )
        .order_by(ActivityLog.performed_at)
    )).all()
    for sid, at, meta in rows:
        if sid is None or at < turned_in[sid]:
            continue
        m = meta or {}
        out[sid].append(SentReminder(
            at=at,
            kind=str(m.get("kind")),
            delivered=bool(m.get("delivered")),
        ))
    return out


def last_reminded_at(reminders: list[SentReminder]) -> datetime | None:
    """The last reminder that actually went to the student."""
    sent = [r.at for r in reminders if r.delivered]
    return max(sent) if sent else None


# ── The email ──


def homework_url(course_id: uuid.UUID, assignment_id: uuid.UUID) -> str:
    return f"{settings.frontend_url}/school/student/courses/{course_id}/homework/{assignment_id}"


def reminder_email(
    *, course_name: str, homework_title: str, url: str, teacher_name: str | None,
) -> tuple[str, str]:
    """(subject, html). Calm, like the in-app hint: the work is in, one
    step is left. No grade, no work, no student name."""
    course = html.escape(course_name)
    title = html.escape(homework_title)
    asked = (
        f"<p>{html.escape(teacher_name)} asked us to remind you.</p>"
        if teacher_name else ""
    )
    body = (
        f"{asked}"
        f"<p>Your homework for <strong>{course}</strong> is in. "
        f"Check we read your work right — it takes a minute.</p>"
        f'<p><a href="{html.escape(url, quote=True)}" style="display:inline-block;'
        f"padding:12px 24px;background:#6366f1;color:#fff;border-radius:8px;"
        f'text-decoration:none;font-weight:600;">Check my work</a></p>'
        f'<p style="color:#64748b;font-size:13px;">You\'re getting this because '
        f"you turned in {title} on Veradic AI.</p>"
    )
    return f"One more step on {homework_title}", body


@dataclass(frozen=True)
class Nudger:
    """The teacher behind a nudge, as plain values: the route rolls back
    between students, which would expire a loaded `User`."""
    id: uuid.UUID
    role: str
    name: str


@dataclass(frozen=True)
class ReminderTarget:
    """What one reminder needs to know about a submission."""
    submission_id: uuid.UUID
    assignment_id: uuid.UUID
    student_id: uuid.UUID
    email: str
    course_id: uuid.UUID
    course_name: str
    school_id: uuid.UUID | None
    homework_title: str


async def deliver_reminder(
    db: AsyncSession,
    target: ReminderTarget,
    *,
    kind: ReminderKind,
    teacher: Nudger | None = None,
    now: datetime,
) -> bool:
    """Record the reminder, commit, then email it — so the caller's lock
    on the submission isn't held through a slow Resend call, and a crash
    mid-send can't let the next sweep send it again. The row says
    delivered until the send fails; a failed send stays recorded, so an
    outage costs one reminder rather than a retry every sweep. Returns
    whether Resend took it."""
    entry = record_reminder(db, target, kind=kind, teacher=teacher, delivered=True, now=now)
    await db.commit()
    subject, body = reminder_email(
        course_name=target.course_name,
        homework_title=target.homework_title,
        url=homework_url(target.course_id, target.assignment_id),
        teacher_name=(teacher.name or None) if teacher is not None else None,
    )
    delivered = await deliver_email(to=[target.email], subject=subject, html=body)
    if not delivered:
        entry.action_metadata = {**(entry.action_metadata or {}), "delivered": False}
        await db.commit()
    return delivered


def record_reminder(
    db: AsyncSession,
    target: ReminderTarget,
    *,
    kind: ReminderKind,
    now: datetime,
    teacher: Nudger | None = None,
    delivered: bool = False,
    skipped: str | None = None,
) -> ActivityLog:
    meta: dict[str, Any] = {
        "kind": kind,
        "assignment_id": str(target.assignment_id),
        "student_id": str(target.student_id),
        "delivered": delivered,
    }
    if skipped:
        meta["skipped"] = skipped
    entry = ActivityLog(
        actor_user_id=teacher.id if teacher is not None else None,
        actor_role=teacher.role if teacher is not None else "system",
        school_id=target.school_id,
        action=REMINDER_ACTION,
        target_type="submission",
        target_id=target.submission_id,
        action_metadata=meta,
        performed_at=now,
    )
    db.add(entry)
    return entry


async def load_targets(
    db: AsyncSession, submission_ids: list[uuid.UUID],
) -> dict[uuid.UUID, tuple[ReminderTarget, Submission, Assignment]]:
    """Reminder targets among these submissions: still owed a confirm,
    on published homework, from a real, active student still in the
    class."""
    if not submission_ids:
        return {}
    steps = await next_steps_for(db, submission_ids)
    owed = [sid for sid, step in steps.items() if step == NEXT_STEP_CONFIRM_READING]
    if not owed:
        return {}
    rows = (await db.execute(
        select(Submission, Assignment, User.email, Course.name, Course.school_id)
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .join(Course, Course.id == Assignment.course_id)
        .join(User, User.id == Submission.student_id)
        .join(SectionEnrollment, (
            (SectionEnrollment.student_id == Submission.student_id)
            & (SectionEnrollment.section_id == Submission.section_id)
        ))
        .where(
            Submission.id.in_(owed),
            # What the student's homework list shows: a link to work the
            # teacher unpublished would open on "not published".
            Assignment.status == "published",
            Course.status != "archived",
            User.is_active.is_(True),
            User.is_preview.is_(False),
        )
    )).all()
    return {
        sub.id: (
            ReminderTarget(
                submission_id=sub.id,
                assignment_id=a.id,
                student_id=sub.student_id,
                email=email,
                course_id=a.course_id,
                course_name=course_name,
                school_id=school_id,
                homework_title=a.title,
            ),
            sub,
            a,
        )
        for sub, a, email, course_name, school_id in rows
    }


# ── The sweep ──


async def send_due_reminders(*, now: datetime | None = None) -> dict[str, int]:
    """Send every automatic reminder that has come due. Run by the
    grading drain's five-minute clock; safe to run concurrently with
    itself and with a teacher's nudge (each send locks its submission)."""
    now = now or datetime.now(UTC)
    counts = dict.fromkeys(REMINDER_COUNTERS, 0)
    async with get_session_factory()() as db:
        candidates = list((await db.execute(
            select(Submission.id)
            .join(Assignment, Assignment.id == Submission.assignment_id)
            .where(
                Submission.extraction.is_not(None),
                Submission.extraction_confirmed_at.is_(None),
                Submission.extraction_flagged_at.is_(None),
                Submission.submitted_at >= now - SWEEP_LOOKBACK,
                Assignment.status == "published",
                Assignment.integrity_check_enabled | Assignment.ai_grading_enabled,
                # Past the first's window only work that already had a
                # reminder on this turn-in can have one coming.
                (Submission.submitted_at >= now - AUTO_WINDOW) | exists().where(
                    ActivityLog.action == REMINDER_ACTION,
                    ActivityLog.target_type == "submission",
                    ActivityLog.target_id == Submission.id,
                    ActivityLog.performed_at >= Submission.submitted_at,
                ),
            )
            .order_by(Submission.submitted_at)
        )).scalars().all())
    started = monotonic()
    for sid in candidates:
        if counts["reminders_sent"] + counts["reminders_failed"] >= SWEEP_LIMIT:
            break
        if monotonic() - started > SWEEP_BUDGET_SECONDS:
            break
        try:
            outcome = await _send_if_due(sid, now)
        except Exception:
            logger.exception("confirm reminder failed for submission %s", sid)
            outcome = "failed"
        if outcome is not None:
            counts[f"reminders_{outcome}"] += 1
        if outcome in ("sent", "failed"):
            await asyncio.sleep(SEND_SPACING_SECONDS)
    return counts


async def _send_if_due(
    submission_id: uuid.UUID, now: datetime,
) -> Literal["sent", "failed", "skipped"] | None:
    async with get_session_factory()() as db:
        locked = (await db.execute(
            select(Submission.id).where(Submission.id == submission_id)
            # NO KEY: a grading job inserted meanwhile (FK to this row)
            # needn't wait on an email.
            .with_for_update(skip_locked=True, key_share=True)
        )).scalar_one_or_none()
        if locked is None:
            return None  # another sweep or a teacher's nudge has it
        found = (await load_targets(db, [submission_id])).get(submission_id)
        if found is None:
            return None
        target, sub, assignment = found
        turned_in = sub.submitted_at
        reminders = (await reminders_since_turn_in(db, {submission_id: turned_in}))[submission_id]
        finished = (await db.execute(
            select(ExtractionJob.finished_at).where(ExtractionJob.submission_id == submission_id)
        )).scalar_one_or_none()
        ready = max(turned_in, finished) if finished is not None else turned_in
        due = (await effective_due_dates(db, assignment, [sub.student_id]))[sub.student_id]
        auto_at = [r.at for r in reminders if r.kind == KIND_AUTO]
        if not auto_at and now - turned_in > AUTO_WINDOW:
            return None
        at = next_auto_at(
            ready_at=ready,
            turned_in_at=turned_in,
            due_at=due,
            auto_at=auto_at,
        )
        if at is None or not is_due(at, now):
            return None
        nudged = [
            r.at for r in reminders
            if r.kind == KIND_TEACHER and r.delivered and now - r.at < NUDGE_COOLDOWN
        ]
        if nudged:
            record_reminder(db, target, kind=KIND_AUTO, now=now, skipped="recent_teacher_nudge")
            await db.commit()
            return "skipped"
        delivered = await deliver_reminder(db, target, kind=KIND_AUTO, now=now)
        return "sent" if delivered else "failed"
