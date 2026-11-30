"""Whose LLM call is it? One rule, used by every admin number.

A call counts for a PERSON when they made it (`user_id`), OR it ran on a
submission they handed in, OR it ran on a submission to homework they set
(`submission → assignment.teacher_id`). The three arms cover students and
teachers alike: a student's arms are "made it" and "their submission"; a
teacher's are "made it" and "their homework". Grading and integrity calls
are billed to the student whose request they serve, so a teacher's number
is their own calls plus their students' work on their homework.

A call counts for a SCHOOL by the `school_id` stamped on it when it ran
(blank = "Internal": admin/system calls and pre-backfill rows) — never by
where its user sits today.

A call from the submission pipeline whose submission is gone
(`submission_id` NULL — the FK is ON DELETE SET NULL) is a "deleted
submission" call. It stays with the student who made it (`user_id`) and
its stamped school; it is never re-attributed to anyone else. Rows from
before the pipeline stamped `submission_id` at all (`SUBMISSION_STAMPED_SINCE`)
are NULL for that reason, not a delete, and are not labelled.

Two shapes of the same rule:

* `calls_of(user_id)` — a WHERE clause for one person's calls.
* `call_owners(*where)` — (call_id, owner_id) pairs for grouped rollups
  (a cost per teacher, per user). A call appears once per owner, so
  summing per owner never double counts, and the owners of one call can
  be several people (the student and their teacher).
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, or_, select, union
from sqlalchemy.sql.selectable import Subquery

from api.core.llm_client import LLMMode
from api.models.assignment import Assignment, Submission
from api.models.llm_call import LLMCall
from api.models.user import User

# Functions that run on a student's submission and carry its id. A row of
# one of these with no submission_id lost its submission to a delete.
SUBMISSION_FUNCTIONS: frozenset[str] = frozenset({
    LLMMode.AI_GRADING,
    LLMMode.DRAWING_CHECK,
    LLMMode.GRAPH_FEEDBACK,
    LLMMode.INTEGRITY_EXTRACT,
    LLMMode.INTEGRITY_AGENT,
    LLMMode.INTEGRITY_ANSWER_EQUIVALENCE,
    LLMMode.INTEGRITY_DIAGNOSE_WRONG,
})


# The first submission-pipeline call that carried its submission_id
# (measured on prod, read-only). The column was added in April with no
# backfill and the pipeline began stamping it here; every such call
# before this is NULL because it was never recorded, not because its
# submission was deleted.
SUBMISSION_STAMPED_SINCE = datetime(2026, 9, 6, 15, 22, tzinfo=UTC)


def is_deleted_submission_call(
    function: str, submission_id: object, created_at: datetime,
    deidentified_at: datetime | None,
) -> bool:
    """The row-level form of `deleted_submission_calls()`."""
    return (
        submission_id is None
        and deidentified_at is None
        and function in SUBMISSION_FUNCTIONS
        and created_at >= SUBMISSION_STAMPED_SINCE
    )


def deleted_submission_calls() -> ColumnElement[bool]:
    """Submission calls whose submission was deleted. A de-identified call
    lost its submission_id to the 60-day strip (api/core/deidentify.py), not
    to a delete, so it isn't one."""
    return and_(
        LLMCall.submission_id.is_(None),
        LLMCall.deidentified_at.is_(None),
        LLMCall.function.in_(SUBMISSION_FUNCTIONS),
        LLMCall.created_at >= SUBMISSION_STAMPED_SINCE,
    )


def calls_of(user_id: uuid.UUID | str) -> ColumnElement[bool]:
    """Calls that count for one person (student or teacher)."""
    their_submissions = select(Submission.id).where(Submission.student_id == user_id)
    their_homework = (
        select(Submission.id)
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .where(Assignment.teacher_id == user_id)
    )
    return or_(
        LLMCall.user_id == user_id,
        LLMCall.submission_id.in_(their_submissions),
        LLMCall.submission_id.in_(their_homework),
    )


def call_owners(*where: Any, owners_in: Select[Any] | None = None) -> Subquery:
    """(call_id, owner_id) for every call matching `where`, once per owner.

    `owners_in` (a select of user ids) keeps only those owners, inside
    each arm, so a page about a few people never aggregates the whole
    platform's calls.

    `union` (not union all) collapses a call that reaches the same person
    by two arms — a teacher who ran a call on a submission to their own
    homework is one owner, not two.
    """
    def only(owner: Any) -> list[Any]:
        return [] if owners_in is None else [owner.in_(owners_in)]

    made = select(LLMCall.id.label("call_id"), LLMCall.user_id.label("owner_id")).where(
        LLMCall.user_id.isnot(None), *where, *only(LLMCall.user_id),
    )
    handed_in = (
        select(LLMCall.id, Submission.student_id)
        .join(Submission, Submission.id == LLMCall.submission_id)
        .where(*where, *only(Submission.student_id))
    )
    set_by = (
        select(LLMCall.id, Assignment.teacher_id)
        .join(Submission, Submission.id == LLMCall.submission_id)
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .where(*where, *only(Assignment.teacher_id))
    )
    return union(made, handed_in, set_by).subquery("call_owners")


def not_preview() -> ColumnElement[bool]:
    """Not a teacher rehearsing their own homework as a preview student —
    by who made the call or whose submission it ran on. Real rows, not a
    customer's usage."""
    preview_users = select(User.id).where(User.is_preview.is_(True))
    preview_submissions = (
        select(Submission.id)
        .join(User, User.id == Submission.student_id)
        .where(User.is_preview.is_(True))
    )
    return and_(
        or_(LLMCall.user_id.is_(None), LLMCall.user_id.notin_(preview_users)),
        or_(
            LLMCall.submission_id.is_(None),
            LLMCall.submission_id.notin_(preview_submissions),
        ),
    )


def school_calls(school_id: uuid.UUID | str | None) -> ColumnElement[bool]:
    """Calls that count for a school; None = the Internal bucket."""
    if school_id is None:
        return LLMCall.school_id.is_(None)
    return LLMCall.school_id == school_id
