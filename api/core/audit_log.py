"""FERPA + activity audit-log helpers.

Two related logs:
- `log_student_record_access` — every teacher/admin read of a student
  record. Powers FERPA disclosure-tracking reports.
- `record_activity` — every notable actor write (admin, teacher OR
  student): deletes/role changes on the admin side, assignment/
  generation/grade mutations on the teacher side, and submission /
  practice / tutor milestones on the student side (via the
  `record_student_activity` wrapper). Powers procurement-required
  admin activity reports and the founder observability hub. Student
  events are what let one stream show a homework end to end —
  assigned, worked, submitted, graded — instead of only the halves a
  teacher performed.

Both helpers are designed to be called from inside route handlers
after authorization has already been confirmed. `record_activity` adds
a row to the caller's transaction without flushing or committing, so
the log lives or dies with the surrounding work. `log_student_record_access`
inserts its rows inside a SAVEPOINT on the caller's session and then
commits (a read has no other write to ride on). A failed insert rolls
back to the savepoint only: the caller's transaction stays usable and
nothing it loaded is expired, so where in a handler it's called doesn't
matter. (A second session would isolate it too, but holds a second pool
connection per read; see `llm_logging` for why that was ruled out.)

Helpers never raise: a transient DB error in the audit write must not
break the underlying request. Failures are logged and dropped.
"""

import logging
import uuid
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from fastapi import Request
from sqlalchemy import insert, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, Submission
from api.models.course import Course
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.student_record_access_log import StudentRecordAccessLog
from api.models.user import User

if TYPE_CHECKING:
    from api.middleware.auth import CurrentUser
    from api.models.question_bank import QuestionBankItem

logger = logging.getLogger(__name__)


def client_ip(request: Request | None) -> str | None:
    """Best-effort client IP. Falls back through X-Forwarded-For when
    we're behind a proxy (Railway / Vercel set this) to the direct
    connection address. Truncated to 45 chars for IPv6 column width.
    """
    if request is None:
        return None
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()[:45]
    if request.client and request.client.host:
        return request.client.host[:45]
    return None


def _as_uuid(value: uuid.UUID | str | None) -> uuid.UUID | None:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


async def log_student_record_access(
    db: AsyncSession,
    *,
    accessor_user_id: uuid.UUID | str,
    accessor_role: str,
    target_student_id: uuid.UUID | str | None,
    record_type: str,
    school_id: uuid.UUID | str | None,
    record_id: uuid.UUID | str | None = None,
    request: Request | None = None,
) -> None:
    """Record one teacher/admin read of a student record.

    `school_id` is the school whose record was read, and it is required
    because it is what a district's report filters on (the timeline and
    its CSV export scope by it). It is the school of the course the
    record belongs to, not the reader's: a Veradic admin has no school,
    and their reads of a district's students must still be in that
    district's report. Pass None only when the record has no school.
    Use `school_of_submission` / `schools_of_student` to find it.

    Inserted in a SAVEPOINT on `db`, then committed. On any failure the
    row is dropped and the read proceeds: a logging error must not 500 an
    already-authorized read. The caller's session is never rolled back,
    so nothing it loaded is expired, and order in the handler doesn't
    matter.
    """
    await log_student_record_accesses(
        db,
        accessor_user_id=accessor_user_id,
        accessor_role=accessor_role,
        record_type=record_type,
        reads=[(target_student_id, school_id, record_id)],
        request=request,
    )


AccessRead = tuple[uuid.UUID | str | None, uuid.UUID | str | None, uuid.UUID | str | None]
"""One read: (target student, school of the record, record id)."""


