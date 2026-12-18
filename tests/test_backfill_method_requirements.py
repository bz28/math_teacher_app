"""The prepared AI backfill of method tags only ever adds, and a failed
AI call leaves the row alone (cold review round 2, PR #1130)."""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from api.core.method_requirements import normalize_tags
from api.database import get_session_factory
from api.models.question_bank import QuestionBankItem
from scripts.backfill_method_requirements import added_tags, main

pytestmark = pytest.mark.asyncio

AI_SHOW = {"type": "show_prove", "phrase": "Explain why", "source": "ai"}
NET = {"type": "no_solving", "phrase": "Without solving", "source": "keyword"}


async def test_adds_only_types_the_row_lacks() -> None:
    assert added_tags([NET, AI_SHOW], [], normalize_tags) == [NET, AI_SHOW]
    found = [{"type": "no_solving", "phrase": "without solving", "source": "ai"},
             {"type": "exact_form", "phrase": "exact", "source": "ai"}]
    assert added_tags([NET], found, normalize_tags) == [NET, found[1]]


async def _seeded(world: dict[str, Any], tags: list[dict[str, Any]], teacher: bool = False) -> uuid.UUID:
    item_id = uuid.UUID(str(world["primary_id"]))
    async with get_session_factory()() as s:
        item = (await s.execute(select(QuestionBankItem).where(QuestionBankItem.id == item_id))).scalar_one()
        item.question = "Without solving, decide. Explain why."
        item.method_requirements = tags
        item.method_requirements_teacher_set = teacher
        await s.commit()
    return item_id


async def _tags(item_id: uuid.UUID) -> Any:
    async with get_session_factory()() as s:
        return (await s.execute(
            select(QuestionBankItem.method_requirements).where(QuestionBankItem.id == item_id)
        )).scalar_one()


@pytest.mark.parametrize("ai", [None, []])
async def test_a_failed_or_empty_call_never_drops_a_stored_tag(world: dict[str, Any], ai: Any) -> None:
    item_id = await _seeded(world, [NET, AI_SHOW])
    with patch("api.core.method_requirements._llm_method_requirements", new=AsyncMock(return_value=ai)):
        await main(apply=True)
    assert await _tags(item_id) == [NET, AI_SHOW]


async def test_apply_adds_the_ai_types_and_skips_teacher_rows(world: dict[str, Any]) -> None:
    item_id = await _seeded(world, [NET])
    found = [{"type": "exact_form", "phrase": "exact", "source": "ai"}]
    with patch("api.core.method_requirements._llm_method_requirements", new=AsyncMock(return_value=found)):
        await main(apply=True)
    assert await _tags(item_id) == [NET, found[0]]
    mine = [{"type": "show_prove", "phrase": "why", "source": "teacher"}]
    item_id = await _seeded(world, mine, teacher=True)
    with patch("api.core.method_requirements._llm_method_requirements", new=AsyncMock(return_value=found)):
        await main(apply=True)
    assert await _tags(item_id) == mine


async def test_apply_adds_only_ai_tags_that_meet_the_definitions(world: dict[str, Any]) -> None:
    """The Dec 18 prod run added Haiku tags without this check ("Explain your
    reasoning" as show_prove, "Write a two-column proof" as a method)."""
    item_id = await _seeded(world, [NET])
    found = [
        {"type": "show_prove", "phrase": "Explain why", "source": "ai"},
        {"type": "required_method", "phrase": "by graphing", "source": "ai"},
    ]
    with patch("api.core.method_requirements._llm_method_requirements", new=AsyncMock(return_value=found)):
        await main(apply=True)
    assert await _tags(item_id) == [NET]
