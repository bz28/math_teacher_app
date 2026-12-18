"""What a bank item's question text decides about grading, re-derived on save.

Two values follow from a question's wording: whether it asks for a drawing
(`requires_drawing`, api/core/drawing_requirement.py) and how it restricts
the way it is answered (`method_requirements`,
api/core/method_requirements.py). Generation and regeneration get both
free from the call that writes the question. Text no such call wrote — a
teacher's edit, an accepted Workshop rewrite — re-derives them here,
inside the save, so the response carries the final values. A value a
teacher has set is never re-derived.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from api.core.drawing_requirement import classify_requires_drawing
from api.core.method_requirements import classify_method_requirements
from api.models.question_bank import QuestionBankItem


async def _skip() -> None:
    return None


async def rederive_from_question(
    db: AsyncSession, item: QuestionBankItem, *, user_id: str,
    drawing: bool = True, tags: bool = True,
) -> None:
    """Re-derive the drawing flag and/or the method tags for the item's new
    question text. The two AI calls run side by side (each ~0.6 s, time
    boxed at 3 s). A teacher's setting can commit from another page
    meanwhile, so after the calls the row is re-read under a row lock
    (held only to this request's commit) and each value written only if
    the teacher still hasn't set it."""
    want_drawing = drawing and not item.requires_drawing_teacher_set
    want_tags = tags and not item.method_requirements_teacher_set
    if not (want_drawing or want_tags):
        return
    flag, found = await asyncio.gather(
        classify_requires_drawing(item.question, user_id=user_id) if want_drawing else _skip(),
        classify_method_requirements(item.question, user_id=user_id) if want_tags else _skip(),
    )
    # Every column: when the teacher's setting wins, the response must
    # carry their value, not the one loaded at the start of this request.
    await db.refresh(
        item,
        attribute_names=[
            "requires_drawing", "requires_drawing_teacher_set",
            "method_requirements", "method_requirements_teacher_set",
        ],
        with_for_update=True,
    )
    if want_drawing and not item.requires_drawing_teacher_set:
        item.requires_drawing = bool(flag)
    if want_tags and not item.method_requirements_teacher_set:
        item.method_requirements = list(found or [])


def tag_summary(tags: list[Any] | None) -> str:
    """Tags as one line for an edit record: `type: phrase; …`."""
    return "; ".join(
        f"{t.get('type')}: {t.get('phrase')}" for t in tags or [] if isinstance(t, dict)
    ) or "none"