async def log_student_record_accesses(
    db: AsyncSession,
    *,
    accessor_user_id: uuid.UUID | str,
    accessor_role: str,
    record_type: str,
    reads: Iterable[AccessRead],
    request: Request | None = None,
) -> None:
    """Record every read of one record type that a page made, in one commit.

    For a page that shows several students' records (one row each, or
    one per school): the same contract as `log_student_record_access`,
    with duplicates dropped. An empty `reads` writes nothing, as a page
    that showed no student disclosed nothing.
    """
    try:
        unique = {(_as_uuid(t), _as_uuid(s), _as_uuid(r)): None for t, s, r in reads}
        if not unique:
            return
        ip = client_ip(request)
        accessor = _as_uuid(accessor_user_id)
        rows = [
            {
                "accessor_user_id": accessor,
                "accessor_role": accessor_role,
                "target_student_id": target,
                "record_type": record_type,
                "record_id": record,
                "school_id": school,
                "ip_address": ip,
            }
            for target, school, record in unique
        ]
        # A SAVEPOINT, not a second session (that costs a second pool
        # connection per read) and not a rollback of `db` (that expires
        # every object the handler loaded, and its next attribute read
        # 500s with MissingGreenlet). A Core insert puts nothing in the
        # identity map, so rolling back to the savepoint touches nothing
        # of the caller's.
        async with db.begin_nested():
            await db.execute(insert(StudentRecordAccessLog), rows)
        await db.commit()
    except Exception as exc:
        logger.exception("Failed to log student record access")
        await _reset_if_unusable(db, exc)


async def _reset_if_unusable(db: AsyncSession, exc: Exception) -> None:
    """Roll `db` back only when the failure left it unable to run SQL.

    The common failure, the insert itself (a constraint, a lock timeout, a
    bad value), is rolled back to the savepoint and leaves `db` usable:
    no rollback, so nothing the caller loaded is expired. A failed COMMIT,
    a failed flush of the caller's own pending changes before the
    savepoint, or a dropped connection leaves the session's transaction
    inactive or its connection invalid, and every later query in the
    handler would raise until it is rolled back. Rolling back there
    expires loaded objects, but the transaction is already gone.
    """
    tx = db.sync_session.get_transaction()
    dead_connection = isinstance(exc, DBAPIError) and exc.connection_invalidated
    if dead_connection or (tx is not None and not tx.is_active):
        try:
            await db.rollback()
        except Exception:
            logger.exception("Failed to reset the session after a failed access log")


async def school_of_submission(
    db: AsyncSession, submission_id: uuid.UUID
) -> uuid.UUID | None:
    """The school of the course a submission was handed in to."""
    return (await db.execute(
        select(Course.school_id)
        .join(Assignment, Assignment.course_id == Course.id)
        .join(Submission, Submission.assignment_id == Assignment.id)
        .where(Submission.id == submission_id)
    )).scalar_one_or_none()


async def schools_of_student(
    db: AsyncSession, student_id: uuid.UUID
) -> list[uuid.UUID | None]:
    """Every school with a part of this student's record, or [None].

    That is the school of each class they are in, and of each course they
    ever handed work in to: a student removed from a class keeps their
    submissions, and an admin's read of the student still shows them.
    `users.school_id` isn't enough: it holds one school and is not set on
    every path a student joins by. A whole-student read is logged once
    per school; [None] when the student has neither, so it is still
    logged.
    """
    enrolled = (
        select(Course.school_id)
        .join(Section, Section.course_id == Course.id)
        .join(SectionEnrollment, SectionEnrollment.section_id == Section.id)
        .where(SectionEnrollment.student_id == student_id)
    )
    handed_in = (
        select(Course.school_id)
        .join(Assignment, Assignment.course_id == Course.id)
        .join(Submission, Submission.assignment_id == Assignment.id)
        .where(Submission.student_id == student_id)
    )
    rows = (await db.execute(enrolled.union(handed_in))).scalars().all()
    return sorted(rows, key=lambda s: (s is None, str(s))) or [None]


