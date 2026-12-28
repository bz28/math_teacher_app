"""pr1000110: practice_activity rows get a run, history gets its funnel.

Runs the migration's own backfill SQL against rows shaped the way the
old runners wrote them (prod, Dec 2026: practice rows one batch per
finished run, all sharing a created_at; learn rows one per problem):

- a practice batch shares one run_id; a later batch is a second run;
- every learn row is its own run;
- each practice run gets one practice.start and one practice.finish,
  timed to the batch and marked backfilled; learn runs get none.

All inside one transaction that is rolled back, the schema loosened to
the pre-migration shape first (run_id nullable, no unique key), so the
shared test schema is untouched. The full upgrade/downgrade was also run
on seeded throwaway databases (PR body).
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text

from api.database import get_engine
from tests.test_practice_activity import _seed_practice

_PATH = (
    Path(__file__).resolve().parent.parent
    / "api/alembic/versions/pr1000110_practice_activity_run_id.py"
)
_spec = importlib.util.spec_from_file_location("pr1000110", _PATH)
assert _spec and _spec.loader
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


async def test_backfill_groups_batches_into_runs_and_logs_their_funnel(world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    student, item0, item1 = world["student_id"], p["item_ids"][0], p["item_ids"][1]
    t1 = datetime(2026, 11, 1, 10, tzinfo=UTC)
    t2 = t1 + timedelta(days=1)
    legacy = [
        # Run 1: two problems in one batch. Run 2: one problem, next day.
        (item0, "practice", "first_try", t1), (item1, "practice", "retry", t1),
        (item0, "practice", "first_try", t2),
        # Two learn walkthroughs, each posted alone.
        (item0, "learn", "completed", t1 + timedelta(minutes=5)),
        (item1, "learn", "completed", t1 + timedelta(minutes=9)),
    ]

    async with get_engine().connect() as conn:
        tx = await conn.begin()
        try:
            await conn.execute(text(
                "ALTER TABLE practice_activity DROP CONSTRAINT uq_practice_activity_run_problem"
            ))
            await conn.execute(text("ALTER TABLE practice_activity ALTER COLUMN run_id DROP NOT NULL"))
            for item, mode, outcome, at in legacy:
                await conn.execute(text(
                    "INSERT INTO practice_activity (id, student_id, section_id, practice_assignment_id,"
                    " bank_item_id, run_id, mode, outcome, tutor_message_count, created_at)"
                    " VALUES (:id, :s, :sec, :a, :i, NULL, :m, :o, 0, :at)"
                ), {"id": uuid.uuid4(), "s": student, "sec": p["section_id"], "a": p["practice_id"],
                    "i": item, "m": mode, "o": outcome, "at": at})

            await conn.execute(text(mig.BACKFILL_RUN_IDS))
            await conn.execute(text(mig.BACKFILL_RUN_EVENTS))

            rows = (await conn.execute(text(
                "SELECT mode, created_at, run_id FROM practice_activity WHERE student_id = :s"
            ), {"s": student})).all()
            assert all(r.run_id is not None for r in rows)
            by_batch: dict[tuple[str, datetime], set[uuid.UUID]] = {}
            for r in rows:
                by_batch.setdefault((r.mode, r.created_at), set()).add(r.run_id)
            # One id per batch, and no two batches share one.
            assert all(len(ids) == 1 for ids in by_batch.values())
            assert len({next(iter(ids)) for ids in by_batch.values()}) == len(by_batch) == 4
            run1 = next(iter(by_batch[("practice", t1)]))
            run2 = next(iter(by_batch[("practice", t2)]))

            events = (await conn.execute(text(
                "SELECT action, performed_at, action_metadata AS m FROM activity_log"
                " WHERE actor_user_id = :s ORDER BY performed_at, action"
            ), {"s": student})).all()
            assert [(e.action, e.performed_at, e.m["run_id"], e.m["problem_count"]) for e in events] == [
                ("practice.finish", t1, str(run1), 2), ("practice.start", t1, str(run1), 2),
                ("practice.finish", t2, str(run2), 1), ("practice.start", t2, str(run2), 1),
            ]
            assert all(e.m["backfilled"] is True and e.m["mode"] == "practice" for e in events)
            assert all(e.m["section_id"] == str(p["section_id"]) for e in events)
        finally:
            await tx.rollback()
