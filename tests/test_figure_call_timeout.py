"""A figure redraw gets the time its token budget needs, one request per attempt.

Prod (Dec 1 2026): figure redraws (6000 thinking + 4096 answer tokens) ran with
call_claude_json's default 90 s timeout. Each one that needed longer timed out;
the SDK's own two retries made each logged failure 3 x 90 s, and our three
attempts made a figure ~13.5 minutes of identical timeouts. A 10-problem job
took 26 minutes and the homework page, giving up at 5, told the teacher
"Generation stalled — nothing came through" while it was still writing.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import anthropic
import httpx
import pytest

from api.core import construction_figures
from api.core.construction_figures import draw_figure, redraw_figure
from api.core.geometry.facts import FigureFacts
from api.core.llm_client import LLMMode, call_claude_json
from api.core.llm_schemas import FIGURE_REDRAW_SCHEMA

# Output streams at roughly 60-70 tokens/s; a full budget must fit.
_SLOWEST_TOKENS_PER_S = 60


def _assert_bounded(kwargs: dict[str, Any]) -> None:
    assert kwargs["timeout"] >= kwargs["max_tokens"] / _SLOWEST_TOKENS_PER_S
    # Every request the call can make, ours and the SDK's: a figure call can't
    # hold a job past 8 minutes (it was 9 x 90 s).
    requests = kwargs["max_retries"] * (1 + kwargs["transport_retries"])
    assert requests * kwargs["timeout"] <= 8 * 60


@pytest.mark.asyncio
async def test_redraw_and_fresh_draw_get_a_budget_sized_bounded_timeout() -> None:
    call = AsyncMock(return_value={"figure_spec": {"type": "geometry"}})
    with patch.object(construction_figures, "call_claude_json", call):
        await redraw_figure("p", {"type": "geometry"}, ["off"], mode="generate", user_id=None)
        await draw_figure("p", FigureFacts(points=["A"]), mode="generate", user_id=None)
    assert call.await_count == 2
    for awaited in call.await_args_list:
        _assert_bounded(awaited.kwargs)


def _timeout_error() -> anthropic.APITimeoutError:
    return anthropic.APITimeoutError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))


@pytest.mark.asyncio
async def test_transport_retries_turn_off_the_sdk_retries_for_that_call() -> None:
    create = AsyncMock(side_effect=_timeout_error())
    scoped = SimpleNamespace(messages=SimpleNamespace(create=create))
    with_options = MagicMock(return_value=scoped)
    client = SimpleNamespace(with_options=with_options)

    with (
        patch("api.core.llm_client.get_client", return_value=client),
        patch("api.core.llm_client._log_and_persist", new=AsyncMock()),
        patch("api.core.llm_client.asyncio.sleep", new=AsyncMock()),
        patch("api.core.llm_client._circuit.record_failure"),
        pytest.raises(RuntimeError, match="after 2 retries"),
    ):
        await call_claude_json(
            "system", "user", LLMMode.GENERATE_QUESTIONS, tool_schema=FIGURE_REDRAW_SCHEMA,
            max_retries=2, timeout=240.0, transport_retries=0,
        )
    with_options.assert_called_once_with(max_retries=0)
    assert create.await_count == 2
    assert all(c.kwargs["timeout"] == 240.0 for c in create.await_args_list)


@pytest.mark.asyncio
async def test_without_transport_retries_the_shared_client_is_used_as_is() -> None:
    create = AsyncMock(side_effect=_timeout_error())
    client = SimpleNamespace(messages=SimpleNamespace(create=create))  # no with_options
    with (
        patch("api.core.llm_client.get_client", return_value=client),
        patch("api.core.llm_client._log_and_persist", new=AsyncMock()),
        patch("api.core.llm_client.asyncio.sleep", new=AsyncMock()),
        patch("api.core.llm_client._circuit.record_failure"),
        pytest.raises(RuntimeError),
    ):
        await call_claude_json(
            "system", "user", LLMMode.GENERATE_QUESTIONS, tool_schema=FIGURE_REDRAW_SCHEMA, max_retries=1,
        )
    assert create.await_count == 1
