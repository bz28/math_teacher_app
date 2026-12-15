"""The durable grading queue: enqueue, claim, drain.

Why this exists at all is in `api.models.grading_job`. This module is the
mechanics.

## The cache-sequencing rule

Grading a class shares one cached prompt prefix (the rubric plus every
question and answer key — see `grading_ai._build_system_prompt`). The
discount only applies to a call that READS a prefix some earlier call
already WROTE, and a prefix cannot be read while it is still being
written. So firing thirty calls simultaneously makes all thirty miss and
pay full price — the exact opposite of the intent, with no error to
notice it by.

`_run_group` therefore runs the first job of an assignment alone, waits
for it, and only then fans out the rest. One submission pays to warm the
prefix; the remainder read it. This costs one call's latency per
assignment and is the difference between the batching work paying off and
doing nothing at all.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import ColumnElement, CursorResult, String, and_, or_, select, update
from sqlalchemy import cast as sql_cast
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.late_policy import effective_due_at, effective_due_dates
from api.database import get_session_factory
from api.models.assignment import Assignment, Submission, SubmissionGrade
from api.models.grading_job import (
    MAX_ATTEMPTS,
    STALE_RUNNING_MINUTES,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_RUNNING,
    STATUS_SKIPPED,
    GradingJob,
)

logger = logging.getLogger(__name__)

# How many jobs one drain pass claims. Bounded so a single pass can't run
# for an unbounded time and get killed halfway by a request timeout —
# whatever is left is still queued and the next pass picks it up.
DEFAULT_DRAIN_LIMIT = 200

# Concurrent grades in flight. Each one holds a DB connection for the
# whole Anthropic round trip, and the pool (10 + 20 overflow) is SHARED
# with live teacher and student traffic — so this is a ceiling on how
# much of the app's connection budget a drain may occupy, not a
# throughput knob. Matches the limits the generation and diagnosis
# pipelines already use for the same reason.
_MAX_CONCURRENT_GRADES = 5
_SLOTS = asyncio.Semaphore(_MAX_CONCURRENT_GRADES)

# What actually happened to a job, which is not the same question as
# "did the drain error". See `_finish`.
_GRADED = "graded"    # a grade landed
_SKIPPED = "skipped"  # nothing to grade, and nothing coming
_FAILED = "failed"    # should have worked; retry or park
_HANDED_OFF = "handed_off"  # reclaimed by another drain before its turn


def _now() -> datetime:
    return datetime.now(UTC)


async def enqueue_submission(
    db: AsyncSession,
    submission_id: uuid.UUID,
    assignment: Assignment,
    *,
    requested_by_id: uuid.UUID | None = None,
    run_now: bool = False,
    revive_done: bool = False,
) -> bool:
    """Record that a submission owes an AI grade.

    `scheduled_for` is the whole policy:

    - `run_now` (a teacher pressed something) → now, picked up next drain.
    - assignment has a `due_at` → the student's effective due date (their
      section's, or their extension), so a section grades together and
      shares one cached prefix, and nobody is graded before their own
      deadline. A submission arriving after
      the due date gets a past timestamp, i.e. the next drain — late work
      grades automatically, just without the grouping discount.
    - no `due_at` → NULL. There is no moment that means "the class is
      in", so it waits for a teacher rather than being graded one-at-a-
      time at full price. It still shows in their to-review count.

    Idempotent on `submission_id`. A re-enqueue (a teacher's "Grade with
    AI" / "Grade all", or the student confirming after one) resets a
    `queued`, `failed` or `skipped` row to queued with a fresh retry
    budget, but never lowers a row that a teacher has explicitly asked to
    run now back to a future schedule.

    A `running` or `done` row is left exactly as it is, and that is the
    double-grade guard. Several callers can reach the same submission
    close together — a double-clicked "Grade with AI", "Grade all"
    racing it, a retried confirm — and resetting a `running` job to
    `queued` would let a second drain claim it and bill the same grade
    twice in parallel. `done` means a grade landed; changing it is a
    regrade's job, not a re-queue's.

    `revive_done` is for the teacher's buttons only, and only once the
    caller has checked `ai_grade_block` — i.e. the submission carries no
    grade data at all. A `done` job then means the drain saw a grade
    that has since gone: the teacher hand-graded before the due date
    (the drain skips the LLM and closes the job `done`), then cleared
    it. Without the revive the button showed, the click wrote nothing,
    and the grade never came. `running` is never revived.

    Returns whether a row was written — False means the job was
    running (or `done`, without `revive_done`), so nothing new is on its
    way from this call.
    """
    scheduled_for = _now() if run_now else await _student_due(db, assignment, submission_id)

    values: dict[str, Any] = {
        "submission_id": submission_id,
        "assignment_id": assignment.id,
        "status": STATUS_QUEUED,
        "scheduled_for": scheduled_for,
        "attempts": 0,
        "last_error": None,
        "requested_by_id": requested_by_id,
        "started_at": None,
        "finished_at": None,
    }
    stmt = pg_insert(GradingJob).values(**values)
    result = cast("CursorResult[Any]", await db.execute(
        stmt.on_conflict_do_update(
            index_elements=["submission_id"],
            set_={
                "status": STATUS_QUEUED,
                "attempts": 0,
                "last_error": None,
                "started_at": None,
                "finished_at": None,
                "requested_by_id": stmt.excluded.requested_by_id,
                # Explicit: `pg_insert` does not fire the column's
                # `onupdate`, so without this a re-enqueued row keeps
                # the timestamp of its original insert and looks stale
                # to anything ordering by it.
                "updated_at": _now(),
                # least() keeps the EARLIER of the two schedules, and
                # treats NULL as "no opinion" rather than "never". A
                # teacher pressing "Grade now" on a not-yet-due
                # submission must win over the due date; re-confirming a
                # submission a teacher already queued must not push it
                # back out to Friday.
                "scheduled_for": _earliest(
                    GradingJob.scheduled_for, stmt.excluded.scheduled_for,
                ),
            },
            where=GradingJob.status.notin_(
                (STATUS_RUNNING,) if revive_done
                else (STATUS_RUNNING, STATUS_DONE),
            ),
        ),
    ))
    return bool(result.rowcount)


def _earliest(existing: Any, incoming: Any) -> Any:
    """Earlier of two nullable timestamps, where NULL means "unscheduled".

    Postgres `least()` already ignores NULLs, which is exactly the
    semantic wanted: an unscheduled row meeting a scheduled one becomes
    scheduled, and a scheduled row meeting an unscheduled one keeps its
    schedule.
    """
    from sqlalchemy import func

    return func.least(existing, incoming)


# Why a teacher's "Grade with AI" / "Grade all" can't act on a
# submission. None means it can. The review page renders these as the
# reason in place of a button that would do nothing.
BLOCK_AI_DISABLED = "ai_disabled"
BLOCK_GRADED = "graded"
BLOCK_FLAGGED = "flagged"
BLOCK_UNREADABLE = "unreadable"
BLOCK_TOO_LONG = "too_long"
BLOCK_NO_EXTRACTION = "no_extraction"
BLOCK_EXTRACTING = "extracting"
BLOCK_AWAITING_CONFIRMATION = "awaiting_confirmation"

# Reading a submission is a background Vision call that normally lands
# within a minute or two of submit. Work with no reading younger than
# this is presumed still being read, not failed — the review page says
# "reading…" rather than filing it under "can't be AI-graded". There is
# no extraction-status column to ask instead; past this window a missing
# reading is treated as a failed one.
EXTRACTION_GRACE = timedelta(minutes=15)

# How long work the student hasn't confirmed waits for them before the
# teacher may AI-grade it anyway. The confirm screen opens the moment the
# read lands, and the homework page sends them back to it, so a student
# who hasn't tapped Confirm a day after turning in has walked away from
# it — and without this the submission could never be AI-graded at all:
# confirm is the only thing that queues it, and this rule refused the
# teacher's own button forever. Past the window it is the teacher's
# call; they review every AI grade, and the review page already says the
# reading was never confirmed (`needsReadingCheck`). Teacher-triggered
# only: nothing grades unconfirmed work on its own, and the integrity
# check, a conversation with the student, still waits for the confirm.
CONFIRM_WINDOW = timedelta(hours=24)


def has_any_grade(grade: SubmissionGrade | None) -> bool:
    """Does this submission carry grade data of ANY kind?

    The teacher-triggered path is first grading only, never a regrade,
    so this errs wide. Every way a grade gets onto the row counts:

    - an AI grade — `ai_score` / `ai_breakdown`, which outlive a teacher
      clearing the live grade, so a cleared AI grade still reads graded;
    - a hand grade, including a partial one — `PATCH /grade` writes
      `breakdown` AND a `final_score` averaged over just the problems
      scored so far, so a single scored problem already sets both;
    - a review stamp, or a legacy `teacher_score`;
    - a grade that was published and later un-graded — `published_*`
      still holds what the student was shown.

    `teacher_notes` alone is not a grade, and `ai_grading_status` is a
    disposition (why there's no grade), handled by the caller.
    """
    if grade is None:
        return False
    return any((
        grade.final_score is not None,
        grade.ai_score is not None,
        bool(grade.ai_breakdown),
        grade.teacher_score is not None,
        bool(grade.breakdown),
        grade.graded_at is not None,
        grade.reviewed_at is not None,
        grade.published_final_score is not None,
        bool(grade.published_breakdown),
    ))


def _json_has_content(col: Any) -> ColumnElement[bool]:
    # Python's `bool()` on a JSON value: SQL NULL, JSON null and an empty
    # list or object are all falsy.
    return and_(col.is_not(None), sql_cast(col, String).notin_(["null", "[]", "{}"]))


def has_any_grade_clause() -> ColumnElement[bool]:
    """`has_any_grade` as a SQL condition on `SubmissionGrade`, for a
    guarded write that must not land once any grade data exists. Same
    fields, same truthiness — `tests/test_grading_queue_has_any_grade.py`
    pins the two together."""
    return or_(
        SubmissionGrade.final_score.is_not(None),
        SubmissionGrade.ai_score.is_not(None),
        _json_has_content(SubmissionGrade.ai_breakdown),
        SubmissionGrade.teacher_score.is_not(None),
        _json_has_content(SubmissionGrade.breakdown),
        SubmissionGrade.graded_at.is_not(None),
        SubmissionGrade.reviewed_at.is_not(None),
        SubmissionGrade.published_final_score.is_not(None),
        _json_has_content(SubmissionGrade.published_breakdown),
    )


def reading_closed_clause(submission_id: Any) -> ColumnElement[bool]:
    """SQL: the AI has graded this submission's reading, or is grading
    it right now — so the student can no longer change or dispute it.

    Only reachable for unconfirmed work past `CONFIRM_WINDOW`, which the
    teacher sent to the grader. A confirm landing after that would store
    corrections the grade never saw (the confirm's own enqueue leaves a
    `done` job alone, and a `running` one has already read the work), and
    a flag would leave an AI grade on a reading the student disputes.
    Both endpoints refuse once this holds, atomically in their UPDATE.

    AI grade data only (`ai_score` / `ai_breakdown`, which outlive a
    teacher clearing the live grade): a teacher's hand grade is made
    from the photos with the student's corrections overlaid, so a later
    confirm or flag still reaches the teacher, as it always has.
    """
    return or_(
        select(SubmissionGrade.id).where(
            SubmissionGrade.submission_id == submission_id,
            or_(
                SubmissionGrade.ai_score.is_not(None),
                _json_has_content(SubmissionGrade.ai_breakdown),
            ),
        ).exists(),
        select(GradingJob.id).where(
            GradingJob.submission_id == submission_id,
            GradingJob.status == STATUS_RUNNING,
        ).exists(),
    )


async def reading_closed_ids(
    db: AsyncSession, submission_ids: list[uuid.UUID],
) -> set[uuid.UUID]:
    """Which of these submissions `reading_closed_clause` holds for."""
    if not submission_ids:
        return set()
    return set((await db.execute(
        select(Submission.id).where(
            Submission.id.in_(submission_ids),
            reading_closed_clause(Submission.id),
        )
    )).scalars().all())


def ai_grade_block(
    sub: Submission,
    grade: SubmissionGrade | None,
    assignment: Assignment,
) -> str | None:
    """Can a teacher send this submission to the AI grader? None = yes.

    One rule, shared by the per-student button, "Grade all" and the
    count on it, so the label and the action can't disagree.

    Requires the student to have confirmed the reading, for the first
    `CONFIRM_WINDOW` after they turned it in. Work the student hasn't
    looked at yet waits for them — grading it would grade a reading
    they may still correct. Past the window their silence stops
    blocking: unconfirmed work would otherwise never be AI-gradeable,
    since only the confirm queues it. Work they flagged ("reader
    got something wrong") is never AI-graded: the flag stores no edits,
    so the only transcription is the one the student says is wrong, and
    grading it turns a misread into a deduction. The teacher grades it
    from the photo.

    Beyond that, a reading worth grading: an extraction exists and
    clears the same unreadable bar the submit pipeline and the drain
    apply. A hand grade the teacher cleared (and never published)
    leaves no grade data, so that submission is eligible again.
    """
    from api.core.grading_ai import (
        GRADING_STATUS_SKIPPED_TOO_LONG,
        GRADING_STATUS_SKIPPED_UNREADABLE,
    )
    from api.core.integrity_ai import UNREADABLE_THRESHOLD

    if not assignment.ai_grading_enabled:
        return BLOCK_AI_DISABLED
    if has_any_grade(grade):
        return BLOCK_GRADED
    if sub.extraction_flagged_at is not None:
        return BLOCK_FLAGGED
    if sub.extraction is None:
        if sub.submitted_at and _now() - sub.submitted_at < EXTRACTION_GRACE:
            return BLOCK_EXTRACTING
        return BLOCK_NO_EXTRACTION
    if (
        grade is not None
        and grade.ai_grading_status == GRADING_STATUS_SKIPPED_UNREADABLE
    ) or sub.extraction.get("confidence", 0.0) < UNREADABLE_THRESHOLD:
        return BLOCK_UNREADABLE
    # The grader already ran out of output room on this homework; the
    # same work would truncate the same way, so don't offer it again.
    if (
        grade is not None
        and grade.ai_grading_status == GRADING_STATUS_SKIPPED_TOO_LONG
    ):
        return BLOCK_TOO_LONG
    if sub.extraction_confirmed_at is None and (
        sub.submitted_at is None or _now() - sub.submitted_at < CONFIRM_WINDOW
    ):
        return BLOCK_AWAITING_CONFIRMATION
    return None


async def reschedule_assignment(
    db: AsyncSession, assignment: Assignment,
) -> int:
    """Re-point an assignment's queued jobs at each student's current due
    date (their section's, or their extension).

    Enqueue-time scheduling is a snapshot, and `enqueue_submission`'s
    `least()` can only ever move a job EARLIER — so nothing else in the
    system can react to a due date changing. Two ordinary teacher edits
    go wrong without this:

    - **Extending a deadline** (the most common edit by far) leaves the
      class scheduled at the old time, so it grades before the extension
      has run out. Students who used the extra days get graded on work
      they hadn't finished, and the class splits across two drains,
      losing the shared cache prefix as well.
    - **Clearing a due date** leaves rows sitting at a past timestamp
      that will still auto-grade on the next drain — directly
      contradicting the promise that NULL means "wait for a teacher".

    Only `queued` jobs move. A `running` one is mid-flight; `done`,
    `skipped` and `failed` are terminal and re-pointing them would
    silently re-grade work that is finished.

    A teacher's explicit "Grade now" IS overwritten here, and that is
    correct: editing the deadline afterwards is a later, more specific
    instruction about when this class should grade.
    """
    jobs = (await db.execute(
        select(GradingJob.id, Submission.student_id)
        .join(Submission, Submission.id == GradingJob.submission_id)
        .where(GradingJob.assignment_id == assignment.id, GradingJob.status == STATUS_QUEUED)
    )).all()
    if not jobs:
        return 0
    # Each student's own date: sections can differ, and so can extensions.
    due = await effective_due_dates(db, assignment, {sid for _, sid in jobs})
    by_date: dict[datetime | None, list[uuid.UUID]] = {}
    for job_id, student_id in jobs:
        by_date.setdefault(due[student_id], []).append(job_id)
    moved = 0
    # One UPDATE per distinct date: a section's, or an extension's.
    for at, job_ids in by_date.items():
        result = cast("CursorResult[Any]", await db.execute(
            update(GradingJob)
            .where(GradingJob.id.in_(job_ids), GradingJob.status == STATUS_QUEUED)
            .values(scheduled_for=at, updated_at=_now()),
        ))
        moved += int(result.rowcount or 0)
    return moved


async def _student_due(
    db: AsyncSession, assignment: Assignment, submission_id: uuid.UUID,
) -> datetime | None:
    student_id = (await db.execute(
        select(Submission.student_id).where(Submission.id == submission_id)
    )).scalar_one_or_none()
    if student_id is None:
        return assignment.due_at
    return await effective_due_at(db, assignment, student_id)


async def _reclaim_stale(db: AsyncSession) -> int:
    """Return abandoned `running` jobs to the queue.

    A worker that was deployed over or crashed leaves its jobs claimed
    forever; without this they are invisible work that never completes.
    Attempts is NOT incremented — the job never got its chance, and
    charging it an attempt would eventually park healthy work in
    `failed` purely because deploys happened.
    """
    cutoff = _now() - timedelta(minutes=STALE_RUNNING_MINUTES)

    # Out of budget: PARK, don't abandon. A submission that reliably
    # outlives its worker (a hang, an oversized payload, a drain killed
    # by a request timeout three times running) must not keep cycling
    # and burning a call every pass. But it must not be left `running`
    # either — nothing claims a `running` row and nothing revives one,
    # so it would sit invisible and ungradeable forever, in the feature
    # whose entire point is that work can't go missing. `failed` is
    # terminal AND revivable by the teacher's own button.
    parked = cast("CursorResult[Any]", await db.execute(
        update(GradingJob)
        .where(
            GradingJob.status == STATUS_RUNNING,
            GradingJob.started_at < cutoff,
            GradingJob.attempts >= MAX_ATTEMPTS,
        )
        .values(
            status=STATUS_FAILED,
            finished_at=_now(),
            last_error=(
                "abandoned mid-grade after "
                f"{MAX_ATTEMPTS} attempts — worker never reported back"
            ),
            updated_at=_now(),
        ),
    ))

    # Still in budget: back to the queue. Attempts is NOT incremented —
    # the job never got its chance, and charging it for a deploy would
    # park healthy work.
    requeued = cast("CursorResult[Any]", await db.execute(
        update(GradingJob)
        .where(
            GradingJob.status == STATUS_RUNNING,
            GradingJob.started_at < cutoff,
        )
        .values(status=STATUS_QUEUED, started_at=None, updated_at=_now()),
    ))
    return int(parked.rowcount or 0) + int(requeued.rowcount or 0)


async def _claim_due(db: AsyncSession, limit: int) -> list[GradingJob]:
    """Atomically claim up to `limit` jobs whose time has come.

    `WITH FOR UPDATE SKIP LOCKED` is what makes two drains running at
    once safe: each claims a disjoint set instead of both grabbing the
    same rows and grading (and billing) twice.

    `scheduled_for IS NOT NULL` is load-bearing — a NULL schedule means
    "no due date, waiting for a teacher", and treating it as due would
    auto-grade exactly the work we promised not to.
    """
    rows = (await db.execute(
        select(GradingJob)
        .where(
            GradingJob.status == STATUS_QUEUED,
            GradingJob.scheduled_for.is_not(None),
            GradingJob.scheduled_for <= _now(),
        )
        # Oldest schedule first so a backlog drains in the order it was
        # owed; assignment_id secondary so one class's jobs land in the
        # same claim and can share a cached prefix.
        .order_by(GradingJob.scheduled_for.asc(), GradingJob.assignment_id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )).scalars().all()

    for job in rows:
        job.status = STATUS_RUNNING
        job.started_at = _now()
        # No attempt charged here: a claimed job may wait its turn behind
        # `_SLOTS` and be reclaimed before it starts. `_grade_one` charges
        # the attempt when the grade actually begins.
    await db.commit()
    return list(rows)


async def _grade_one(
    job_id: uuid.UUID, submission_id: uuid.UUID, claimed_at: datetime | None,
) -> str:
    """Grade one submission in its own session. Never raises.

    Returns which outcome happened (`_GRADED` / `_SKIPPED` / `_FAILED`,
    or `_HANDED_OFF` when another drain reclaimed the job before its turn
    and this one stepped aside), NOT a bool. `_finish` treats the first
    three as deliberately distinct, and a bool collapses skipped into
    failed for every caller above — which is what the drain's counters
    report to a cron.

    Own session per job so one failure can't poison a sibling's
    transaction — the previous in-process implementation shared a
    session and rolled the whole batch back on any single error.
    """
    from api.core.extraction_edits import apply_extraction_edits
    from api.core.grading_ai import (
        GRADING_STATUS_SKIPPED_TOO_LONG,
        GRADING_STATUS_SKIPPED_UNREADABLE,
        record_grading_skip,
        run_ai_grading_for_submission,
    )
    from api.core.integrity_ai import UNREADABLE_THRESHOLD
    from api.models.assignment import Assignment

    try:
        # The connection is held across the Anthropic call below, so it
        # is only taken once we're ready to make it — see `_SLOTS`.
        async with get_session_factory()() as db:
            # Start the stale clock NOW, and only if this drain still owns
            # the job. `_claim_due` stamps a whole batch at once, but a big
            # class waits its turn behind `_SLOTS` — long-homework grades
            # run minutes each — so by claim time the back of the batch
            # could pass the stale window before it ever started, get
            # reclaimed by another drain, and be graded (and billed) twice.
            # The claim timestamp is the ownership token: if another drain
            # has reclaimed and re-claimed it, this one steps aside.
            #
            # The attempt is charged HERE, when the grade begins — not at
            # claim. Charging at claim let a backlog's tail, reclaimed and
            # re-claimed while it waited, burn its whole retry budget and
            # be parked `failed` without ever being graded.
            owned = cast("CursorResult[Any]", await db.execute(
                update(GradingJob)
                .where(
                    GradingJob.id == job_id,
                    GradingJob.status == STATUS_RUNNING,
                    GradingJob.started_at == claimed_at,
                )
                .values(
                    started_at=_now(),
                    attempts=GradingJob.attempts + 1,
                    updated_at=_now(),
                )
            ))
            if not owned.rowcount:
                return _HANDED_OFF
            await db.commit()

            sub = (await db.execute(
                select(Submission).where(Submission.id == submission_id)
            )).scalar_one_or_none()
            if sub is None or sub.extraction is None:
                # Nothing gradeable and nothing coming: close the job as
                # `skipped` rather than `done`. `done` would claim a
                # grade exists.
                await _finish(db, job_id, outcome=_SKIPPED, error=None)
                await db.commit()
                return _SKIPPED

            # Re-read the switch. It was checked at confirm time, but a
            # teacher can turn AI grading off in the days between then
            # and the due date — and if they have, billing them for a
            # grade they opted out of is not a defensible thing to do.
            assignment = (await db.execute(
                select(Assignment).where(Assignment.id == sub.assignment_id)
            )).scalar_one_or_none()
            if assignment is None or not assignment.ai_grading_enabled:
                await _finish(db, job_id, outcome=_SKIPPED, error=None)
                await db.commit()
                return _SKIPPED

            # The student disputed the reading. The queueing paths refuse
            # flagged work (`ai_grade_block`), but a job queued before
            # that rule — or revived by a retry — must not grade it here.
            if sub.extraction_flagged_at is not None:
                await _finish(db, job_id, outcome=_SKIPPED, error=None)
                await db.commit()
                return _SKIPPED

            extraction = apply_extraction_edits(
                sub.extraction, sub.extraction_edits,
            )
            if extraction is None:
                await _finish(db, job_id, outcome=_SKIPPED, error=None)
                await db.commit()
                return _SKIPPED

            # Second line of defence. The submit pipeline already gates
            # on this and declines to queue an unreadable submission at
            # all, so reaching here means the extraction changed between
            # queueing and draining — a student edit, a re-extraction.
            # Grade what's true now rather than what was true on Monday.
            if extraction.get("confidence", 0.0) < UNREADABLE_THRESHOLD:
                await record_grading_skip(
                    submission_id, db, GRADING_STATUS_SKIPPED_UNREADABLE,
                )
                await _finish(db, job_id, outcome=_SKIPPED, error=None)
                await db.commit()
                return _SKIPPED

            # Grade data appeared since this was queued (a hand grade, or
            # a cleared AI grade whose `ai_score` survives). The grader
            # would decline anyway; closing here stops that decline from
            # reading as "grader returned no grades" and being retried.
            # `done` when a live grade exists, `skipped` when only
            # residue does — `done` asserts a grade.
            existing = (await db.execute(
                select(SubmissionGrade)
                .where(SubmissionGrade.submission_id == submission_id)
            )).scalar_one_or_none()
            if has_any_grade(existing):
                outcome = (
                    _GRADED
                    if existing is not None and existing.final_score is not None
                    else _SKIPPED
                )
                await _finish(db, job_id, outcome=outcome, error=None)
                await db.commit()
                return outcome

            skip = await run_ai_grading_for_submission(
                submission_id, extraction, db, user_id=str(sub.student_id),
            )
            # Too long to grade in one call. Terminal: a retry sends the
            # same work and truncates the same way, paying each time. The
            # row carries the disposition, so the teacher sees why.
            if skip == GRADING_STATUS_SKIPPED_TOO_LONG:
                await _finish(db, job_id, outcome=_SKIPPED, error=None)
                await db.commit()
                return _SKIPPED
            # Did a grade actually land? `run_ai_grading_for_submission`
            # returns silently when the model hands back an empty
            # `grades` array — a call was paid for and nothing was
            # produced. Marking that `done` retires the job forever and
            # loses the work, which is the exact failure the queue
            # exists to prevent. Treat it as a failure so it retries.
            graded = (await db.execute(
                select(SubmissionGrade.final_score)
                .where(SubmissionGrade.submission_id == submission_id)
            )).scalar_one_or_none()
            if graded is None:
                await _finish(
                    db, job_id, outcome=_FAILED,
                    error="grader returned no grades",
                )
                await db.commit()
                return _FAILED

            await _finish(db, job_id, outcome=_GRADED, error=None)
            await db.commit()
            return _GRADED
    except Exception as exc:  # noqa: BLE001 — a failed job must park, not crash the drain
        logger.exception("grading job %s failed", job_id)
        try:
            async with get_session_factory()() as db:
                # An infrastructure stop — the daily cost cap tripping,
                # or the LLM circuit breaker opening — is not this
                # submission's fault, and it hits every job in the batch
                # at once. Charging each of them an attempt would park
                # whole classes in `failed` after one bad afternoon, and
                # nothing revives a failed job. Record the error, leave
                # the attempt uncharged, retry next drain.
                await _finish(
                    db, job_id,
                    outcome=_FAILED,
                    error=str(exc)[:2000],
                    charge_attempt=not _is_infrastructure_stop(exc),
                )
                await db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("could not record failure for grading job %s", job_id)
        return _FAILED


def _is_infrastructure_stop(exc: BaseException) -> bool:
    """Was this the platform saying "stop", rather than this submission
    being ungradeable?

    The daily spend cap and the LLM circuit breaker both fire for every
    job in flight at once. They mean "come back later", not "this one is
    broken", so they must not burn the retry budget of work that is
    perfectly gradeable tomorrow — three drains at a 5-minute cadence
    would otherwise park whole classes in `failed`, which nothing
    revives automatically.

    Keyed on the exception TYPE. This was previously a substring match
    on the message, which never actually matched: the cap raises "Daily
    cost limit reached" and the guard looked for "cost cap" / "daily
    cap" / "budget".
    """
    from api.core.cost_tracker import PlatformStopError

    return isinstance(exc, PlatformStopError)


async def _finish(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    outcome: str,
    error: str | None,
    charge_attempt: bool = True,
) -> None:
    """Close out a job.

    Three outcomes, deliberately distinct:

    - `_GRADED` — a grade landed. Terminal.
    - `_SKIPPED` — there was nothing to grade and nothing is coming (no
      extraction, AI grading switched off, unreadable, too long to grade). Terminal, but
      NOT `done`: `done` asserts a grade exists, and something reading
      this table to answer "is this class graded?" would be misled.
    - `_FAILED` — it should have worked and didn't. Back to `queued` for
      another go, or parked once the retry budget is spent.

    `charge_attempt=False` is for platform-level stops (the daily spend
    cap, the LLM circuit breaker) that hit every job in the batch at
    once: it refunds the attempt `_grade_one` charged when the grade
    began. Keeping those charges would park entire classes in `failed`
    after one bad afternoon, and nothing revives a failed job.
    """
    job = (await db.execute(
        select(GradingJob).where(GradingJob.id == job_id)
    )).scalar_one_or_none()
    if job is None:
        return

    if outcome == _GRADED:
        job.status = STATUS_DONE
        job.finished_at = _now()
        job.last_error = None
        return
    if outcome == _SKIPPED:
        job.status = STATUS_SKIPPED
        job.finished_at = _now()
        job.last_error = None
        return

    job.last_error = error
    if not charge_attempt:
        # Refund the attempt `_grade_one` charged when the grade began,
        # so a platform stop costs nothing but time.
        job.attempts = max(0, job.attempts - 1)
        job.status = STATUS_QUEUED
        job.started_at = None
        return
    if job.attempts >= MAX_ATTEMPTS:
        job.status = STATUS_FAILED
        job.finished_at = _now()
    else:
        job.status = STATUS_QUEUED
        job.started_at = None


async def _run_group(jobs: list[GradingJob]) -> Counter[str]:
    """Run one assignment's claimed jobs, warming the cache prefix first.

    See the module docstring: the first call is awaited alone so it
    writes the shared prefix, and the rest then read it. Fanning all of
    them out at once would make every call miss.

    Returns a tally keyed by outcome (`_GRADED` / `_SKIPPED` / `_FAILED` /
    `_HANDED_OFF`) rather than a succeeded/failed pair — see `_grade_one`.
    """
    tally: Counter[str] = Counter()
    if not jobs:
        return tally

    first, rest = jobs[0], jobs[1:]
    tally[await _grade_one(first.id, first.submission_id, first.started_at)] += 1

    async def _bounded(job: GradingJob) -> str:
        # Every in-flight grade holds a DB connection for the whole
        # Anthropic round trip. The app's pool is 10 + 20 overflow and is
        # SHARED with live teacher and student traffic, so an unbounded
        # fan-out over a 30-student class starves the API and everyone
        # gets pool timeouts while a drain runs. Same guard the
        # generation and diagnosis pipelines already use.
        async with _SLOTS:
            return await _grade_one(job.id, job.submission_id, job.started_at)

    if rest:
        results = await asyncio.gather(
            *(_bounded(j) for j in rest), return_exceptions=False,
        )
        tally.update(results)
    return tally


async def drain(limit: int = DEFAULT_DRAIN_LIMIT) -> dict[str, int]:
    """One drain pass. Safe to call concurrently with itself."""
    async with get_session_factory()() as db:
        reclaimed = await _reclaim_stale(db)
        await db.commit()
        claimed = await _claim_due(db, limit)

    by_assignment: dict[uuid.UUID, list[GradingJob]] = {}
    for job in claimed:
        by_assignment.setdefault(job.assignment_id, []).append(job)

    tally: Counter[str] = Counter()
    # Assignments run one after another rather than all at once: each
    # group's first call is warming its own prefix, and overlapping the
    # groups would put every warm-up call in flight simultaneously.
    for group in by_assignment.values():
        tally.update(await _run_group(group))

    # `skipped` is reported separately from `failed` on purpose. A skip
    # ("unreadable photo", "teacher switched AI grading off") is a closed
    # door, not a malfunction — folding it into `failed` pages someone
    # for a non-problem AND hides the real failure count in a mixed
    # batch, which is the opposite of what these counters are for (see
    # api.routes.grading_drain).
    return {
        "reclaimed": reclaimed,
        "claimed": len(claimed),
        "assignments": len(by_assignment),
        "succeeded": tally[_GRADED],
        "skipped": tally[_SKIPPED],
        "failed": tally[_FAILED],
        "handed_off": tally[_HANDED_OFF],
    }
