"""The Learn tutor thinks before it answers, and a reply too long to fit
reads as a gentle redirect instead of an error.

Prod (2026-10-26): with no thinking, a reply that needed arithmetic was
worked out in the reply itself, so the student read the false starts
("...actually, let me give you a purely integer example"), and one reply
hit the old 512-token cap mid-sentence. These pin the settings, the
request that actually reaches the API, the truncation fallback on both
chat endpoints, and the web client's wait staying above the server's
worst case.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from api.core import tutor
from api.core.llm_client import OutputTruncatedError
from tests.conftest import auth_headers as _auth

_STEP = {"description": "Factor the quadratic."}


def _tool_reply(text: str, *, stop: str = "tool_use") -> SimpleNamespace:
    """An API response with a thinking block ahead of the tool call, the
    shape a thinking model returns."""
    return SimpleNamespace(
        stop_reason=stop,
        content=[
            SimpleNamespace(type="thinking", thinking="work it out first", signature="s"),
            SimpleNamespace(type="tool_use", name="return_feedback", input={"feedback": text}),
        ],
        usage=SimpleNamespace(
            input_tokens=1200, output_tokens=300,
            cache_read_input_tokens=0, cache_creation_input_tokens=0,
        ),
    )


def _truncated() -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason="max_tokens", content=[],
        usage=SimpleNamespace(
            input_tokens=1200, output_tokens=tutor.TUTOR_MAX_TOKENS,
            cache_read_input_tokens=0, cache_creation_input_tokens=0,
        ),
    )


_SDK_OPTIONS: list[dict[str, Any]] = []


def _client(create: AsyncMock) -> SimpleNamespace:
    client = SimpleNamespace(messages=SimpleNamespace(create=create))

    def with_options(**kw: Any) -> SimpleNamespace:
        _SDK_OPTIONS.append(kw)
        return client

    client.with_options = with_options
    return client


async def _run(create: AsyncMock, fn: Any) -> Any:
    _SDK_OPTIONS.clear()
    with (
        patch("api.core.llm_client.get_client", return_value=_client(create)),
        patch("api.core.llm_client._log_and_persist", new=AsyncMock()),
        patch("api.core.llm_client.asyncio.sleep", new=AsyncMock()),
    ):
        return await fn()


async def _step_chat() -> tutor.StepChatResult:
    return await tutor.step_chat("x^2-5x+6=0", _STEP, [], "why factor?")


async def _completed_chat() -> tutor.StepChatResult:
    return await tutor.completed_chat("x^2-5x+6=0", [_STEP], [], "why factor?")


def test_settings_leave_room_for_the_reply() -> None:
    assert tutor.TUTOR_THINKING_BUDGET >= 1024  # the API minimum
    # Thinking counts toward max_tokens: what's left must hold a long reply
    # (the longest replayed prod reply was ~470 tokens; the old cap was 512).
    assert tutor.TUTOR_MAX_TOKENS - tutor.TUTOR_THINKING_BUDGET >= 1500


@pytest.mark.asyncio
@pytest.mark.parametrize("fn", [_step_chat, _completed_chat])
async def test_the_request_asks_for_thinking_and_bounds_the_call(fn: Any) -> None:
    create = AsyncMock(return_value=_tool_reply("Because the roots are easy to read off."))
    result = await _run(create, fn)

    assert result.feedback == "Because the roots are easy to read off."
    kwargs = create.await_args.kwargs
    assert kwargs["thinking"] == {
        "type": "enabled", "budget_tokens": tutor.TUTOR_THINKING_BUDGET,
    }
    # A thinking request can't force the tool; forcing it is rejected.
    assert kwargs["tool_choice"]["type"] == "auto"
    assert kwargs["max_tokens"] == tutor.TUTOR_MAX_TOKENS
    assert kwargs["timeout"] == tutor.TUTOR_CALL_TIMEOUT_S
    # The SDK's own retries are off, or one logged attempt could quietly
    # last three timeouts and outrun the web client's wait.
    assert _SDK_OPTIONS == [{"max_retries": 0}]


@pytest.mark.asyncio
@pytest.mark.parametrize("fn", [_step_chat, _completed_chat])
async def test_a_reply_that_keeps_running_long_reads_as_a_redirect(fn: Any) -> None:
    create = AsyncMock(return_value=_truncated())
    result = await _run(create, fn)

    assert result.feedback == tutor.TRUNCATED_REPLY
    assert create.await_count == tutor.TUTOR_ATTEMPTS  # asked again once, then gave up


@pytest.mark.asyncio
async def test_a_truncated_first_try_uses_the_retry() -> None:
    create = AsyncMock(side_effect=[_truncated(), _tool_reply("Shorter answer.")])
    result = await _run(create, _step_chat)
    assert result.feedback == "Shorter answer."


@pytest.mark.asyncio
async def test_other_failures_still_raise() -> None:
    """Only truncation becomes the redirect: an outage must not be dressed
    up as 'ask a smaller question'."""
    with patch("api.core.tutor.call_claude_json", new=AsyncMock(
        side_effect=RuntimeError("Claude JSON call failed after 2 retries"),
    )):
        with pytest.raises(RuntimeError):
            await _step_chat()


def test_web_waits_longer_than_the_server_can_take() -> None:
    api_ts = (Path(__file__).resolve().parents[1] / "web/src/lib/api.ts").read_text()
    m = re.search(r"const TUTOR_TIMEOUT = ([\d_]+);", api_ts)
    assert m, "TUTOR_TIMEOUT missing from web/src/lib/api.ts"
    web_ms = int(m.group(1).replace("_", ""))
    # attempts x per-call timeout, plus the 1 s backoff between them
    server_worst_ms = (tutor.TUTOR_ATTEMPTS * tutor.TUTOR_CALL_TIMEOUT_S + 1) * 1000
    assert server_worst_ms < web_ms < 300_000  # and under Railway's request cut
    for route in ("step-chat", "problem-chat"):
        block = api_ts[api_ts.index(f"/bank-item/${{bankItemId}}/{route}"):][:200]
        assert "timeout: TUTOR_TIMEOUT" in block, f"{route} doesn't use TUTOR_TIMEOUT"


async def _serve(client: AsyncClient, world: dict[str, Any]) -> str:
    r = await client.post(
        f"/v1/school/student/homework/{world['assignment_id']}/problems/"
        f"{world['primary_id']}/next-variation",
        headers=_auth(world["student_token"]),
    )
    assert r.status_code == 200, r.text
    return str(r.json()["variation"]["bank_item_id"])


@pytest.mark.asyncio
@pytest.mark.parametrize("route,body", [
    ("step-chat", {"step_index": 0, "question": "give me a harder example", "prior_messages": []}),
    ("problem-chat", {"question": "give me a harder example", "prior_messages": []}),
])
async def test_endpoints_answer_200_when_the_reply_runs_long(
    client: AsyncClient, world: dict[str, Any], route: str, body: dict[str, Any],
) -> None:
    bank_item_id = await _serve(client, world)
    with patch("api.core.tutor.call_claude_json", new=AsyncMock(
        side_effect=OutputTruncatedError("Response truncated at max_tokens=3072"),
    )):
        r = await client.post(
            f"/v1/school/student/bank-item/{bank_item_id}/{route}",
            headers=_auth(world["student_token"]),
            json=body,
        )
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == tutor.TRUNCATED_REPLY
