"""A workshop chat turn fits inside the time the browser waits for it, and a
resend never saves the same turn twice.

The browser gave up at 120 s while a turn kept running (prod turns ran ~81 s
at the median before the chat thought first): the server then saved a turn
nobody saw, and the teacher's resend ran, and billed, it again. Now the
turn's AI work stops at CHAT_TURN_DEADLINE_S, optional work only starts with
time for it, the chat calls hide no retries, the browser waits longer than
the server works, and a resend under the same id gets the saved turn back.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

import api.core.assignment_generation as assignment_generation
import api.core.question_bank_chat as qbc
from api.core.question_bank_chat import (
    CHAT_ATTEMPTS,
    CHAT_OPTIONAL_NEEDS_S,
    CHAT_TIMEOUT_S,
    CHAT_TURN_DEADLINE_S,
    chat_with_bank_item,
)
from tests.test_bank_chat_thinking_and_figure_order import (
    PROBLEM,
    SOLVED,
    _course,
    _item,
    _rewrite,
    _unusable,
    reading,  # noqa: F401 — fixture
    redraw,  # noqa: F401 — fixture
)

_WEB_API = Path(__file__).resolve().parents[1] / "web/src/lib/api.ts"
MISSED = {"reply": "x = 15 now.", "proposal": {
    "question": "$(8x - 5)$ and $(4x + 7)$ form a linear pair. Find $x$.", "final_answer": "$x = 15$",
}}
SOLVES_TO_A_FRACTION = AsyncMock(
    return_value=[{"question_text": "", "steps": [], "final_answer": r"$x = \frac{89}{6}$"}],
)


async def _chat(
    monkeypatch: pytest.MonkeyPatch, chat: AsyncMock, *, solver: AsyncMock | None = None,
    item: MagicMock | None = None, db: MagicMock | None = None, client_message_id: str | None = None,
    images: list[Any] | None = None,
) -> dict[str, Any]:
    monkeypatch.setattr(qbc, "fetch_source_documents", AsyncMock(return_value=images or []))
    monkeypatch.setattr(qbc, "call_claude_json", chat)
    monkeypatch.setattr(assignment_generation, "generate_solutions", solver or AsyncMock(return_value=[]))
    return await chat_with_bank_item(
        db or _db(), item or _item(), _course(), teacher_message="make x an integer", user_id=uuid.uuid4(),
        client_message_id=client_message_id,
    )


def _db() -> MagicMock:
    db = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()  # nothing else saved meanwhile
    return db


def _slow(seconds: float, value: Any) -> Any:
    async def call(*_a: Any, **_k: Any) -> Any:
        await asyncio.sleep(seconds)
        return value
    return call


# ── The budget ─────────────────────────────────────────────────────────


def test_the_browser_waits_longer_than_the_server_works() -> None:
    # The browser must hear how a turn ended (saved, or failed with nothing
    # saved) rather than give up on one the server goes on to save; and
    # both must end before Railway cuts the request at ~300 s.
    block = _WEB_API.read_text().split("sendBankChat(", 1)[1].split("},", 1)[0]
    web_s = int(re.search(r"timeout:\s*([\d_]+)", block)[1].replace("_", "")) / 1000  # type: ignore[index]
    assert CHAT_TURN_DEADLINE_S + 20 <= web_s < 300
    # One chat call can't outlast the turn on its own.
    assert CHAT_TIMEOUT_S <= CHAT_TURN_DEADLINE_S
    # Optional work only starts with room for a chat call and a solve.
    assert 0 < CHAT_OPTIONAL_NEEDS_S < CHAT_TURN_DEADLINE_S


async def test_the_chat_calls_hide_no_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    # The SDK retries each attempt twice on its own by default, unlogged:
    # three logged attempts could hide nine calls' time.
    chat = AsyncMock(return_value={"reply": "Sure.", "proposal": None})
    await _chat(monkeypatch, chat)
    assert chat.await_args.kwargs["transport_retries"] == 0
    assert chat.await_args.kwargs["max_retries"] == CHAT_ATTEMPTS

    vision = AsyncMock(return_value={"reply": "Sure.", "proposal": None})
    monkeypatch.setattr(qbc, "call_claude_vision", vision)
    monkeypatch.setattr(qbc, "build_vision_content", lambda images, text: [{"type": "text", "text": text}])
    await _chat(monkeypatch, AsyncMock(), images=[object()])
    assert vision.await_args.kwargs["transport_retries"] == 0


# ── Past the deadline ──────────────────────────────────────────────────


async def test_a_turn_past_its_deadline_saves_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qbc, "CHAT_TURN_DEADLINE_S", 0.05)
    db, item = _db(), _item()
    with pytest.raises(RuntimeError, match="took too long"):
        await _chat(monkeypatch, AsyncMock(side_effect=_slow(5, {"reply": "late"})), db=db, item=item)
    db.commit.assert_not_awaited()
    assert item.chat_messages == []


async def test_no_second_ask_without_time_for_it(monkeypatch: pytest.MonkeyPatch) -> None:
    # The rewrite missed its answer, but the turn has no time for another
    # ask: the reply carries the honest note instead.
    monkeypatch.setattr(qbc, "CHAT_OPTIONAL_NEEDS_S", CHAT_TURN_DEADLINE_S + 1)
    chat = AsyncMock(return_value=MISSED)

    msg = await _chat(monkeypatch, chat, solver=SOLVES_TO_A_FRACTION)

    assert chat.await_count == 1
    assert "Heads up" in msg["text"] and "89/6" in msg["text"]


async def test_a_second_ask_that_runs_out_of_time_keeps_the_first_with_its_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qbc, "CHAT_TURN_DEADLINE_S", 0.3)
    monkeypatch.setattr(qbc, "CHAT_OPTIONAL_NEEDS_S", 0.0)
    calls = iter([MISSED])

    async def chat(*_a: Any, **_k: Any) -> Any:
        first = next(calls, None)
        if first is not None:
            return first
        await asyncio.sleep(5)  # the second ask never comes back in time
        return {"reply": "late", "proposal": None}

    db = _db()
    msg = await _chat(monkeypatch, AsyncMock(side_effect=chat), solver=SOLVES_TO_A_FRACTION, db=db)

    assert msg["proposal"]["question"] == MISSED["proposal"]["question"]
    assert "Heads up" in msg["text"]
    db.commit.assert_awaited()  # the first answer is still saved


async def test_documents_are_not_asked_again_without_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qbc, "CHAT_OPTIONAL_NEEDS_S", CHAT_TURN_DEADLINE_S + 1)
    vision = AsyncMock(side_effect=[_unusable(), {"reply": "Sure.", "proposal": None}])
    monkeypatch.setattr(qbc, "call_claude_vision", vision)
    monkeypatch.setattr(qbc, "build_vision_content", lambda images, text: [{"type": "text", "text": text}])

    with pytest.raises(RuntimeError, match="AI chat failed"):
        await _chat(monkeypatch, AsyncMock(), images=[object()])
    assert vision.await_count == 1


async def test_no_redraw_after_the_solve_without_time(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock, redraw: AsyncMock,  # noqa: F811
) -> None:
    # The figure contradicts the solver's answer (x = 15 makes ∠AEB 102°,
    # it has 108°). With no time for a redraw it is only checked, and goes.
    monkeypatch.setattr(qbc, "CHAT_OPTIONAL_NEEDS_S", CHAT_TURN_DEADLINE_S + 1)
    solver = AsyncMock(return_value=[{"question_text": PROBLEM, "steps": [], "final_answer": "$x = 15$"}])

    msg = await _chat(monkeypatch, AsyncMock(return_value=_rewrite("$x = 15$")), solver=solver)

    redraw.assert_not_awaited()
    assert msg["proposal"]["figure_svg"] is None
    assert msg["proposal"]["final_answer"] == "$x = 15$" != SOLVED


# ── A resend ───────────────────────────────────────────────────────────


def _saved(cid: str) -> list[dict[str, Any]]:
    return [
        {"role": "teacher", "text": "make x an integer", "ts": "t0", "client_message_id": cid},
        {"role": "ai", "text": "Done: x = 16.", "ts": "t1"},
    ]


async def test_the_message_id_is_kept_with_the_teacher_message(monkeypatch: pytest.MonkeyPatch) -> None:
    item = _item()
    await _chat(monkeypatch, AsyncMock(return_value={"reply": "Sure.", "proposal": None}),
                item=item, client_message_id="m-1")
    assert item.chat_messages[0]["client_message_id"] == "m-1"
    assert item.chat_messages[1]["role"] == "ai"


async def test_a_resend_of_a_saved_turn_gets_it_back_without_running_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item, db, chat = _item(), _db(), AsyncMock()
    item.chat_messages = _saved("m-1")

    msg = await _chat(monkeypatch, chat, item=item, db=db, client_message_id="m-1")

    assert msg["text"] == "Done: x = 16."
    chat.assert_not_awaited()
    db.commit.assert_not_awaited()
    assert len(item.chat_messages) == 2

    # Another message (another id) is a new turn.
    item.chat_messages = _saved("m-1")
    await _chat(monkeypatch, AsyncMock(return_value={"reply": "Sure.", "proposal": None}),
                item=item, client_message_id="m-2")
    assert len(item.chat_messages) == 4


async def test_a_resend_saved_while_this_turn_ran_is_not_saved_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    # The first try lost on the browser's side but kept running here; the
    # resend finished first and saved the turn.
    item, db = _item(), _db()

    async def refresh(target: Any, _attrs: Any) -> None:
        target.chat_messages = _saved("m-1")

    db.refresh = AsyncMock(side_effect=refresh)
    msg = await _chat(monkeypatch, AsyncMock(return_value={"reply": "Sure.", "proposal": None}),
                      item=item, db=db, client_message_id="m-1")

    assert msg["text"] == "Done: x = 16."
    db.commit.assert_not_awaited()
    assert item.chat_messages == _saved("m-1")
