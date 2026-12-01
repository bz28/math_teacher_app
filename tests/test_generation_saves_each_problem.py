"""A generation job saves each problem as soon as it's ready.

Prod, 2026-12-01: a 10-problem job ran its stages over the whole set
(write, draw every figure, replace, solve every problem, save all at the
end). One slow figure held it for 26 minutes with produced_count at 0, the
page called it stalled, and the teacher generated again and paid twice.
Now each problem goes figure → solve → checks → save on its own, and each
save bumps produced_count in its own commit.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

import api.core.question_bank_generation as qbg
import api.core.question_bank_jobs as qbj
from api.core.auth import hash_password
from api.database import get_session_factory
from api.models.assignment import Assignment
from api.models.course import Course
from api.models.question_bank import QuestionBankGenerationJob, QuestionBankItem
from api.models.unit import Unit
from api.models.user import User


def _q(text: str) -> dict[str, Any]:
    return {"title": text[:20], "text": text, "difficulty": "easy"}


async def _job(count: int) -> tuple[uuid.UUID, uuid.UUID]:
    """A queued generate job for `count` problems on a fresh homework."""
    tag = uuid.uuid4().hex[:6]
    async with get_session_factory()() as s:
        teacher = User(email=f"t_{tag}@t.com", password_hash=hash_password("x"),
                       grade_level=12, role="teacher", name="T")
        course = Course(name="Algebra 1", subject="math")
        s.add_all([teacher, course])
        await s.flush()
        unit = Unit(course_id=course.id, name="Unit 2", position=0)
        s.add(unit)
        await s.flush()
        hw = Assignment(course_id=course.id, unit_ids=[unit.id], teacher_id=teacher.id,
                        title="HW 2.1", type="homework", status="draft")
        s.add(hw)
        await s.flush()
        job = QuestionBankGenerationJob(course_id=course.id, unit_id=unit.id, originating_assignment_id=hw.id,
                                        created_by_id=teacher.id, status="queued", requested_count=count)
        s.add(job)
        await s.commit()
        return job.id, hw.id


async def _state(job_id: uuid.UUID, hw_id: uuid.UUID) -> tuple[QuestionBankGenerationJob, list[str]]:
    """What the page's poll would read right now, from its own session."""
    async with get_session_factory()() as s:
        job = (await s.execute(
            select(QuestionBankGenerationJob).where(QuestionBankGenerationJob.id == job_id)
        )).scalar_one()
        items = (await s.execute(
            select(QuestionBankItem.question)
            .where(QuestionBankItem.originating_assignment_id == hw_id, QuestionBankItem.status == "pending")
            .order_by(QuestionBankItem.created_at)
        )).scalars().all()
    return job, list(items)


async def _solve(qs: list[dict[str, Any]], **_kw: Any) -> list[dict[str, Any]]:
    return [{"question_text": q["text"], "steps": [], "final_answer": "2"} for q in qs]


async def _wait_for(check: Any, timeout: float = 5.0) -> None:
    async def until() -> None:
        while not await check():
            await asyncio.sleep(0.02)
    await asyncio.wait_for(until(), timeout)


async def _run_job_held(
    job_id: uuid.UUID, gen: AsyncMock, *, solve: Any = _solve, draw: Any = None,
) -> asyncio.Task[None]:
    """Start the job as the app does (its own session), with the model mocked."""
    patches = [
        patch.object(qbj, "generate_questions", gen),
        patch.object(qbj, "generate_solutions", solve),
        patch.object(qbj, "generate_distractors", AsyncMock(return_value=[])),
    ]
    if draw is not None:
        patches.append(patch.object(qbg, "_draw_figure", draw))

    async def run() -> None:
        for p in patches:
            p.start()
        try:
            await qbj._run_job(job_id)
        finally:
            for p in patches:
                p.stop()

    return asyncio.create_task(run())


@pytest.mark.asyncio
async def test_problems_land_one_by_one_while_the_job_runs() -> None:
    """produced_count climbs, and the problems are in Pending review, before
    the job ends: the page shows them and the teacher can review them."""
    job_id, hw_id = await _job(3)
    texts = ["Solve x + 1 = 2.", "Solve 2x = 4.", "Solve x - 3 = 1."]
    release = asyncio.Event()

    async def solve(qs: list[dict[str, Any]], **kw: Any) -> list[dict[str, Any]]:
        if qs[0]["text"] == texts[2]:
            await release.wait()  # the last problem's solve is slow
        return await _solve(qs, **kw)

    task = await _run_job_held(job_id, AsyncMock(return_value=[_q(t) for t in texts]), solve=solve)
    try:
        async def two_saved() -> bool:
            job, _ = await _state(job_id, hw_id)
            return job.produced_count == 2

        await _wait_for(two_saved)
        job, items = await _state(job_id, hw_id)
        assert job.status == "running"
        assert items == texts[:2]
    finally:
        release.set()
        await asyncio.wait_for(task, 5)
    job, items = await _state(job_id, hw_id)
    assert job.status == "done" and job.produced_count == 3 and job.error_message is None
    assert items == texts  # still in the order written, though the last finished last


