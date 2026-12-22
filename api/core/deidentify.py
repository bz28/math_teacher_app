"""Erasing a person from Veradic's data: what we delete, what we keep, and how.

Two kinds of data are involved, and they are treated differently.

* **What the product shows people** (submissions, grades, teacher
  comments, tutoring chats): deleted outright with the person, through
  foreign-key cascades and `erase_user_content` below. Nothing here
  runs on a timer; it happens only when an account or school is deleted.
* **Our internal AI call log** (`llm_calls`): kept for debugging and cost
  tracking, but **de-identified**. On account deletion, the links to the
  person, their session and their submission are cleared, and their name
  and email are replaced in the logged text and in the grading text their
  teachers wrote (`scrub_class_texts`), which later prompts are built from. After 60 days every call is
  de-identified for evals (api/core/ai_log_retention.py): every link to a
  student, teacher, class or school goes, with names, emails and phone
  numbers in the text; the problem, the work, the AI's output and the
  grade stay, to test Veradic's grading and tutoring. Model, token and
  cost figures stay, and a daily rollup keeps the cost history.

"De-identified", not "anonymized": we can remove the links and the names
we know, but a student can write anything in their own work. The privacy
policy uses the same word.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import ColumnElement, Text, bindparam, cast, delete, exists, func, or_, select, union, update
from sqlalchemy.dialects.postgresql import ARRAY, array
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.class_rubric import rubric_revision
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, Submission, SubmissionGrade
from api.models.course import Course, CourseTeacher
from api.models.llm_call import LLMCall
from api.models.llm_payload import LLMPayload
from api.models.section_enrollment import SectionEnrollment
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


# Identifiers with no roster behind them, scrubbed from text in the 60-day
# pass: email addresses and US-style phone numbers (3-3-4 digits with
# separators, so the math's plain numbers stay).
EMAIL_PATTERN = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
PHONE_PATTERN = r"(\+?1[ .-]?)?\(?\y[0-9]{3}\)?[ .-][0-9]{3}[ .-][0-9]{4}\y"

# call_metadata keys that point at a person, a class or a school (a
# generation job and a bank item lead to a course and its teacher; an
# attached file's name can name a class or a student).
LINK_KEYS = (
    "assignment_id", "attached_doc_filenames", "bank_item_id", "check_id", "course_id",
    "generation_job_id", "practice_assignment_id", "school_id", "section_id", "session_id",
    "source_homework_id", "student_id", "submission_id", "teacher_id", "user_id",
)


def still_linked() -> ColumnElement[bool]:
    """A call the 60-day pass hasn't de-identified for evals: one an account
    delete de-identified still carries its school, job and metadata ids."""
    return or_(
        LLMCall.deidentified_at.is_(None),
        LLMCall.school_id.is_not(None),
        LLMCall.generation_job_id.is_not(None),
        LLMCall.call_metadata.op("?|")(cast(array(LINK_KEYS), ARRAY(Text))),
    )


def exact_pattern(phrases: Iterable[str | None], *, min_len: int = 4) -> str | None:
    """Whole phrases only (a course or school name), never their words:
    "Algebra" alone is math, "Lincoln HS Algebra P3" is a class. Course
    names under 4 characters are skipped (a "P1" would hit the math); a
    person's whole name passes `min_len=2` ("Li" is a name)."""
    given = sorted({p.strip() for p in phrases if p and len(p.strip()) >= min_len}, key=len, reverse=True)
    if not given:
        return None
    return r"\y(" + "|".join(re.escape(p) for p in given) + r")\y"


def eval_patterns(names: Iterable[str | None], phrases: Iterable[str | None] = ()) -> list[str]:
    """The 60-day pass's scrub, in order: emails and phones first (a name
    scrubbed inside an address, "lee.[name]@lincolnsd.org", would hide the
    rest of it), then whole course and school names, then people's names.
    The one source for AI call text and stored system prompts alike."""
    exact = exact_pattern(phrases)
    return [EMAIL_PATTERN, PHONE_PATTERN, *([exact] if exact else []), *name_patterns(names)]


async def deidentify_llm_calls(
    db: AsyncSession,
    condition: ColumnElement[bool],
    names: Iterable[str | None] = (),
    *,
    for_evals: bool = False,
    phrases: Iterable[str | None] = (),
) -> int:
    """Cut the matching AI calls loose from people. Returns rows changed.

    Clears user, session and submission links and replaces `names` in the
    logged input and output. The school link, model, tokens and cost stay.

    `phrases` (with for_evals) are replaced only whole: course and school
    names.

    `for_evals` (the 60-day pass) de-identifies to the NDPA 4.5 / NIST bar
    so the text can be kept to test Veradic's grading and tutoring: it also
    clears the school, the generation job (a teacher's) and every
    call_metadata key that points at a person, class or school, and
    replaces any email address or phone number left in the text. What
    stays is the problem, the work, the AI's output and the grade, with
    nothing that leads back to a student, teacher, class or school. The
    daily rollup keeps the school and teacher cost totals.
    """
    values: dict[str, object] = {
        "user_id": None, "session_id": None, "submission_id": None,
        "deidentified_at": func.now(),
    }
    patterns = name_patterns(names)
    if for_evals:
        values["school_id"] = None
        values["generation_job_id"] = None
        values["call_metadata"] = LLMCall.call_metadata.op("-")(cast(array(LINK_KEYS), ARRAY(Text)))
        patterns = eval_patterns(names, phrases)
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


