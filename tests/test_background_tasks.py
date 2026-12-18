"""wait_for_running: the drain every fire-and-forget task set shares.

The bug it exists for never yields to the event loop, so a regression
would hang the test rather than fail it. Each case therefore runs on a
loop of its own in a thread and fails if that thread is still busy
after a few seconds.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from typing import Any

from api.core.background_tasks import wait_for_running


def _finishes(case: Callable[[], Awaitable[Any]], within: float = 5.0) -> Any:
    out: dict[str, Any] = {}

    def run() -> None:
        try:
            out["value"] = asyncio.run(case())
        except BaseException as e:  # noqa: BLE001 — re-raised below
            out["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(within)
    assert not t.is_alive(), f"still waiting after {within}s"
    if "error" in out:
        raise out["error"]
    return out.get("value")


def _tracked(tasks: set[asyncio.Task[None]], coro: Any) -> asyncio.Task[None]:
    task = asyncio.get_running_loop().create_task(coro)
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return task


def test_a_finished_task_still_in_its_set_is_not_waited_on() -> None:
    """The window that froze CI: a task has finished, but the done-callback
    that removes it from its set hasn't run yet."""
    async def case() -> None:
        tasks: set[asyncio.Task[None]] = set()
        task = asyncio.get_running_loop().create_task(asyncio.sleep(0))
        await task
        tasks.add(task)  # finished, and nothing has removed it yet
        await wait_for_running(tasks)

    _finishes(case)


def test_waits_for_running_tasks_and_the_ones_they_start() -> None:
    async def case() -> list[str]:
        tasks: set[asyncio.Task[None]] = set()
        done: list[str] = []

        async def child() -> None:
            await asyncio.sleep(0.05)
            done.append("child")

        async def parent() -> None:
            await asyncio.sleep(0.05)
            _tracked(tasks, child())
            done.append("parent")

        _tracked(tasks, parent())
        await wait_for_running(tasks)
        return done

    assert _finishes(case) == ["parent", "child"]


def test_covers_every_set_it_is_given_and_a_failure_does_not_stop_it() -> None:
    async def case() -> list[str]:
        a: set[asyncio.Task[None]] = set()
        b: set[asyncio.Task[None]] = set()
        done: list[str] = []

        async def fails() -> None:
            raise RuntimeError("boom")

        async def slow() -> None:
            await asyncio.sleep(0.05)
            done.append("slow")

        _tracked(a, fails())
        _tracked(b, slow())
        await wait_for_running(a, b)
        return done

    assert _finishes(case) == ["slow"]
