"""The workshop chat thinks before it answers, and a rewrite's figure is held
to the solver's answer, never the chat's unchecked claim.

Both from the same prod report (2026-12-06): asked to make x an integer, the
chat wrote numbers before doing their arithmetic (x = 89/6 claimed as 15),
and the figure was then checked against that wrong claim — "the answer makes
∠AEB 102°, but the figure has it at 108°" — so three of five replies lost a
correct diagram as well.
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import anthropic
import httpx
import pytest

import api.core.assignment_generation as assignment_generation
import api.core.question_bank_chat as qbc
import api.core.question_bank_generation as qbg
from api.core.geometry.facts import FigureFacts
from api.core.question_bank_chat import (
    CHAT_MAX_TOKENS,
    CHAT_THINKING_BUDGET,
    CHAT_TIMEOUT_S,
    chat_with_bank_item,
)

# The prod problem and its figure, which is right: ∠AEB is drawn at 107.7°,
# the true answer's (x = 174/11).
PROBLEM = (
    r"$\overline{AC}$ and $\overline{BD}$ intersect at $E$. $m\angle AEB = (7x - 3)^\circ$. "
    r"$m\angle BEC = (4x + 9)^\circ$. Find $x$, $m\angle AEB$, and $m\angle CED$."
)
FIGURE = {
    "type": "geometry", "shape": "construction",
    "points": {"A": [0.0, 0.0], "B": [5.217, 3.811], "C": [8.0, 0.0], "D": [2.783, -3.811], "E": [4.0, 0.0]},
    "segments": ["AC", "BD"], "angle_labels": {"AEB": "7x − 3", "BEC": "4x + 9"},
}
READING = FigureFacts.model_validate({
    "points": ["A", "B", "C", "D", "E"], "segments": ["AC", "BD"],
    "givens": [
        {"kind": "intersect", "items": ["AC", "BD"], "point": "E"},
        {"kind": "angle_measure", "items": ["AEB"], "expr": "7x - 3"},
        {"kind": "angle_measure", "items": ["BEC"], "expr": "4x + 9"},
    ],
    "find": [{"kind": "other", "item": "x"}, {"kind": "angle", "item": "AEB"}, {"kind": "angle", "item": "CED"}],
})
SOLVED = r"$x = \dfrac{174}{11}$"


def _item(*, question: str = "Old question.", final_answer: str | None = "$1$") -> MagicMock:
    item = MagicMock()
    item.chat_messages = []
    item.source_doc_ids = []
    item.unit_id = None
    item.course_id = uuid.uuid4()
    item.question = question
    item.solution_steps = None
    item.final_answer = final_answer
    item.figure_spec = None
    item.figure_svg = None
    item.figure_facts = None
    item.generation_prompt = None
    return item


def _course() -> MagicMock:
    course = MagicMock()
    course.subject = "math"
    course.name = "Geometry"
    return course


def _db() -> MagicMock:
    db = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()  # the chat as saved: unchanged meanwhile
    return db


def _rewrite(claimed: str) -> dict[str, Any]:
    return {"reply": "x is an integer now.", "proposal": {
        "question": PROBLEM, "final_answer": claimed, "solution_steps": None, "figure_spec": FIGURE,
    }}


async def _chat(monkeypatch: pytest.MonkeyPatch, chat: AsyncMock, solver: AsyncMock,
                *, item: MagicMock | None = None, images: list[Any] | None = None) -> dict[str, Any]:
    monkeypatch.setattr(qbc, "fetch_source_documents", AsyncMock(return_value=images or []))
    monkeypatch.setattr(qbc, "call_claude_json", chat)
    monkeypatch.setattr(assignment_generation, "generate_solutions", solver)
    return await chat_with_bank_item(
        _db(), item or _item(), _course(), teacher_message="make x an integer", user_id=uuid.uuid4(),
    )


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qbc, "CHAT_RETRY_PAUSE_S", 0.0)


@pytest.fixture
def reading() -> Any:
    with patch.object(qbg, "read_figure_facts", AsyncMock(return_value=(READING, []))) as m:
        yield m


@pytest.fixture
def redraw() -> Any:
    with patch.object(qbg, "redraw_figure", AsyncMock(return_value=None)) as m:
        yield m


# ── Thinking ───────────────────────────────────────────────────────────


def test_the_budget_leaves_room_for_the_reply() -> None:
    # The reply ran to 3,595 tokens in prod with no thinking at all.
    assert CHAT_THINKING_BUDGET >= 1024 and CHAT_MAX_TOKENS - CHAT_THINKING_BUDGET >= 4096
    # ~70 tokens/s: a full answer must fit inside the timeout.
    assert CHAT_TIMEOUT_S >= CHAT_MAX_TOKENS / 70


async def test_the_chat_thinks_and_so_does_its_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = AsyncMock(return_value={"reply": "x = 15 now.", "proposal": {
        "question": "$(8x - 5)$ and $(4x + 7)$ form a linear pair. Find $x$.", "final_answer": "$x = 15$",
    }})
    solver = AsyncMock(return_value=[{"question_text": "", "steps": [], "final_answer": r"$x = \frac{89}{6}$"}])

    await _chat(monkeypatch, chat, solver)

    assert chat.await_count == 2  # the first try missed its answer: one retry
    for call in chat.await_args_list:
        assert call.kwargs["thinking_budget"] == CHAT_THINKING_BUDGET
        assert call.kwargs["max_tokens"] == CHAT_MAX_TOKENS
        assert call.kwargs["timeout"] == CHAT_TIMEOUT_S


async def test_the_chat_with_source_documents_thinks(monkeypatch: pytest.MonkeyPatch) -> None:
    vision = AsyncMock(return_value={"reply": "Sure.", "proposal": None})
    monkeypatch.setattr(qbc, "call_claude_vision", vision)
    monkeypatch.setattr(qbc, "build_vision_content", lambda images, text: [{"type": "text", "text": text}])

    await _chat(monkeypatch, AsyncMock(), AsyncMock(), images=[object()])

    kwargs = vision.await_args.kwargs
    assert kwargs["thinking_budget"] == CHAT_THINKING_BUDGET and kwargs["max_tokens"] == CHAT_MAX_TOKENS
    sent = vision.await_args.args[0][0]["text"]
    assert "SOURCE MATERIALS" in sent and "NOT the question you are revising" in sent


def api_error(status: int) -> anthropic.APIStatusError:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.APIStatusError(f"{status}", response=httpx.Response(status, request=request), body=None)


def _unusable() -> RuntimeError:
    err = RuntimeError("Failed to parse Claude Vision response: No tool_use block in response")
    err.__cause__ = ValueError("No tool_use block in response")
    return err


async def test_an_unusable_answer_with_documents_is_asked_once_more(monkeypatch: pytest.MonkeyPatch) -> None:
    # With thinking the tool can't be forced, and the vision call makes one
    # attempt: a reply without the tool call gets one more try.
    vision = AsyncMock(side_effect=[_unusable(), {"reply": "Sure.", "proposal": None}])
    monkeypatch.setattr(qbc, "call_claude_vision", vision)
    monkeypatch.setattr(qbc, "build_vision_content", lambda images, text: [{"type": "text", "text": text}])

    msg = await _chat(monkeypatch, AsyncMock(), AsyncMock(), images=[object()])

    assert vision.await_count == 2 and msg["text"] == "Sure."


async def test_documents_are_asked_at_most_twice_and_refused_requests_not_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qbc, "build_vision_content", lambda images, text: [{"type": "text", "text": text}])
    vision = AsyncMock(side_effect=[_unusable(), _unusable(), {"reply": "never", "proposal": None}])
    monkeypatch.setattr(qbc, "call_claude_vision", vision)
    with pytest.raises(RuntimeError, match="AI chat failed"):
        await _chat(monkeypatch, AsyncMock(), AsyncMock(), images=[object()])
    assert vision.await_count == 2

    # A request the API refused (4xx) fails the same way again: not re-asked.
    refused = RuntimeError("Claude Vision API error: bad request")
    refused.__cause__ = api_error(400)
    rejected = AsyncMock(side_effect=refused)
    monkeypatch.setattr(qbc, "call_claude_vision", rejected)
    with pytest.raises(RuntimeError, match="AI chat failed"):
        await _chat(monkeypatch, AsyncMock(), AsyncMock(), images=[object()])
    assert rejected.await_count == 1


# ── A rewrite's figure is held to the solver's answer ─────────────────


async def test_a_wrong_claim_no_longer_costs_a_right_figure(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock, redraw: AsyncMock,
) -> None:
    # The prod reply: the chat claims x = 15, the numbers give 174/11. The
    # figure is right; before, it was checked against 15 and dropped.
    chat = AsyncMock(return_value=_rewrite("$x = 15$"))
    solver = AsyncMock(return_value=[{"question_text": PROBLEM, "steps": [], "final_answer": SOLVED}])

    msg = await _chat(monkeypatch, chat, solver)

    proposal = msg["proposal"]
    assert proposal["final_answer"] == SOLVED
    assert proposal["figure_svg"] and proposal["figure_spec"] == FIGURE
    redraw.assert_not_awaited()  # nothing for a redraw to fix
    assert "couldn't draw" not in msg["text"]
    # The reading isn't shown the unchecked claim either.
    assert all(c.kwargs["final_answer"] == "" for c in reading.await_args_list)


async def test_a_figure_that_contradicts_the_solvers_answer_gets_its_redraw(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock, redraw: AsyncMock,
) -> None:
    # The solver says x = 15 (∠AEB = 102°); the figure has ∠AEB at 108°.
    chat = AsyncMock(return_value=_rewrite("$x = 15$"))
    solver = AsyncMock(return_value=[{"question_text": PROBLEM, "steps": [], "final_answer": "$x = 15$"}])

    msg = await _chat(monkeypatch, chat, solver)

    assert redraw.await_count == 1
    issues = redraw.await_args.args[2]
    assert any("the answer makes ∠AEB 102°" in i for i in issues), issues
    assert msg["proposal"]["figure_svg"] is None and msg["proposal"]["figure_spec"] is None


async def test_the_solver_answer_is_checked_after_the_solve(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock,
) -> None:
    order: list[str] = []
    real = qbg._resolve_figure_with_retry

    async def resolve(*args: Any, **kwargs: Any) -> Any:
        order.append(f"figure:{kwargs.get('final_answer')}")
        return await real(*args, **kwargs)

    async def solve(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        order.append("solve")
        return [{"question_text": PROBLEM, "steps": [], "final_answer": SOLVED}]

    monkeypatch.setattr(qbg, "_resolve_figure_with_retry", resolve)
    await _chat(monkeypatch, AsyncMock(return_value=_rewrite("$x = 15$")), AsyncMock(side_effect=solve))

    # Checked without an answer, solved, then held to the solver's answer.
    assert order[:3] == ["figure:", "solve", f"figure:{SOLVED}"]


async def test_a_figure_only_edit_is_still_held_to_the_stored_answer(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock, redraw: AsyncMock,
) -> None:
    # Question unchanged: its stored answer is the trusted one (x = 15 here,
    # which the figure contradicts), and no solve runs.
    chat = AsyncMock(return_value={"reply": "Drew it.", "proposal": {"figure_spec": FIGURE}})
    solver = AsyncMock()

    msg = await _chat(monkeypatch, chat, solver, item=_item(question=PROBLEM, final_answer="$x = 15$"))

    solver.assert_not_awaited()
    assert reading.await_args.kwargs["final_answer"] == "$x = 15$"
    assert redraw.await_count == 1
    assert "proposal" not in msg or not msg["proposal"].get("figure_svg")


async def test_a_rewrite_that_cant_be_solved_is_still_checked_against_the_answer_shown(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock, redraw: AsyncMock,
) -> None:
    # No solver answer: the chat's own is the one shown, so the figure must
    # still agree with it (and never print it).
    chat = AsyncMock(return_value=_rewrite("$x = 15$"))
    solver = AsyncMock(side_effect=RuntimeError("solver down"))

    msg = await _chat(monkeypatch, chat, solver)

    proposal = msg["proposal"]
    assert proposal["final_answer"] == "$x = 15$"
    assert proposal["figure_svg"] is None and proposal["figure_spec"] is None
    redraw.assert_not_awaited()


# ── Step figures are drawn on the question figure as it ends up ───────

REDRAWN = {**FIGURE, "angle_labels": {"AEB": "7x − 3", "BEC": "4x + 9", "CED": ""}}
STEP = {"title": "Vertical angles", "description": "∠CED = ∠AEB.", "figure_spec": FIGURE}


def _steps_passed(seen: list[Any]) -> AsyncMock:
    """A step renderer that draws every step figure it is given (as if it
    passed its check), noting what it was drawn on."""
    async def render(steps: list[Any], **kwargs: Any) -> Any:
        seen.append(kwargs["question_spec"])
        out = [{**s, "figure_svg": "<svg/>"} if s.get("figure_spec") else dict(s) for s in steps]
        return out, {}, None
    return AsyncMock(side_effect=render)


async def test_the_solvers_steps_are_drawn_on_the_figure_as_it_ends_up(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock,
) -> None:
    # Held to the solver's answer, the question figure is redrawn; the
    # steps must be checked against that redrawn figure, not the old one.
    order: list[str] = []

    async def resolve(*_a: Any, **kwargs: Any) -> Any:
        order.append("figure")
        return (REDRAWN if kwargs.get("final_answer") else FIGURE), "<svg/>", [], READING

    drawn_on: list[Any] = []
    render = _steps_passed(drawn_on)

    async def steps(*a: Any, **k: Any) -> Any:
        order.append("steps")
        return await render(*a, **k)

    monkeypatch.setattr(qbg, "_resolve_figure_with_retry", resolve)
    monkeypatch.setattr(qbg, "_render_step_figures_with_retry", steps)
    solver = AsyncMock(return_value=[{"question_text": PROBLEM, "steps": [STEP], "final_answer": SOLVED}])

    msg = await _chat(monkeypatch, AsyncMock(return_value=_rewrite(SOLVED)), solver)

    assert order == ["figure", "figure", "steps"]  # before the solve, after it, then the steps
    assert drawn_on == [REDRAWN]
    assert msg["proposal"]["figure_spec"] == REDRAWN
    assert msg["proposal"]["solution_steps"][0]["figure_svg"]


async def test_a_dropped_question_figure_takes_the_solvers_step_figures_with_it(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock, redraw: AsyncMock,
) -> None:
    # The figure contradicts the solver (x = 15 makes ∠AEB 102°) and its
    # redraw fails: no question figure, so no step drawn on it either.
    monkeypatch.setattr(qbg, "_render_step_figures_with_retry", _steps_passed([]))
    solver = AsyncMock(return_value=[{"question_text": PROBLEM, "steps": [STEP], "final_answer": "$x = 15$"}])

    msg = await _chat(monkeypatch, AsyncMock(return_value=_rewrite("$x = 15$")), solver)

    proposal = msg["proposal"]
    assert proposal["figure_svg"] is None
    step = proposal["solution_steps"][0]
    assert "figure_spec" not in step and "figure_svg" not in step
    assert "the diagram for step 1" in msg["text"] and "question's diagram" in msg["text"]


async def test_an_unsolved_rewrites_step_figures_go_with_its_question_figure(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock, redraw: AsyncMock,
) -> None:
    # Can't be re-solved: the figure passes without an answer, then fails
    # against the claim shown (x = 15). The chat's own step figure, drawn
    # on it, must go too.
    monkeypatch.setattr(qbg, "_render_step_figures_with_retry", _steps_passed([]))
    reply = _rewrite("$x = 15$")
    reply["proposal"]["solution_steps"] = [STEP]

    msg = await _chat(monkeypatch, AsyncMock(return_value=reply), AsyncMock(side_effect=RuntimeError("down")))

    proposal = msg["proposal"]
    assert proposal["figure_svg"] is None
    step = proposal["solution_steps"][0]
    assert "figure_spec" not in step and "figure_svg" not in step


async def test_a_rewrite_whose_figure_is_dropped_first_draws_no_step_on_it(
    monkeypatch: pytest.MonkeyPatch, reading: AsyncMock,
) -> None:
    # The question figure fails before the solve: the chat's step
    # constructions never reach the renderer.
    async def resolve(*_a: Any, **_k: Any) -> Any:
        return None, None, ["the figure doesn't match the problem"], None

    given: list[Any] = []

    async def render(steps: list[Any], **_k: Any) -> Any:
        given.extend(steps)
        return [dict(s) for s in steps], {}, None

    monkeypatch.setattr(qbg, "_resolve_figure_with_retry", resolve)
    monkeypatch.setattr(qbg, "_render_step_figures_with_retry", AsyncMock(side_effect=render))
    reply = _rewrite("$x = 15$")
    reply["proposal"]["solution_steps"] = [STEP]

    msg = await _chat(monkeypatch, AsyncMock(return_value=reply), AsyncMock(side_effect=RuntimeError("down")))

    assert given and not any("figure_spec" in s for s in given)
    assert "the diagram for step 1" in msg["text"]