# Patterns per UPDATE when scrubbing a stored prompt: a template retired
# after every school used it is scrubbed with every roster, and one
# statement nesting thousands of regexp_replace calls fails.
PATTERNS_PER_PROMPT_UPDATE = 50


def live_prompts() -> ColumnElement[bool]:
    """A stored prompt some call still uses that hasn't had the 60-day pass,
    including one an account delete de-identified whose school link stands."""
    return exists(select(LLMCall.id).where(LLMCall.system_prompt_id == LLMPayload.id, still_linked()))


async def deidentify_system_prompts(
    db: AsyncSession,
    payload_ids: list[uuid.UUID],
    names: Iterable[str | None] = (),
    phrases: Iterable[str | None] = (),
    *,
    stamp: bool = True,
) -> int:
    """Scrub stored system prompts (`llm_payloads`) with the calls' own
    patterns. A prompt can carry a teacher's rubric notes ("Jamie drops the
    sign"); a template with no names comes out byte-identical.

    `stamp` (the 60-day pass): only prompts no live call uses, with
    eval_patterns, then stamped so they're never scrubbed again, and kept.
    Without it (an account delete): only the person's whole name and
    email, at once. Never the parts of the name: a shared prompt would
    lose every "Will" and "an" in it, under everyone else's calls.

    A prompt whose text changed is re-keyed: its sha256 is the original
    text's, which a new call sending that text would otherwise attach to.
    A call logged in the same instant can still attach to the row by its
    old id (it read the id before the re-key); it then points at the
    scrubbed text, which hides nothing and leaks nothing. Returns rows
    scrubbed."""
    if not payload_ids:
        return 0
    where = [LLMPayload.id.in_(payload_ids), LLMPayload.kind == "system_prompt",
             LLMPayload.deidentified_at.is_(None)]
    if stamp:
        where.append(~live_prompts())
    rows = (await db.execute(select(LLMPayload.id, LLMPayload.text).where(*where))).all()
    if not rows:
        return 0
    ids = [r.id for r in rows]
    if stamp:
        patterns = eval_patterns(names, phrases)
    else:
        whole = exact_pattern(names, min_len=2)
        patterns = [whole] if whole else []
    if not patterns and not stamp:
        return 0
    for i in range(0, len(patterns), PATTERNS_PER_PROMPT_UPDATE):
        await db.execute(
            update(LLMPayload).where(LLMPayload.id.in_(ids))
            .values(text=_scrubbed(LLMPayload.text, patterns[i:i + PATTERNS_PER_PROMPT_UPDATE]))
            .execution_options(synchronize_session=False)
        )
    now = (await db.execute(select(LLMPayload.id, LLMPayload.text).where(LLMPayload.id.in_(ids)))).all()
    before = {r.id: r.text for r in rows}
    for row in now:
        values: dict[str, object] = {"char_len": len(row.text)}
        if stamp:
            values["deidentified_at"] = func.now()
        if row.text != before[row.id]:
            # Keyed off the row's own id: two rows that began with the same
            # text (one re-created after the other was re-keyed) never
            # collide on the unique sha256.
            values["sha256"] = func.encode(func.sha256(func.convert_to(
                "deidentified:" + cast(LLMPayload.id, Text), "UTF8")), "hex")
        await db.execute(update(LLMPayload).where(LLMPayload.id == row.id).values(**values)
                         .execution_options(synchronize_session=False))
    return len(ids)


async def erase_user_content(
    db: AsyncSession, user: User, *, scrub_activity: bool = True, scrub_classes: bool = True,
) -> None:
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
    their_calls = or_(
        LLMCall.user_id.in_(ids),
        LLMCall.session_id.in_(their_sessions),
        LLMCall.submission_id.in_(their_submissions),
    )
    # Prompts their calls sent can name them (a teacher's rubric note):
    # their names go now, since no roster will know them after this.
    await deidentify_system_prompts(
        db,
        [p for p in (await db.execute(select(LLMCall.system_prompt_id).where(
            their_calls, LLMCall.system_prompt_id.is_not(None)).distinct())).scalars() if p],
        [value for p in people for value in (p.name, p.email)],
        stamp=False,
    )
    await deidentify_llm_calls(
        db,
        or_(
            LLMCall.user_id.in_(ids),
            LLMCall.session_id.in_(their_sessions),
            LLMCall.submission_id.in_(their_submissions),
        ),
        names=[value for p in people for value in (p.name, p.email)],
    )
    # Their teachers' grading text can name them too ("Ava always drops the
    # sign"), and it is sent with every later grading call in the class.
    # (`scrub_classes=False` from a school erase, which deletes the classes next.)
    if scrub_classes:
        await scrub_class_texts(db, ids, [value for p in people for value in (p.name, p.email)])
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
    if scrub_activity:
        await scrub_activity_emails(db, [p.email for p in people if p.email])


