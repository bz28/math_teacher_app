"""Waiting out fire-and-forget task sets.

Several modules keep their fire-and-forget tasks in a module-level set,
each task removing itself with a done-callback (the documented asyncio
pattern: the set's strong reference keeps the task from being garbage
collected mid-run). Tests wait for those sets to empty through a named
drain helper in each module; this is the one wait they all share.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from typing import Any


async def wait_for_running(*task_sets: Iterable[asyncio.Task[Any]]) -> None:
    """Return once no task in `task_sets` on this event loop is still
    running, including tasks the running ones add while we wait.

    Waits only on tasks that are not done. A task that has just finished
    stays in its set until its done-callback runs on a later turn of the
    loop, and gathering only finished tasks completes without ever
    yielding to the loop, so that callback never runs. The obvious
    `while tasks: await asyncio.gather(*tasks)` therefore spins forever
    whenever it starts in that window: it froze CI's backend job for
    hours at a time.

    A task on another event loop (one a test ran under anyio, say) can
    only finish there; awaiting it here would raise, so it is left be.
    """
    loop = asyncio.get_running_loop()
    while running := [
        t for tasks in task_sets for t in list(tasks) if not t.done() and t.get_loop() is loop
    ]:
        await asyncio.gather(*running, return_exceptions=True)
