"""The Learn tutor thinks before it answers; a reply too long to fit, or
too long to finish in time, reads as a gentle redirect instead of an
error, while an outage still fails honestly.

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

import anthropic
import httpx
import pytest
from httpx import AsyncClient

from api.core import tutor
from api.core.llm_client import OutputTruncatedError, _extract_tool_result
from tests.conftest import auth_headers as _auth
from tests.harness.cassette import build_identity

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


def _text_only(text: str) -> SimpleNamespace:
    """A thinking model that answered in plain text instead of calling
    the tool (tool_choice can't be forced with thinking on)."""
    return SimpleNamespace(
        stop_reason="end_turn",
        content=[
            SimpleNamespace(type="thinking", thinking="SCRATCHPAD", signature="s"),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(
            input_tokens=1200, output_tokens=80,
            cache_read_input_tokens=0, cache_creation_input_tokens=0,
        ),
    )


_REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def _timeout() -> anthropic.APITimeoutError:
    return anthropic.APITimeoutError(request=_REQ)


def _overloaded() -> anthropic.APIStatusError:
    return anthropic.APIStatusError(
        "overloaded", response=httpx.Response(529, request=_REQ),
        body={"type": "error", "error": {"type": "overloaded_error"}},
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


# Replays generated at ~64 tokens/s (1256 tokens in 19.6 s).
_MEASURED_TOKENS_PER_S = 64


def test_settings_leave_room_for_the_reply() -> None:
    assert tutor.TUTOR_THINKING_BUDGET >= 1024  # the API minimum
    # Thinking counts toward max_tokens: what's left must hold a long reply
    # (the longest real reply was ~470 tokens; the old cap was 512).
    assert tutor.TUTOR_MAX_TOKENS - tutor.TUTOR_THINKING_BUDGET >= 900


def test_a_reply_can_reach_the_cap_before_the_timeout() -> None:
    """The call isn't streamed, so the timeout bounds the whole generation.
    If the cap can't be reached inside it, an overlong reply times out
    instead of truncating, on every attempt."""
    to_cap_s = tutor.TUTOR_MAX_TOKENS / _MEASURED_TOKENS_PER_S
    assert to_cap_s + 5 <= tutor.TUTOR_CALL_TIMEOUT_S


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

    assert result.feedback == tutor.TOO_LONG_REPLY
    assert create.await_count == tutor.TUTOR_ATTEMPTS  # asked again once, then gave up


@pytest.mark.asyncio
@pytest.mark.parametrize("fn", [_step_chat, _completed_chat])
async def test_a_reply_that_times_out_reads_as_a_redirect(fn: Any) -> None:
    create = AsyncMock(side_effect=[_timeout(), _timeout()])
    result = await _run(create, fn)

    assert result.feedback == tutor.TOO_LONG_REPLY
    assert create.await_count == tutor.TUTOR_ATTEMPTS


@pytest.mark.asyncio
@pytest.mark.parametrize("errors", [
    [_overloaded(), _overloaded()],
    [_timeout(), _overloaded()],  # the LAST attempt decides
])
async def test_an_outage_still_raises(errors: list[Exception]) -> None:
    """An overloaded or failing API isn't the student's question: it must
    not read as 'that's a big question'."""
    create = AsyncMock(side_effect=errors)
    with pytest.raises(RuntimeError) as info:
        await _run(create, _step_chat)
    assert not isinstance(info.value, OutputTruncatedError)


@pytest.mark.asyncio
async def test_a_plain_text_answer_is_the_reply_and_thinking_stays_hidden() -> None:
    create = AsyncMock(return_value=_text_only("I can only help with this step."))
    result = await _run(create, _step_chat)

    assert result.feedback == "I can only help with this step."
    assert "SCRATCHPAD" not in result.feedback
    assert create.await_count == 1  # taken as is, not retried


@pytest.mark.asyncio
async def test_an_empty_answer_reads_as_ask_another_way() -> None:
    create = AsyncMock(return_value=_text_only("   "))
    result = await _run(create, _step_chat)

    assert result.feedback == tutor.NO_ANSWER_REPLY
    assert create.await_count == tutor.TUTOR_ATTEMPTS


def test_other_callers_still_reject_a_text_only_answer() -> None:
    """text_reply_key is opt-in: a caller that didn't ask for it still
    gets 'no tool_use block' (and its retry)."""
    with pytest.raises(ValueError, match="No tool_use block"):
        _extract_tool_result(_text_only("hello"))  # type: ignore[arg-type]


def test_text_reply_key_doesnt_change_recording_keys() -> None:
    base = {"system_prompt": "s", "user_message": "u", "mode": "m", "model": "x"}
    assert build_identity({**base, "text_reply_key": "feedback"}, "x") == build_identity(
        {**base, "text_reply_key": None}, "x",
    )


@pytest.mark.asyncio
async def test_a_truncated_first_try_uses_the_retry() -> None:
    create = AsyncMock(side_effect=[_truncated(), _tool_reply("Shorter answer.")])
    result = await _run(create, _step_chat)
    assert result.feedback == "Shorter answer."


def test_web_waits_longer_than_the_server_can_take() -> None:
    api_ts = (Path(__file__).resolve().parents[1] / "web/src/lib/api.ts").read_text()
    m = re.search(r"const TUTOR_TIMEOUT = ([\d_]+);", api_ts)
    assert m, "TUTOR_TIMEOUT missing from web/src/lib/api.ts"
    web_ms = int(m.group(1).replace("_", ""))
    assert tutor.TUTOR_WORST_CASE_S == (
        tutor.TUTOR_ATTEMPTS * tutor.TUTOR_CALL_TIMEOUT_S + tutor.TUTOR_ATTEMPTS - 1
    )
    # Real margin above the server's worst case for request overhead, and
    # under Railway's ~300 s request cut.
    assert tutor.TUTOR_WORST_CASE_S * 1000 + 15_000 <= web_ms < 300_000
    for route in ("step-chat", "problem-chat"):
        block = api_ts[api_ts.index(f"/bank-item/${{bankItemId}}/{route}"):][:200]
        assert "timeout: TUTOR_TIMEOUT" in block, f"{route} doesn't use TUTOR_TIMEOUT"
    # The Learn session's chat (/session/{id}/respond) runs the same
    # step_chat / completed_chat (api/core/session.py), so it waits as long.
    block = api_ts[api_ts.index("`/session/${sessionId}/respond`"):][:200]
    assert "timeout: TUTOR_TIMEOUT" in block, "session respond doesn't use TUTOR_TIMEOUT"


def test_mobile_waits_longer_than_the_server_can_take() -> None:
    """Mobile Learn chats through /session/{id}/respond, which runs the
    same tutor call: its client wait must outlast the server's worst
    case too, or a long reply ends in a client timeout while the server
    still saves the reply the student never saw."""
    api_ts = (Path(__file__).resolve().parents[1] / "mobile/src/services/api.ts").read_text()
    m = re.search(r"const TUTOR_TIMEOUT_MS = ([\d_]+);", api_ts)
    assert m, "TUTOR_TIMEOUT_MS missing from mobile/src/services/api.ts"
    mobile_ms = int(m.group(1).replace("_", ""))
    assert tutor.TUTOR_WORST_CASE_S * 1000 + 15_000 <= mobile_ms < 300_000
    block = api_ts[api_ts.index("`/session/${id}/respond`"):][:200]
    assert "TUTOR_TIMEOUT_MS" in block, "respondToStep doesn't use TUTOR_TIMEOUT_MS"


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
@pytest.mark.parametrize("failure", ["truncated", "timed_out"])
async def test_endpoints_answer_200_when_the_reply_runs_long(
    client: AsyncClient, world: dict[str, Any], route: str, body: dict[str, Any],
    failure: str,
) -> None:
    bank_item_id = await _serve(client, world)
    if failure == "truncated":
        err: Exception = OutputTruncatedError("Response truncated at max_tokens=2048")
    else:
        err = RuntimeError("Claude JSON call failed after 2 retries: Request timed out.")
        err.__cause__ = _timeout()
    with patch("api.core.tutor.call_claude_json", new=AsyncMock(side_effect=err)):
        r = await client.post(
            f"/v1/school/student/bank-item/{bank_item_id}/{route}",
            headers=_auth(world["student_token"]),
            json=body,
        )
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == tutor.TOO_LONG_REPLY
