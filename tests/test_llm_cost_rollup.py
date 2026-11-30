"""The daily cost rollup (api/core/llm_cost_rollup.py) and the Spend charts
that read it for days older than 60 days.

What it must do: the retention pass strips students out of calls older
than 60 days, and the cost charts for those days must read exactly as
they did before, per school, teacher, call type and model, with preview
work still left out. Only the per-student breakdown changes, by design.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, inspect, select, update

from api.core.ai_log_retention import run_retention
from api.database import get_session_factory
from api.models.assignment import Submission
from api.models.llm_call import LLMCall
from api.models.llm_cost_daily import LLMCostDaily
from api.routes.admin_helpers import Window
from api.routes.admin_spend import SpendScope, _total, spend_facts
from tests.test_admin_spend import _call, _get, _rows, _seed, _user

OLD = (datetime.now(UTC) - timedelta(days=90)).replace(hour=15, minute=0, second=0, microsecond=0)
RANGE = {"from": OLD.date().isoformat(), "to": OLD.date().isoformat()}


async def _age_every_call() -> None:
    async with get_session_factory()() as s:
        await s.execute(update(LLMCall).values(created_at=OLD))
        await s.commit()


async def _retain() -> dict[str, int]:
    async with get_session_factory()() as s:
        return await run_retention(s)


async def _views(client: AsyncClient, w: Any) -> dict[str, Any]:
    return {
        (group, internal): _rows(await _get(client, w, group_by=group, include_internal=internal, **RANGE))
        for group in ("school", "teacher", "function", "model")
        for internal in (False, True)
    }


def _numbers(views: dict[str, Any]) -> dict[Any, Any]:
    return {
        k: {label: (r["calls"], pytest.approx(r["cost"])) for label, r in rows.items()}
        for k, rows in views.items()
    }


async def test_old_days_chart_the_same_after_the_strip(client: AsyncClient) -> None:
    w = await _seed()
    await _age_every_call()
    before = await _views(client, w)
    assert before[("teacher", False)]["Ms T"]["cost"] == pytest.approx(5.0)

    counts = await _retain()
    assert counts["rolled_up"] > 0 and counts["deidentified"] == 5
    async with get_session_factory()() as s:
        linked = (await s.execute(select(func.count()).where(LLMCall.submission_id.isnot(None)))).scalar()
    assert linked == 0  # the student work behind Ms T's number is unlinked...

    after = await _views(client, w)
    assert _numbers(after) == _numbers(before)  # ...and she still owns it
    body = await _get(client, w, **RANGE)
    assert body["total_cost"] == pytest.approx(7.0)  # preview and internal still out


async def test_students_drop_out_of_old_days(client: AsyncClient) -> None:
    w = await _seed()
    await _age_every_call()
    await _retain()
    rows = _rows(await _get(client, w, group_by="student", **RANGE))
    assert list(rows) == ["not tied to a student"]
    assert rows["not tied to a student"]["cost"] == pytest.approx(7.0)


async def test_rollup_has_no_student_column() -> None:
    columns = {c.key for c in inspect(LLMCostDaily).columns}
    assert not {"user_id", "student_id", "session_id", "submission_id"} & columns


async def test_each_day_is_rolled_up_once_and_recent_days_read_the_log(client: AsyncClient) -> None:
    w = await _seed()
    await _age_every_call()
    await _retain()
    async with get_session_factory()() as s:
        rolled = (await s.execute(select(func.sum(LLMCostDaily.cost_usd)))).scalar()
        s.add(_call(3.0, function="step_chat", school_id=w.radnor_id))  # today's
        await s.commit()
    assert (await _retain())["rolled_up"] == 0
    async with get_session_factory()() as s:
        assert (await s.execute(select(func.sum(LLMCostDaily.cost_usd)))).scalar() == rolled

    # Spanning both: the old day from the rollup, today from the log, neither twice.
    body = await _get(client, w, **{"from": RANGE["from"], "to": datetime.now(UTC).date().isoformat()})
    assert body["total_cost"] == pytest.approx(10.0)
    assert body["total_calls"] == 4


async def test_a_co_teachers_call_counts_for_both_teachers_after_the_strip(client: AsyncClient) -> None:
    w = await _seed()
    async with get_session_factory()() as s:
        co = _user("teacher", None, name="Mr C")
        s.add(co)
        await s.flush()
        sub = (await s.execute(
            select(Submission.id).where(Submission.student_id == uuid.UUID(w.student_id))
        )).scalar_one()
        # Mr C regrades Sam's homework, set by Ms T: it counts for both.
        s.add(_call(0.5, school_id=uuid.UUID(w.radnor_id), user_id=co.id, submission_id=sub))
        await s.commit()
    await _age_every_call()
    before = _rows(await _get(client, w, group_by="teacher", **RANGE))
    assert before["Mr C"]["cost"] == pytest.approx(0.5)
    assert before["Ms T"]["cost"] == pytest.approx(5.5)

    await _retain()
    after = _rows(await _get(client, w, group_by="teacher", **RANGE))
    assert {k: (r["calls"], pytest.approx(r["cost"])) for k, r in after.items()} == {
        k: (r["calls"], pytest.approx(r["cost"])) for k, r in before.items()
    }


async def test_a_rollup_committed_mid_request_is_not_counted_twice() -> None:
    await _seed()
    await _age_every_call()
    window = Window(OLD - timedelta(days=1), OLD + timedelta(days=1))
    async with get_session_factory()() as s:
        facts = await spend_facts(s, SpendScope())
        before = await _total(s, facts, window)
        await s.commit()  # end the read so the next statement sees new rows
        await _retain()  # the daily job rolls the day up meanwhile
        assert await _total(s, facts, window) == pytest.approx(before)
