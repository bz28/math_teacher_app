"""A generation job's stages run over a whole set, for tests and the
harness: the job itself hands each problem on as soon as it's ready
(question_bank_jobs), which a test checking one stage doesn't need."""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any
from unittest.mock import patch

import api.core.question_bank_jobs as qbj


async def written_set(request: qbj.ProblemRequest, *, count: int) -> list[dict[str, Any]]:
    """The problems `generate_checked_problems` hands on, in set order."""
    got: list[tuple[int, dict[str, Any]]] = []

    async def keep(q: dict[str, Any], place: int) -> None:
        got.append((place, q))

    await qbj.generate_checked_problems(request, count=count, finish=keep)
    return [q for _, q in sorted(got, key=lambda pair: pair[0])]


async def solve_set(
    qs: list[dict[str, Any]],
    solved: list[dict[str, Any]] | None = None,
    *,
    job_id: str | None = "j",
    user_id: str = "u",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str | None]]:
    """Each problem through `solve_checked_problem` at once, sharing one
    job's limits. `solved` stands in for the solver: one solution per
    problem, in the same order. Returns the kept problems, their solutions,
    and each problem's reason for being left out (None when kept)."""
    limits = qbj.JobLimits()

    async def run() -> list[tuple[dict[str, Any], str | None]]:
        return await asyncio.gather(*(
            qbj.solve_checked_problem(q, subject="math", user_id=user_id, job_id=job_id, limits=limits) for q in qs
        ))

    if solved is None:
        results = await run()
    else:
        by_problem = {id(q): s for q, s in zip(qs, solved, strict=True)}

        async def solve(batch: list[dict[str, Any]], **_kw: Any) -> list[dict[str, Any]]:
            return [by_problem[id(q)] for q in batch]

        with patch.object(qbj, "generate_solutions", solve):
            results = await run()
    kept = [(q, s) for q, (s, lost) in zip(qs, results) if not lost]
    return [q for q, _ in kept], [s for _, s in kept], [lost for _, lost in results]


def solver_for(
    qs: list[dict[str, Any]], solutions: list[dict[str, Any]],
) -> Callable[..., Coroutine[Any, Any, list[dict[str, Any]]]]:
    """A `generate_solutions` stand-in for a job, which solves each problem
    on its own: a problem gets the solution in its place in `solutions`,
    matched by its text in `qs`."""
    by_text = {q["text"]: s for q, s in zip(qs, solutions, strict=True)}

    async def solve(batch: list[dict[str, Any]], **_kw: Any) -> list[dict[str, Any]]:
        return [dict(by_text[q["text"]]) for q in batch]

    return solve