@pytest.mark.asyncio
async def test_one_slow_figure_holds_back_only_its_own_problem() -> None:
    """The incident: one figure's redraw chain ran for minutes. The other
    problems are drawn, solved and saved meanwhile."""
    job_id, hw_id = await _job(3)
    texts = ["Solve x + 1 = 2.", "Find AB in the triangle.", "Solve 2x = 4."]
    release = asyncio.Event()
    real_draw = qbg._draw_figure

    async def draw(q: dict[str, Any], **kw: Any) -> None:
        if q["text"] == texts[1]:
            await release.wait()
        await real_draw(q, **kw)

    task = await _run_job_held(job_id, AsyncMock(return_value=[_q(t) for t in texts]), draw=draw)
    try:
        async def others_saved() -> bool:
            _, items = await _state(job_id, hw_id)
            return items == [texts[0], texts[2]]

        await _wait_for(others_saved)
        job, _ = await _state(job_id, hw_id)
        assert job.status == "running" and job.produced_count == 2
    finally:
        release.set()
        await asyncio.wait_for(task, 5)
    job, items = await _state(job_id, hw_id)
    assert job.status == "done" and items == texts


BROKEN = "In the figure below, AB = DE and BC = EF. Name the postulate."


@pytest.mark.asyncio
async def test_a_problem_that_lost_its_figure_is_replaced_and_repeats_are_dropped() -> None:
    """The replacement call is told the kept problems; a replacement that
    repeats one (spacing and case aside) is dropped before it's drawn, and
    the next one fills the slot; a repeat inside the written set is replaced
    too."""
    job_id, hw_id = await _job(4)
    kept = ["Solve x + 1 = 2.", "Solve 2x = 4."]
    first = [_q(kept[0]), _q(BROKEN), _q(kept[1]), _q("  solve X + 1 = 2. ")]
    replacements = [_q("SOLVE 2x = 4."), _q("Solve 3x = 9."), _q("Solve 5x = 10.")]
    gen = AsyncMock(side_effect=[first, replacements])
    task = await _run_job_held(job_id, gen)
    await asyncio.wait_for(task, 5)

    assert gen.await_count == 2 and gen.await_args_list[1].kwargs["count"] == 2
    told = gen.await_args_list[1].kwargs["extra_instructions"]
    assert "do not repeat any of them" in told and all(f"- {t}" in told for t in kept)
    job, items = await _state(job_id, hw_id)
    assert items == [*kept, "Solve 3x = 9.", "Solve 5x = 10."]
    assert job.status == "done" and job.produced_count == 4 and qbj.job_notice(job) is None


@pytest.mark.asyncio
async def test_a_slot_whose_replacement_also_fails_leaves_the_set_short_with_its_note() -> None:
    job_id, hw_id = await _job(2)
    gen = AsyncMock(side_effect=[[_q("Solve x + 1 = 2."), _q(BROKEN)], [_q(BROKEN + " ")]])
    await asyncio.wait_for(await _run_job_held(job_id, gen), 5)
    job, items = await _state(job_id, hw_id)
    assert items == ["Solve x + 1 = 2."]
    assert job.status == "done" and job.produced_count == 1
    assert qbj.job_notice(job) == qbj.shortfall_note(2, 1)


@pytest.mark.asyncio
async def test_a_problem_that_fails_on_its_own_is_left_out_and_the_rest_ship() -> None:
    job_id, hw_id = await _job(2)

    async def solve(qs: list[dict[str, Any]], **kw: Any) -> list[dict[str, Any]]:
        if qs[0]["text"] == "Solve 2x = 4.":
            raise RuntimeError("the solver fell over")
        return await _solve(qs, **kw)

    gen = AsyncMock(return_value=[_q("Solve x + 1 = 2."), _q("Solve 2x = 4.")])
    await asyncio.wait_for(await _run_job_held(job_id, gen, solve=solve), 5)
    job, items = await _state(job_id, hw_id)
    assert items == ["Solve x + 1 = 2."]
    assert job.status == "done" and qbj.job_notice(job) == qbj.shortfall_note(2, 1)