async def record_activity(
    db: AsyncSession,
    actor: "CurrentUser",
    action: str,
    target_type: str,
    target_id: uuid.UUID | str | None = None,
    metadata: dict[str, Any] | None = None,
    request: Request | None = None,
    school_id: uuid.UUID | None = None,
) -> None:
    """Record one notable actor action (admin, teacher, or student).

    One best-effort call per mutation, wrapped so a logging failure
    NEVER fails the underlying request. Keep `metadata` SMALL — ids /
    counts / titles, never full student content.

    `school_id`: pass it explicitly when the caller already knows the
    school; otherwise it is looked up from the actor's
    `users.school_id` at write time (snapshot semantics), like
    LLM-call logging does. The override exists because that column is
    populated for TEACHERS ONLY — students affiliate through section
    enrollments (see `User.school_id`), so a student's lookup returns
    NULL and their events would silently vanish from every
    school-filtered dashboard query. Student callers resolve the
    school from the course they're already working in; see
    `record_student_activity`.

    Caller is responsible for committing the surrounding transaction.
    """
    try:
        try:
            # Run the lookup inside a SAVEPOINT. A driver-level failure of
            # this SELECT (a DB timeout/outage) leaves the asyncpg
            # transaction in an aborted state that a plain Python `except`
            # can't un-poison — so without the savepoint the caller's later
            # commit() would raise and roll back the teacher's ACTUAL
            # mutation (grade save, publish, etc.). begin_nested() rolls
            # back only to the savepoint, keeping the outer transaction (and
            # the caller's commit) healthy. Best-effort logging must never
            # touch the underlying write.
            if school_id is None:
                async with db.begin_nested():
                    school_id = (
                        await db.execute(
                            select(User.school_id).where(User.id == _as_uuid(actor.user_id))
                        )
                    ).scalar_one_or_none()
        except Exception:
            logger.warning("activity school lookup failed", exc_info=True)

        entry = ActivityLog(
            actor_user_id=_as_uuid(actor.user_id),
            actor_role=actor.role,
            school_id=school_id,
            action=action,
            target_type=target_type,
            target_id=_as_uuid(target_id),
            action_metadata=metadata,
            ip_address=client_ip(request),
        )
        db.add(entry)
    except Exception:
        logger.exception("Failed to record activity")


async def record_student_activity(
    db: AsyncSession,
    student: User,
    action: str,
    target_type: str,
    target_id: uuid.UUID | str | None = None,
    metadata: dict[str, Any] | None = None,
    *,
    school_id: uuid.UUID | None = None,
    request: Request | None = None,
) -> None:
    """Record one student lifecycle milestone.

    A thin wrapper over `record_activity` for the student routes, which
    hold a full `User` (via `get_current_user_full`) rather than the
    `CurrentUser` the admin/teacher routes carry. It exists so two
    easy-to-forget concerns live in exactly ONE place instead of at
    every student call site:

    1. `school_id` must be passed explicitly. `users.school_id` is a
       teachers-only column, so the default lookup returns NULL for a
       student and the event disappears from every school-scoped
       dashboard query — silently, with no error. Callers resolve it
       from the course they are already working in.
    2. `is_preview` is stamped into the metadata. A teacher clicking
       "Preview as student" gets a real shadow student account
       (`User.is_preview`), whose events are otherwise
       indistinguishable from a real child's and would inflate every
       engagement number. The rows are kept — a teacher previewing is
       itself signal — but the flag lets readers exclude them.

    Same contract as `record_activity`: best-effort, never raises, and
    the caller commits the surrounding transaction.
    """
    # Imported lazily: api.middleware.auth pulls in the route-layer
    # dependency graph, and this module is imported by it.
    from api.middleware.auth import CurrentUser

    tagged: dict[str, Any] = {**(metadata or {}), "is_preview": bool(student.is_preview)}
    await record_activity(
        db,
        CurrentUser(user_id=student.id, role=student.role, name=student.name or ""),
        action,
        target_type,
        target_id,
        tagged,
        request,
        school_id=school_id,
    )


