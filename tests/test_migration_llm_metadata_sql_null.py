"""dn1000110: AI call metadata that is the jsonb literal null becomes SQL
NULL; every other value is left exactly as it was."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from api.database import get_engine, get_session_factory
from api.models.llm_call import LLMCall

_PATH = Path(__file__).resolve().parent.parent / "api/alembic/versions/dn1000110_llm_metadata_sql_null.py"
_spec = importlib.util.spec_from_file_location("dn1000110", _PATH)
assert _spec and _spec.loader
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


async def _run(step: str) -> None:
    def go(sync_conn: Any) -> None:
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(mig, step)()

    async with get_engine().begin() as conn:
        await conn.run_sync(go)


async def test_jsonb_null_metadata_becomes_sql_null() -> None:
    async with get_session_factory()() as s:
        calls = [LLMCall(function="f", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0, cost_usd=0.0)
                 for _ in range(3)]
        s.add_all(calls)
        await s.flush()
        ids = [c.id for c in calls]
        for call_id, value in zip(ids, ["'null'::jsonb", "NULL", """'{"phase": "p"}'::jsonb"""], strict=True):
            await s.execute(text(f"UPDATE llm_calls SET call_metadata = {value} WHERE id = :i"), {"i": call_id})
        await s.commit()

    await _run("upgrade")

    async with get_session_factory()() as s:
        rows = dict((await s.execute(text(
            "SELECT id, jsonb_typeof(call_metadata) FROM llm_calls WHERE id = ANY(:ids)"), {"ids": ids})).all())
    assert [rows[i] for i in ids] == [None, None, "object"]


async def test_new_calls_without_metadata_store_sql_null() -> None:
    async with get_session_factory()() as s:
        call = LLMCall(function="f", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0, cost_usd=0.0,
                       call_metadata=None)
        s.add(call)
        await s.commit()
        kind = (await s.execute(text("SELECT call_metadata IS NULL FROM llm_calls WHERE id = :i"),
                                {"i": call.id})).scalar()
    assert kind is True