async def scrub_class_texts(
    db: AsyncSession, student_ids: list[uuid.UUID], names: Iterable[str | None],
) -> int:
    """Replace a deleted student's whole name in what their teachers wrote
    for the grader: the class rubric (`Course.rubric`, whose revision is
    bumped so an editor opened before can't save the name back), each
    homework's rubric and answer key, and the rubric each grade froze
    (`SubmissionGrade.rubric_snapshot`, scrubbed alongside so the frozen
    copy still matches the live one and no grade reads as graded under an
    older rubric). These outlive the student and are sent with every later
    grading call, so a name left in them reaches new prompt rows.

    The account delete's own prompt scrub, applied to these: whole names
    and email addresses only (`exact_pattern`, `min_len=2`), never their
    parts. A one-word name is left alone here: the text is the teacher's
    and shared by the class, and "Will" or "Max" is also a word in it.
    Only string values change; JSON keys and shape stay.

    The classes are every class of the teachers who taught the student
    (where the student is enrolled or handed work in), since a teacher
    copies a homework, its rubric with it, to their other classes.
    Returns rows changed."""
    whole = exact_pattern((n for n in names if n and (len(n.split()) > 1 or "@" in n)), min_len=2)
    if not whole or not student_ids:
        return 0
    theirs = union(
        select(SectionEnrollment.course_id).where(SectionEnrollment.student_id.in_(student_ids)),
        select(Assignment.course_id).join(Submission, Submission.assignment_id == Assignment.id)
        .where(Submission.student_id.in_(student_ids)),
    ).subquery()
    teachers = select(CourseTeacher.teacher_id).where(CourseTeacher.course_id.in_(select(theirs.c[0])))
    in_courses = select(CourseTeacher.course_id).where(CourseTeacher.teacher_id.in_(teachers)).union(
        select(theirs.c[0]))
    targets: list[tuple[Any, Any, str, Any]] = []  # (model, id, column, value)
    for row in (await db.execute(select(Course.id, Course.rubric).where(
            Course.id.in_(in_courses), Course.rubric.is_not(None)))).all():
        targets.append((Course, row.id, "rubric", row.rubric))
    for row in (await db.execute(select(Assignment.id, Assignment.rubric, Assignment.answer_key).where(
            Assignment.course_id.in_(in_courses)))).all():
        targets.append((Assignment, row.id, "rubric", row.rubric))
        targets.append((Assignment, row.id, "answer_key", row.answer_key))
    for row in (await db.execute(
        select(SubmissionGrade.id, SubmissionGrade.rubric_snapshot)
        .join(Submission, Submission.id == SubmissionGrade.submission_id)
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .where(Assignment.course_id.in_(in_courses), SubmissionGrade.rubric_snapshot.is_not(None))
    )).all():
        targets.append((SubmissionGrade, row.id, "rubric_snapshot", row.rubric_snapshot))

    # A NUL can't go into a Postgres text[]; no name is hidden behind one.
    texts = sorted({t for *_, value in targets for t in _json_strings(value) if "\x00" not in t})
    if not texts:
        return 0
    given = bindparam("texts", texts, type_=ARRAY(Text))
    each = func.unnest(given).column_valued("value")
    scrubbed = {
        before: after for before, after in (await db.execute(
            select(each, _scrubbed(each, [whole]))
        )).all() if before != after
    }
    if not scrubbed:
        return 0
    changed = 0
    for model, row_id, column, value in targets:
        if not any(t in scrubbed for t in _json_strings(value)):
            continue
        new_value = _json_replaced(value, scrubbed)
        if model is Course and isinstance(new_value, dict):
            new_value["rev"] = rubric_revision(value) + 1
        await db.execute(
            update(model).where(model.id == row_id)
            .values({column: new_value})
            .execution_options(synchronize_session=False)
        )
        changed += 1
    return changed


def _json_strings(value: Any) -> Iterable[str]:
    """Every string value in a JSON document (not its keys)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _json_strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _json_strings(v)


def _json_replaced(value: Any, replacements: dict[str, str]) -> Any:
    if isinstance(value, str):
        return replacements.get(value, value)
    if isinstance(value, dict):
        return {k: _json_replaced(v, replacements) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_replaced(v, replacements) for v in value]
    return value


async def scrub_activity_emails(db: AsyncSession, emails: list[str]) -> None:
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