async def record_question_edit(
    db: AsyncSession,
    item: "QuestionBankItem",
    kind: str,
    actor: "CurrentUser | None" = None,
    *,
    changes: list[tuple[str, str | None, str | None]] | None = None,
) -> None:
    """Record one teacher edit to a generated question.

    `changes` replaces the snapshot diff with explicit (field, before,
    after) triples, for edits that don't go through `snapshot_history`
    (the requires-drawing toggle). Diffing the snapshot there would
    re-report whatever the LAST content edit changed.

    Call AFTER the mutation. `snapshot_history` has already put the old
    question into `previous_question`, so both halves are on the item by
    then and no caller has to carry the before-text around.

    Why a dedicated table rather than `record_activity`: that log is a
    compliance surface with an explicit "keep metadata SMALL — ids /
    counts / titles" contract, and it's read for procurement reporting.
    Question bodies are neither small nor compliance data, and putting
    them there would degrade a surface someone else depends on to serve
    an analysis it was never shaped for.

    Emits ONE ROW PER CHANGED FIELD, because a bank item is the output
    of two different LLM calls: the question comes from
    `generate_questions`, the solution and final answer from `decompose`.
    A single PATCH that rewrites both is evidence against both prompts
    and must not collapse into one row.

    Records nothing for a field that didn't actually change — a teacher
    fixing a typo in the TITLE is not evidence about any prompt, and
    counting it would dilute the signal the admin pages exist to
    surface. A request that changed no tracked field records nothing at
    all.

    Never raises: the edit already happened, and failing to log it must
    not fail the teacher's request.
    """
    from api.models.question_edit import (
        FIELD_FINAL_ANSWER,
        FIELD_QUESTION,
        FIELD_SOLUTION,
        REJECT,
        QuestionEdit,
    )

    try:
        # (field, before, after) for every tracked field. `snapshot_history`
        # has already written each previous_* value, so both halves are on
        # the item and no caller carries them around.
        pairs: list[tuple[str, str | None, str | None]] = [
            (FIELD_QUESTION, item.previous_question, item.question),
            (
                FIELD_SOLUTION,
                _steps_text(item.previous_solution_steps),
                _steps_text(item.solution_steps),
            ),
            (FIELD_FINAL_ANSWER, item.previous_final_answer, item.final_answer),
            # Distractors are deliberately absent: `snapshot_history` has
            # no `previous_distractors`, so there is no before-value to
            # diff against. Treating a missing snapshot as "changed"
            # would mint a spurious row on every edit of any MCQ item.
            # Tracking them means extending the teacher-facing one-level
            # undo, which is a separate change.
        ]

        changed: list[tuple[str, str | None, str | None]]
        if changes is not None:
            changed = [(f, b, a) for f, b, a in changes if b != a]
        elif kind == REJECT:
            # Nothing changed — the teacher binned the question as written.
            # Record the rejected text with no replacement, so the drill-in
            # can still show what was thrown out.
            changed = [(FIELD_QUESTION, item.question, None)]
        else:
            changed = [(f, b, a) for f, b, a in pairs if b != a]

        if not changed:
            return

        school_id: uuid.UUID | None = None
        actor_id: uuid.UUID | None = None
        if actor is not None:
            actor_id = _as_uuid(actor.user_id)
            try:
                async with db.begin_nested():
                    school_id = (await db.execute(
                        select(User.school_id).where(User.id == actor_id)
                    )).scalar_one_or_none()
            except Exception:  # noqa: BLE001 — same savepoint guard record_activity uses
                logger.exception("question-edit school lookup failed")

        for field, before, after in changed:
            db.add(QuestionEdit(
                bank_item_id=item.id,
                edited_by_id=actor_id,
                school_id=school_id,
                kind=kind,
                field=field,
                before=before,
                after=after,
            ))
    except Exception:  # noqa: BLE001
        logger.exception("could not record question edit for item %s", item.id)


def _steps_text(steps: Any) -> str | None:
    """Flatten solution steps to the text a human reads when debugging.

    Stored as text rather than JSON because the only consumer is the
    admin drill-in's before/after diff — nothing re-parses it, and prose
    diffs far more legibly than a re-serialized object whose key order
    could change the string without the solution changing at all.
    """
    if not steps:
        return None
    if not isinstance(steps, list):
        return str(steps)
    parts: list[str] = []
    for i, s in enumerate(steps, start=1):
        if isinstance(s, dict):
            title = str(s.get("title") or "").strip()
            body = str(s.get("description") or "").strip()
            head = f"{i}. {title}" if title else f"{i}."
            parts.append(f"{head}\n{body}".strip())
        else:
            parts.append(f"{i}. {s}")
    return "\n\n".join(parts) or None