@pytest.mark.asyncio
async def test_a_set_with_nothing_kept_after_solving_says_why() -> None:
    """#1003 review round 1: the message said every figure gave away its
    answer when the problems couldn't be answered as written."""
    job_id, hw_id = await _job(1)
    naming = _q("Name one pair of alternate interior angles.")

    async def solve(qs: list[dict[str, Any]], **_kw: Any) -> list[dict[str, Any]]:
        return [{"question_text": qs[0]["text"], "steps": [], "final_answer": r"$\angle 4$ and $\angle 6$"}]

    await asyncio.wait_for(await _run_job_held(job_id, AsyncMock(return_value=[naming]), solve=solve), 5)
    job, items = await _state(job_id, hw_id)
    assert items == [] and job.status == "failed"
    assert "couldn't be answered as written" in (job.error_message or "")
    assert "each figure gave away" not in (job.error_message or "")


def test_a_job_that_fails_after_saving_some_says_they_are_waiting() -> None:
    assert qbj._failed_message(0).startswith("Generation failed before any questions came back.")
    assert qbj._failed_message(1) == (
        "Generation stopped partway: 1 problem is in Pending review. Try again for the rest."
    )
    assert "3 problems are in Pending review" in qbj._failed_message(3)


@pytest.mark.asyncio
async def test_problems_are_never_stamped_before_their_job() -> None:
    """Cold review: problems are stamped from the app's clock at the start of
    the job, and the admin view finds them from the job's created_at (the
    database's clock). An app clock behind the database's must not put them
    before their job."""
    job_id, hw_id = await _job(2)
    async with get_session_factory()() as s:
        job = (await s.execute(
            select(QuestionBankGenerationJob).where(QuestionBankGenerationJob.id == job_id)
        )).scalar_one()
        job.created_at = datetime.now(UTC) + timedelta(minutes=2)
        await s.commit()
        made = job.created_at
    gen = AsyncMock(return_value=[_q("Solve x + 1 = 2."), _q("Solve 2x = 4.")])
    await asyncio.wait_for(await _run_job_held(job_id, gen), 5)
    async with get_session_factory()() as s:
        stamps = (await s.execute(
            select(QuestionBankItem.created_at).where(QuestionBankItem.originating_assignment_id == hw_id)
        )).scalars().all()
    assert len(stamps) == 2 and all(t >= made for t in stamps)


@pytest.mark.asyncio
async def test_written_order_decides_what_the_replacement_call_is_told_and_which_replacement_is_kept() -> None:
    """#1109 cold review: `kept` filled in the order figures finished, so the
    replacement call's list (and its recorded answer) changed run to run, and
    a slot went to whichever replacement drew first. Both follow the written
    order again, as when the set was drawn whole."""
    job_id, hw_id = await _job(3)
    first = [_q("Solve x + 1 = 2."), _q(BROKEN), _q("Solve 2x = 4.")]
    replacements = [_q("Solve 3x = 9."), _q("Solve 5x = 10.")]
    real_draw = qbg._draw_figure

    async def draw(q: dict[str, Any], **kw: Any) -> None:
        # The first written problem and the first replacement draw last.
        if q["text"] in ("Solve x + 1 = 2.", "Solve 3x = 9."):
            await asyncio.sleep(0.2)
        await real_draw(q, **kw)

    gen = AsyncMock(side_effect=[first, replacements])
    await asyncio.wait_for(await _run_job_held(job_id, gen, draw=draw), 5)

    told = gen.await_args_list[1].kwargs["extra_instructions"]
    assert told.index("- Solve x + 1 = 2.") < told.index("- Solve 2x = 4.")
    job, items = await _state(job_id, hw_id)
    assert items == ["Solve x + 1 = 2.", "Solve 2x = 4.", "Solve 3x = 9."]
    assert job.status == "done" and job.produced_count == 3


@pytest.mark.asyncio
async def test_an_upload_that_comes_back_short_says_so() -> None:
    """#1109 cold review: a problem whose solve fails is now left out rather
    than failing the job, and an upload had no note, so the teacher got
    "done" with fewer problems than her pages hold."""
    from types import SimpleNamespace

    job = SimpleNamespace(status="done", mode="upload", requested_count=8, produced_count=7)
    assert qbj.job_notice(job) == qbj.upload_shortfall_note(8, 7)
    assert "1 couldn't be processed" in qbj.upload_shortfall_note(8, 7)
    assert qbj.job_notice(SimpleNamespace(status="done", mode="upload", requested_count=8, produced_count=8)) is None
