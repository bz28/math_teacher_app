"""Flows share one seed and run in order, so a flow that changes the seeded
homework breaks the flows after it: add_from_bank_on_homework once set it
to draft, and duplicate_homework (next in line) then failed with
"duplicating changed the source homework". Each flow's setup must leave
the seeded homework as it found it."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from api.database import get_session_factory
from api.models.assignment import Assignment
from tests.harness.flows_homework import add_from_bank_on_homework_flow
from tests.harness.seed import seed_world


class _NoUI:
    """A page that loads but whose every element times out: the flow stops
    right after its database setup, which is the part under test. A write
    moved after the flow's first click would go unchecked here; the nightly
    flow run (duplicate_homework after it) is what catches that."""

    async def goto(self, *_a: object, **_k: object) -> None:
        return None

    def __getattr__(self, _name: str) -> Any:
        return lambda *_a, **_k: self

    def __await__(self) -> Any:
        raise PlaywrightTimeoutError("no browser in this test")
        yield  # pragma: no cover — makes this a generator


class _Browser:
    @asynccontextmanager
    async def authed_page(self, *_a: object) -> AsyncIterator[_NoUI]:
        yield _NoUI()


async def _snapshot(assignment_id: str) -> tuple[str, Any, Any]:
    async with get_session_factory()() as s:
        hw = await s.get(Assignment, uuid.UUID(assignment_id))
        assert hw is not None
        return hw.status, hw.content, hw.problem_points


async def test_add_from_bank_on_homework_leaves_the_seeded_homework_alone() -> None:
    seed = await seed_world()
    before = await _snapshot(seed.assignment_id)

    result = await add_from_bank_on_homework_flow(
        _Browser(), "http://web", "http://api", seed,  # type: ignore[arg-type]
    )

    assert not result.passed  # stopped at the first click, as intended
    assert await _snapshot(seed.assignment_id) == before
