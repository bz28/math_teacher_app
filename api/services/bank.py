"""Shared bank ↔ assignment service helpers.

These helpers used to live inside ``api/routes/teacher_assignments.py``
which forced ``teacher_question_bank.py`` to import from another route
file just to reach them. Routes shouldn't import from routes — moving
the helpers here gives both routes a clean dependency on the service
layer instead.

Everything in this module is async + side-effect free at the orchestration
level (mutations are scoped to the SQLAlchemy session passed in).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.part_labels import is_multi_part
from api.models.assignment import Assignment
from api.models.question_bank import QuestionBankItem

logger = logging.getLogger(__name__)


async def snapshot_bank_items(
    db: AsyncSession,
    course_id: uuid.UUID,
    bank_item_ids: list[uuid.UUID],
) -> dict[str, Any]:
    """Validate the bank items belong to the course and are approved, then
    return a content dict that *references* them by id. The actual
    question text is JOINed in at read time so edits to the bank
    propagate live (the bank is the single source of truth).

    Stored shape:
        { "problem_ids": ["uuid1", "uuid2", ...] }
    """
    if not bank_item_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one question is required",
        )

    rows = (await db.execute(
        select(QuestionBankItem.id).where(
            QuestionBankItem.id.in_(bank_item_ids),
            QuestionBankItem.course_id == course_id,
            QuestionBankItem.status == "approved",
            # Variations (parent_question_id NOT NULL) are practice
            # scaffolding for their parent — they're served via the
            # student practice loop, NEVER as standalone HW primaries.
            # This is the single choke point for everything that
            # writes assignment.content.problem_ids: create assignment,
            # update assignment, approve+attach. Locking the rule here
            # closes every path at once.
            QuestionBankItem.parent_question_id.is_(None),
        )
    )).scalars().all()

    found = set(rows)
    missing = [str(i) for i in bank_item_ids if i not in found]
    if missing:
        # Disambiguate the error: if any of the missing ids exist as
        # variations, say so explicitly. Helps the teacher understand
        # *why* a generated similar can't be a HW primary.
        variation_ids = (await db.execute(
            select(QuestionBankItem.id).where(
                QuestionBankItem.id.in_(
                    [uuid.UUID(m) if isinstance(m, str) else m for m in missing],
                ),
                QuestionBankItem.parent_question_id.is_not(None),
            )
        )).scalars().all()
        if variation_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Generated practice variations can't be added to a homework as "
                    "standalone problems. They're automatically used as practice "
                    "scaffolding for their parent problem when approved."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Some questions aren't approved or don't belong to this course: {missing}"
            ),
        )

    return {"problem_ids": [str(b) for b in bank_item_ids]}


async def hydrate_assignment_content(
    db: AsyncSession, assignment: Assignment,
) -> dict[str, Any] | None:
    """Read assignment.content and return it with live `problems` joined
    from the bank. Backwards-compat fallback: if content is the legacy
    snapshot shape (`problems` with question text), return it as-is.

    Practice assignments don't use content.problem_ids — the approve
    path gates on `parent_question_id IS NULL` and rejects variations
    from being snapshotted, but practice items are variations by
    design (each one parented to a source HW primary). For those
    `problems` are the approved items `approved_practice_items` returns."""
    if assignment.type == "practice":
        items = await approved_practice_items(db, assignment)
        return {
            "problems": [
                {
                    "bank_item_id": str(it.id),
                    "position": pos,
                    "question": it.question,
                    "figure_svg": it.figure_svg,
                    "solution_steps": it.solution_steps,
                    "final_answer": it.final_answer,
                    # The student practice runner turns every problem
                    # into multiple choice from final_answer +
                    # distractors, so the teacher's view needs them to
                    # show what students actually pick from — so the
                    # same multi-part guard as the student payload.
                    "distractors": (
                        None if is_multi_part(it.question, it.final_answer) else it.distractors
                    ),
                    "difficulty": it.difficulty,
                }
                for pos, it in enumerate(items, start=1)
            ],
        }
    content = assignment.content
    if not isinstance(content, dict):
        return content
    # Legacy: pre-refactor snapshots stored full problem objects.
    if "problems" in content and "problem_ids" not in content:
        return content
    ids = content.get("problem_ids") or []
    if not ids:
        return {"problems": []}
    # Defensive: skip junk IDs rather than 500 the whole assignment view.
    # Log a warning so corruption is visible in monitoring instead of
    # silently masked behind a working UI.
    uuid_ids: list[uuid.UUID] = []
    for i in ids:
        try:
            uuid_ids.append(i if isinstance(i, uuid.UUID) else uuid.UUID(str(i)))
        except (ValueError, TypeError):
            logger.warning(
                "hydrate_assignment_content: dropping invalid UUID %r in assignment %s.content",
                i, assignment.id,
            )
            continue
    if not uuid_ids:
        return {"problems": []}
    rows = (await db.execute(
        select(QuestionBankItem).where(QuestionBankItem.id.in_(uuid_ids))
    )).scalars().all()
    by_id = {str(r.id): r for r in rows}
    problems = []
    for position, bid in enumerate(ids, start=1):
        item = by_id.get(str(bid))
        if not item:
            continue  # silently drop missing/deleted refs
        problems.append({
            "bank_item_id": str(item.id),
            "position": position,
            "question": item.question,
            "figure_svg": item.figure_svg,
            "solution_steps": item.solution_steps,
            "final_answer": item.final_answer,
            "difficulty": item.difficulty,
            # How it must be answered: the chips under each problem on
            # the homework page (teacher views only).
            "requires_drawing": bool(item.requires_drawing),
            "method_requirements": list(item.method_requirements or []),
        })
    return {"problems": problems}


async def load_problems_for_assignment(
    db: AsyncSession, assignment: Assignment,
) -> list[dict[str, Any]]:
    """Resolve an assignment's problem list into a hydrated
    `[{position, bank_item_id, question, final_answer, requires_drawing,
    method_requirements}]` in 1-based
    order, dropping any IDs that no longer reference a bank item.

    Shared by the Vision extraction call (to feed Vision the problems
    as context so it can attribute each step to a problem) and the
    AI grader (to build the answer-key section of the user message).
    Both consumers need identical ordering to keep position references
    consistent across calls.
    """
    pid_strs = problem_ids_in_content(assignment.content)
    if not pid_strs:
        return []
    pid_uuids: list[uuid.UUID] = []
    for s in pid_strs:
        try:
            pid_uuids.append(uuid.UUID(str(s)))
        except (ValueError, TypeError):
            continue
    if not pid_uuids:
        return []
    rows = (await db.execute(
        select(QuestionBankItem).where(QuestionBankItem.id.in_(pid_uuids))
    )).scalars().all()
    by_id = {it.id: it for it in rows}
    out: list[dict[str, Any]] = []
    for pos, pid in enumerate(pid_uuids, 1):
        item = by_id.get(pid)
        if not item:
            continue
        out.append({
            "position": pos,
            "bank_item_id": str(pid),
            "question": item.question,
            "final_answer": item.final_answer,
            "requires_drawing": bool(item.requires_drawing),
            "method_requirements": list(item.method_requirements or []),
        })
    return out


async def approved_practice_items(
    db: AsyncSession, practice: Assignment,
) -> list[QuestionBankItem]:
    """A practice set's approved items, in a stable order.

    Made from a homework: the homework's problem order, versions of one
    problem together, oldest first. Generation jobs run concurrently, so
    creation order alone scrambles the homework's order. Items whose
    parent left the homework go last.

    Written directly: the set's own problem list (`content.problem_ids`,
    kept by the approve path). A batch's items share one created_at, so
    creation order alone swaps them between loads. Items not on the list
    go last. The id breaks every remaining tie."""
    items = (await db.execute(
        select(QuestionBankItem)
        .where(
            QuestionBankItem.originating_assignment_id == practice.id,
            QuestionBankItem.status == "approved",
        )
        .order_by(QuestionBankItem.created_at.asc(), QuestionBankItem.id.asc())
    )).scalars().all()
    if practice.source_homework_id:
        source_content = (await db.execute(
            select(Assignment.content).where(Assignment.id == practice.source_homework_id)
        )).scalar_one_or_none()
        order = {pid: i for i, pid in enumerate(problem_ids_in_content(source_content))}
        # sorted() is stable, so ties keep the (created_at, id) order.
        return sorted(items, key=lambda it: order.get(str(it.parent_question_id), len(order)))
    order = {pid: i for i, pid in enumerate(problem_ids_in_content(practice.content))}
    return sorted(items, key=lambda it: order.get(str(it.id), len(order)))


def problem_ids_in_content(content: Any) -> list[str]:
    """Extract bank item IDs from an assignment content dict, handling
    both the new and legacy shapes."""
    if not isinstance(content, dict):
        return []
    if "problem_ids" in content and isinstance(content["problem_ids"], list):
        return [str(i) for i in content["problem_ids"]]
    if "problems" in content and isinstance(content["problems"], list):
        return [str(p.get("bank_item_id")) for p in content["problems"] if p.get("bank_item_id")]
    return []


async def rehome_shared_bank_items(db: AsyncSession, assignment: Assignment) -> int:
    """Before an assignment is deleted, hand the questions it originated
    that a homework in the course still uses (a same-course duplicate, Add
    from bank, a practice set's question picked onto a homework) to that
    homework, with their versions. `originating_assignment_id` cascades on
    delete, so without this the homework loses those problems. A version
    moves only with its own question, so a practice set's versions of
    homework questions still go with the set. Returns how many moved."""
    owned = (await db.execute(
        select(QuestionBankItem).where(QuestionBankItem.originating_assignment_id == assignment.id)
    )).scalars().all()
    if not owned:
        return 0
    others = (await db.execute(
        select(Assignment.id, Assignment.content)
        .where(
            Assignment.course_id == assignment.course_id,
            Assignment.id != assignment.id,
            Assignment.type == "homework",
        )
        .order_by(Assignment.created_at.desc())
    )).all()
    # Newest homework first: the copy the teacher is working on now.
    new_home: dict[str, uuid.UUID] = {}
    for other_id, content in others:
        for pid in problem_ids_in_content(content):
            new_home.setdefault(pid, other_id)
    moved: dict[uuid.UUID, uuid.UUID] = {
        item.id: new_home[str(item.id)] for item in owned if str(item.id) in new_home
    }
    # A version follows its question, and only when that question moves.
    for item in owned:
        if item.id not in moved and item.parent_question_id in moved:
            moved[item.id] = moved[item.parent_question_id]
    for item in owned:
        if item.id in moved:
            item.originating_assignment_id = moved[item.id]
    if moved:
        await db.flush()
    return len(moved)


async def used_in_assignments_map(
    db: AsyncSession, course_id: uuid.UUID,
) -> dict[str, list[dict[str, Any]]]:
    """For every assignment in the course (draft + published), return a
    map of bank_item_id → list of {id, title, type, status, unit_ids}
    entries. The unit_ids field lets the question bank UI group its
    Approved view by HW's units without a separate fetch.

    Drafts are included so the teacher sees their in-progress homework
    references; only published entries actually lock the bank item
    (see recompute_bank_locks)."""
    rows = (await db.execute(
        select(Assignment).where(Assignment.course_id == course_id)
    )).scalars().all()
    out: dict[str, list[dict[str, Any]]] = {}
    for a in rows:
        entry = {
            "id": str(a.id),
            "title": a.title,
            "type": a.type,
            "status": a.status,
            "unit_ids": [str(u) for u in (a.unit_ids or [])],
        }
        for pid in problem_ids_in_content(a.content):
            out.setdefault(pid, []).append(entry)
    return out


async def recompute_bank_locks(db: AsyncSession, course_id: uuid.UUID) -> None:
    """Recalculate `locked` for every bank item in a course based on
    whether any published assignment references it. Cheap enough — runs
    only on publish/unpublish."""
    used = await used_in_assignments_map(db, course_id)
    # Only published references lock the bank item; drafts can be edited freely.
    locked_ids = {
        pid for pid, refs in used.items()
        if any(r.get("status") == "published" for r in refs)
    }
    items = (await db.execute(
        select(QuestionBankItem).where(QuestionBankItem.course_id == course_id)
    )).scalars().all()
    for item in items:
        should_lock = str(item.id) in locked_ids
        if item.locked != should_lock:
            item.locked = should_lock


async def used_in_for_item(
    db: AsyncSession, item: QuestionBankItem,
) -> list[dict[str, Any]]:
    """Look up the assignments referencing this single bank item.
    Used by per-item endpoints so the response stays consistent with
    the list endpoint instead of returning a stale-empty `used_in`."""
    used = await used_in_assignments_map(db, item.course_id)
    return used.get(str(item.id), [])
