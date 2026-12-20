"""Erasing a person from Veradic's data: what we delete, what we keep, and how.

Two kinds of data are involved, and they are treated differently.

* **What the product shows people** (submissions, grades, teacher
  comments, tutoring chats): deleted outright with the person, through
  foreign-key cascades and `erase_user_content` below. Nothing here
  runs on a timer; it happens only when an account or school is deleted.
* **Our internal AI call log** (`llm_calls`): kept for debugging and cost
  tracking, but **de-identified**. On account deletion, the links to the
  person, their session and their submission are cleared, and their name
  and email are replaced in the logged text. After 60 days, only the
  students are cut out (api/core/ai_log_retention.py). Model, token and
  cost figures stay, so spend reporting doesn't change.

"De-identified", not "anonymized": we can remove the links and the names
we know, but a student can write anything in their own work. The privacy
policy uses the same word.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import ColumnElement, Select, Text, case, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.activity_log import ActivityLog
from api.models.assignment import Submission
from api.models.llm_call import LLMCall
from api.models.session import Session
from api.models.teacher_report import TeacherReport
from api.models.user import User

NAME_PLACEHOLDER = "[name]"


def name_pattern(names: Iterable[str | None]) -> str | None:
    """A case-insensitive Postgres regex matching each name, its parts, and email.

    A full name is matched whole and also by each part ("Ava Thompson" also
    matches "Ava" and "Thompson"), since people sign work with a first name.
    Parts shorter than 2 characters are skipped: a lone initial would match
    variables in the math. Longest alternatives come first so the whole name
    wins over its parts. `\\y` is Postgres's word boundary.
    """
    tokens: set[str] = set()
    for raw in names:
        name = (raw or "").strip()
        if not name:
            continue
        tokens.add(name)
        tokens.update(part for part in re.split(r"\s+", name) if len(part) >= 2)
    if not tokens:
        return None
    alternatives = "|".join(re.escape(t) for t in sorted(tokens, key=len, reverse=True))
    return rf"\y({alternatives})\y"


def _staff() -> Select[tuple[uuid.UUID]]:
    """Everyone who isn't a student: teachers and admins."""
    return select(User.id).where(User.role != "student")


# Names per regex. Postgres compiles each pattern into one automaton, and a
# whole school's roster in one (3,000 students, ~200 KB of alternatives)
# fails with "invalid memory alloc request". A few hundred compile in
# milliseconds; the batches are applied one after another in one UPDATE.
NAMES_PER_PATTERN = 200


def name_patterns(names: Iterable[str | None]) -> list[str]:
    """`name_pattern` over `names` in batches of NAMES_PER_PATTERN. A name's
    parts stay in its own batch, so the whole name still wins over them."""
    given = [n for n in names if n and n.strip()]
    batches = (given[i:i + NAMES_PER_PATTERN] for i in range(0, len(given), NAMES_PER_PATTERN))
    return [p for batch in batches if (p := name_pattern(batch))]


def _scrubbed(column: Any, patterns: list[str]) -> Any:
    for pattern in patterns:
        column = func.regexp_replace(column, pattern, NAME_PLACEHOLDER, "gi")
    return column


async def deidentify_llm_calls(
    db: AsyncSession,
    condition: ColumnElement[bool],
    names: Iterable[str | None] = (),
    *,
    students_only: bool = False,
) -> int:
    """Cut the matching AI calls loose from people. Returns rows changed.

    Clears user, session and submission links and replaces `names` in the
    logged input and output. The school link, model, tokens and cost stay.

    `students_only` (the 60-day pass) keeps the links that lead to a
    teacher or admin: their own user link and their own session. Every
    other link goes, the submission always (it is a student's), so no
    student stays linked, and staff calls still count for them.
    """
    values: dict[str, object] = {
        "user_id": None, "session_id": None, "submission_id": None,
        "deidentified_at": func.now(),
    }
    if students_only:
        values["user_id"] = case(
            (LLMCall.user_id.in_(_staff()), LLMCall.user_id), else_=None,
        )
        values["session_id"] = case(
            (LLMCall.session_id.in_(
                select(Session.id).where(Session.user_id.in_(_staff()))
            ), LLMCall.session_id),
            else_=None,
        )
    patterns = name_patterns(names)
    if patterns:
        values["input_text"] = _scrubbed(LLMCall.input_text, patterns)
        values["output_text"] = _scrubbed(LLMCall.output_text, patterns)
    result = await db.execute(
        update(LLMCall)
        .where(condition)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def erase_user_content(db: AsyncSession, user: User) -> None:
    """Everything a deleted account leaves behind that a cascade doesn't reach.

    Call before deleting the user row, in the same transaction. Submissions,
    grades, enrollments and integrity checks cascade from the user row;
    tutoring sessions (the chats), the AI call log and teacher reports only
    `SET NULL`, so without this they'd outlive the account with the person's
    words or name in them.
    """
    # A teacher's preview "student" (users.preview_owner_id) cascades away
    # with the teacher, so its trail is erased here too.
    people = (await db.execute(
        select(User.id, User.name, User.email)
        .where(or_(User.id == user.id, User.preview_owner_id == user.id))
    )).all()
    ids = [p.id for p in people]
    their_sessions = select(Session.id).where(Session.user_id.in_(ids))
    their_submissions = select(Submission.id).where(Submission.student_id.in_(ids))
    await deidentify_llm_calls(
        db,
        or_(
            LLMCall.user_id.in_(ids),
            LLMCall.session_id.in_(their_sessions),
            LLMCall.submission_id.in_(their_submissions),
        ),
        names=[value for p in people for value in (p.name, p.email)],
    )
    await db.execute(delete(Session).where(Session.user_id.in_(ids)))
    # Teacher reports outlive the person (their links SET NULL) and carry a
    # snapshot of names: drop the person's, and their name from the note.
    about: dict[str, object] = {"student_name": None}
    pattern = name_pattern(value for p in people for value in (p.name, p.email))
    if pattern:
        about["note"] = func.regexp_replace(TeacherReport.note, pattern, NAME_PLACEHOLDER, "gi")
    await db.execute(update(TeacherReport).where(TeacherReport.student_id.in_(ids)).values(**about))
    await db.execute(
        update(TeacherReport).where(TeacherReport.teacher_id.in_(ids))
        .values(teacher_name=None, teacher_email=None)
    )
    await _scrub_activity_emails(db, [p.email for p in people if p.email])


async def _scrub_activity_emails(db: AsyncSession, emails: list[str]) -> None:
    """The activity log keeps who did what (its rows outlive the people,
    target_id has no FK), but not a deleted person's email address, which
    older rows carry in their metadata (an invite, an activation, a delete)."""
    if not emails:
        return
    wanted = {e.lower() for e in emails}
    rows = (await db.execute(
        select(ActivityLog).where(or_(*(
            func.lower(ActivityLog.action_metadata.cast(Text)).contains(e) for e in wanted
        )))
    )).scalars().all()
    for row in rows:
        row.action_metadata = _without_emails(row.action_metadata, wanted)


def _without_emails(value: Any, emails: set[str]) -> Any:
    if isinstance(value, dict):
        return {k: _without_emails(v, emails) for k, v in value.items()}
    if isinstance(value, list):
        return [_without_emails(v, emails) for v in value]
    if isinstance(value, str) and value.lower() in emails:
        return "[deleted]"
    return value
