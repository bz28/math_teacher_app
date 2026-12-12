"""Question bank workshop chat orchestrator.

The teacher iterates with Claude in a persistent chat thread bolted to
each bank item. Claude can either just answer questions (proposal=null)
or return a scoped proposal (only the fields it wants to change). The
proposal is NOT applied to the live row — that only happens when the
teacher accepts via the /chat/accept endpoint. This two-step (propose
→ accept) shape keeps the teacher in control: Claude never silently
rewrites a question, and a bad proposal is one click away from being
discarded.
"""

import asyncio
import json
import logging
import os
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import anthropic
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.answer_agreement import safe_compare
from api.core.bank_chat_proposal import ChatOutcome, TurnDeadline, build_outcome
from api.core.construction_figures import (
    CONSTRUCTION_FIGURE_RULES,
    _join,
    failure_sentence,
    figure_sentence,
)
from api.core.document_vision import MAX_VISION_IMAGES, build_vision_content, fetch_source_documents
from api.core.geometry.facts import as_prompt
from api.core.llm_client import (
    MODEL_REASON,
    LLMMode,
    OutputTruncatedError,
    call_claude_json,
    call_claude_vision,
)
from api.core.llm_schemas import BANK_CHAT_REPLY_CONSTRUCTION_SCHEMA
from api.core.prompts import load_prompt
from api.core.subjects import get_config
from api.models.course import Course
from api.models.question_bank import QuestionBankItem
from api.models.unit import Unit

logger = logging.getLogger(__name__)

# Soft cap = frontend banner threshold (counted in TEACHER messages).
# Hard cap = backend enforced — bounded cost vector regardless of client.
# Window = trailing slice of chat_messages forwarded to Claude per call.
CHAT_SOFT_CAP = 20
CHAT_HARD_CAP = 100
CHAT_CONTEXT_WINDOW = 20

# The chat thinks before it answers. Without it, it wrote a rewrite's
# numbers before doing their arithmetic: asked three times to make x an
# integer (prod, 2026-12-06), it claimed x = 14, 11 and 11 for rewrites
# whose x is 89/6, 170/13 and 151/11. The same mechanism the solver
# (`step_decomposition`) has run on in prod: Sonnet 4.6, a thinking
# budget, the tool chosen "auto". Sonnet 5.5 can't take the chat's schema
# through structured outputs (its figure maps, e.g. `points`, are objects
# keyed by name, which strict schemas refuse). The reply itself runs to
# ~3.6k tokens at most in prod (max 3,595 of 4,096 before thinking), so
# max_tokens leaves that room on top of the budget.
CHAT_THINKING_BUDGET = 4000
CHAT_MAX_TOKENS = CHAT_THINKING_BUDGET + 6000
# Output streams at ~70 tokens/s; a full CHAT_MAX_TOKENS answer needs about
# 140 s, past call_claude_json's 90 s default.
CHAT_TIMEOUT_S = 150.0
# One turn's time. The browser waits 200 s (web/src/lib/api.ts,
# sendBankChat) and Railway cuts a request at ~300 s; a turn that outlives
# the browser is saved with nobody to see it, and the teacher's resend runs
# (and bills) it again. So the turn's AI work stops at CHAT_TURN_DEADLINE_S,
# with room left to save it and answer before the browser gives up; a turn
# that hits it saves nothing and says so. Optional work (the second ask on
# a missed answer, a documents re-ask, a redraw after the solve) starts only
# with CHAT_OPTIONAL_NEEDS_S left: about one more chat call and solve. Turns
# on the chat-rewrites eval took 20 s at the median and ~72 s at most.
CHAT_TURN_DEADLINE_S = 170.0
CHAT_OPTIONAL_NEEDS_S = 75.0
# Each chat call makes at most this many logged attempts, and the SDK none
# of its own (its default 2 retries each would hide up to 3x the time). The
# second is asked only for a failure another ask can fix (_worth_asking_again)
# and only with time left for it, after CHAT_RETRY_PAUSE_S.
CHAT_ATTEMPTS = 2
CHAT_RETRY_PAUSE_S = 1.0


# Error types the API sends (also mid-stream, with status 200) for a
# failure on its side that another ask can get past.
_TRANSIENT_ERROR_TYPES = frozenset({"overloaded_error", "api_error", "rate_limit_error"})


class AlreadyAnsweredError(Exception):
    """This message (by its client_message_id) already has a saved turn:
    `reply` is that turn's AI message. Nothing new was saved."""

    def __init__(self, reply: dict[str, Any]) -> None:
        super().__init__("This message was already answered")
        self.reply = reply


_CHAT_SYSTEM_TEMPLATE = load_prompt("bank_chat_system")


# The chat's figure section, put in at <<FIGURES>> (after formatting: the
# shared rules carry literal braces).
_CHAT_CONSTRUCTION_FIGURES = load_prompt("bank_chat_construction_figures")


def _chat_system_prompt(professor_role: str) -> str:
    return _CHAT_SYSTEM_TEMPLATE.format(professor_role=professor_role).replace(
        "<<FIGURES>>", _CHAT_CONSTRUCTION_FIGURES + CONSTRUCTION_FIGURE_RULES + "\n\n",
    )


def _strip_figure_svg_on_supersede(msg: dict[str, Any]) -> dict[str, Any]:
    """Drop the pre-rendered figure_svg from a superseded proposal —
    same shape as the route-layer helper in teacher_question_bank.
    Keeps the canonical figure_spec; only the rendered cache is shed."""
    proposal = msg.get("proposal")
    if not isinstance(proposal, dict):
        return msg
    cleaned_proposal: dict[str, Any] = {
        k: v for k, v in proposal.items() if k != "figure_svg"
    }
    steps = cleaned_proposal.get("solution_steps")
    if isinstance(steps, list):
        cleaned_proposal["solution_steps"] = [
            {k: v for k, v in s.items() if k != "figure_svg"}
            if isinstance(s, dict) else s
            for s in steps
        ]
    return {**msg, "proposal": cleaned_proposal}


def _strip_internal_fields(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Convert chat_messages into the {role, content} pairs Claude expects.

    The proposal payload + accepted/discarded flags are stored in our DB
    representation but Claude only needs the role and the text. We also
    inline a short note when a proposal was accepted/discarded so Claude
    knows the workshop history."""
    out: list[dict[str, str]] = []
    for m in messages:
        role = "assistant" if m.get("role") == "ai" else "user"
        text = m.get("text", "")
        if m.get("role") == "ai" and m.get("proposal"):
            if m.get("accepted"):
                text += "\n\n[Teacher accepted this proposal.]"
            elif m.get("discarded"):
                text += "\n\n[Teacher discarded this proposal.]"
            else:
                text += "\n\n[Proposal pending review.]"
        out.append({"role": role, "content": text})
    return out


def _build_user_context(item: QuestionBankItem, unit_name: str, course_name: str) -> str:
    """The current state of the question, sent on every chat call so Claude
    always sees the live values (after any prior accepts)."""
    parts = [
        f"Course: {course_name}",
        f"Topic: {unit_name}",
        "",
        f"Current question:\n{item.question}",
    ]
    if item.solution_steps:
        steps_text = "\n".join(
            f"  {i + 1}. {s.get('title', '')}: {s.get('description', '')}"
            for i, s in enumerate(item.solution_steps)
        )
        parts.append(f"\nCurrent solution:\n{steps_text}")
    if item.final_answer:
        parts.append(f"\nCurrent final answer: {item.final_answer}")
    if item.generation_prompt:
        parts.append(f"\nOriginal generation constraint: {item.generation_prompt}")
    return "\n".join(parts)


def _figure_context(item: QuestionBankItem) -> str:
    """The figures the model is editing, as data: the question's current
    figure and the one in its own pending proposal. Without them a
    follow-up ("now label angle 1") redraws from scratch and moves things.

    TODO(fact cards): a chat-proposed rewrite still has its words read back
    (the readings path). Moving it onto fact cards changes the chat schema,
    which retires the recorded teacher-chat eval; that waits for a
    recording budget."""
    parts: list[str] = []
    if isinstance(item.figure_spec, dict):
        parts.append(f"\nCurrent figure (figure_spec):\n{json.dumps(item.figure_spec)}")
        facts = getattr(item, "figure_facts", None)
        if isinstance(facts, dict):
            # What the figure (and any step figure) is checked against.
            parts.append(
                "\nThe problem's facts, which the figure and every step figure are checked "
                f"against:\n{json.dumps(as_prompt(facts), sort_keys=True)}",
            )
    pending = next(
        (
            m["proposal"] for m in reversed(item.chat_messages or [])
            if m.get("role") == "ai" and isinstance(m.get("proposal"), dict)
            and not m.get("accepted") and not m.get("discarded") and not m.get("superseded")
        ),
        None,
    )
    if pending and isinstance(pending.get("figure_spec"), dict):
        parts.append(
            "\nYour pending proposal's figure (not accepted yet):\n"
            + json.dumps(pending["figure_spec"]),
        )
    return "".join(parts)


async def chat_with_bank_item(
    db: AsyncSession,
    item: QuestionBankItem,
    course: Course,
    *,
    teacher_message: str,
    user_id: uuid.UUID,
    client_message_id: str | None = None,
) -> dict[str, Any]:
    """Append the teacher's message, call Claude, append the AI response,
    persist. Returns the AI message dict that was just appended.

    `client_message_id` is the browser's id for this message, kept when it
    resends one that timed out on its side: a turn already saved under it
    raises AlreadyAnsweredError with it, rather than run (and bill) again."""
    deadline = TurnDeadline(CHAT_TURN_DEADLINE_S, optional_needs=CHAT_OPTIONAL_NEEDS_S)
    teacher_message = teacher_message.strip()
    if not teacher_message:
        raise ValueError("Empty message")

    # Initialize the column for legacy rows that pre-date the migration default
    if item.chat_messages is None:
        item.chat_messages = []

    if (saved := saved_turn(item.chat_messages, client_message_id)) is not None:
        raise AlreadyAnsweredError(saved)

    # Hard cap: refuse new messages once a teacher has sent CHAT_HARD_CAP.
    # The frontend nudges at CHAT_SOFT_CAP, this is the actual limit so the
    # cost is bounded regardless of client behavior.
    teacher_count = sum(1 for m in item.chat_messages if m.get("role") == "teacher")
    if teacher_count >= CHAT_HARD_CAP:
        raise ValueError(
            f"Chat limit reached ({CHAT_HARD_CAP} messages). Clear the chat or start a new question."
        )

    now = datetime.now(UTC).isoformat()

    # Build the prompt against the future history (existing + the new
    # teacher message), but DON'T persist it yet — if Claude fails we
    # don't want a stranded teacher message in the DB. Persist both
    # messages atomically after Claude returns.
    teacher_msg: dict[str, Any] = {"role": "teacher", "text": teacher_message, "ts": now}
    if client_message_id:
        teacher_msg["client_message_id"] = client_message_id
    pending_history = [*item.chat_messages, teacher_msg]

    # Build prompt context
    unit_name = course.name
    if item.unit_id:
        unit = (await db.execute(select(Unit).where(Unit.id == item.unit_id))).scalar_one_or_none()
        if unit:
            unit_name = unit.name

    cfg = get_config(course.subject)
    system_prompt = _chat_system_prompt(str(cfg["professor_role"]))

    user_context = _build_user_context(item, unit_name, course.name) + _figure_context(item)

    # Trim history for the call (uses the pending list including the new msg)
    history = _strip_internal_fields(pending_history[-CHAT_CONTEXT_WINDOW:])

    doc_ids = [uuid.UUID(d) for d in (item.source_doc_ids or [])]
    images = await fetch_source_documents(
        db, doc_ids, item.course_id, max_images=MAX_VISION_IMAGES,
    )

    # Build the user message that opens the conversation context
    seed_lines = [user_context, "", "Conversation:"]
    for h in history:
        prefix = "Teacher" if h["role"] == "user" else "You"
        seed_lines.append(f"\n{prefix}: {h['content']}")
    seed_lines.append("\nNow respond to the teacher's most recent message.")
    seed = "\n".join(seed_lines)

    try:
        async with asyncio.timeout(deadline.remaining()):
            try:
                result = await _call_chat(system_prompt, seed, images, user_id=user_id, deadline=deadline)
            except Exception as e:
                logger.exception("Bank chat call failed")
                raise RuntimeError(f"AI chat failed: {e}") from e
            outcome = await build_outcome(
                result, item, course, teacher_message=teacher_message, user_id=user_id, deadline=deadline,
            )
    except TimeoutError as e:
        # Nothing is saved, so the teacher's resend starts clean.
        logger.warning("Bank chat turn passed its %.0f s deadline", CHAT_TURN_DEADLINE_S)
        raise RuntimeError("The AI took too long to answer, and nothing was changed. Please try again.") from e
    if outcome.missed_its_answer and not deadline.allows_optional():
        # No time for a second ask: the reply carries the honest note.
        logger.warning("Bank chat answer missed, and no time is left to ask again")
    elif outcome.missed_its_answer:
        # The rewrite doesn't give the answer the chat wrote it for (it
        # picks numbers before doing the arithmetic: prod, 2026-12-06, a
        # "make x an integer" asked three times, three fractions). One more
        # try, told what its numbers really give. Text only: a miss is
        # arithmetic, and the source documents are most of a call's cost.
        try:
            async with asyncio.timeout(deadline.remaining()):
                raw = await _call_chat(
                    system_prompt, seed + _missed_answer_feedback(outcome), [], user_id=user_id, deadline=deadline,
                )
                retry = await build_outcome(
                    raw, item, course, teacher_message=teacher_message, user_id=user_id, deadline=deadline,
                )
        except TimeoutError:
            logger.warning("Bank chat retry ran out of time; keeping the first proposal, with its note")
        except Exception:
            # An eval's replay must see a retry it has no recording for.
            if os.environ.get("HARNESS_LLM_MODE", "off") != "off":
                raise
            logger.exception("Bank chat retry failed; keeping the first proposal")
        else:
            if _retry_improves(outcome, retry):
                outcome = retry
    proposal = outcome.proposal
    reply = _construction_reply(
        outcome.reply, proposal, item, teacher_message, outcome.question_text,
        top_construction=outcome.top_construction, top_issues=outcome.top_issues,
        step_drops=outcome.construction_step_drops, figure_drop=outcome.figure_drop,
        other_step_drops=outcome.step_drops, resolved=outcome.resolved,
        touches_figure=outcome.touches_figure or bool(outcome.figure_drop or outcome.step_drops),
    )
    if note := _missed_answer_note(outcome):
        reply = f"{reply}\n\n{note}".strip()

    ai_msg: dict[str, Any] = {
        "role": "ai",
        "text": reply or "(no reply)",
        "ts": datetime.now(UTC).isoformat(),
    }
    if proposal:
        ai_msg["proposal"] = proposal

    # Single-pending invariant: a new reply supersedes any earlier
    # unresolved proposals. Without this, discarding the most recent
    # proposal would let a stale older one bubble back as "pending"
    # and the teacher would think the same suggestion came back.
    #
    # When marking superseded, also strip the pre-rendered figure_svg
    # from the proposal (canonical figure_spec stays for audit). The
    # SVG was needed only for the preview UI while the proposal was
    # pending — once superseded it's dead weight in the JSON column.
    # Over a long chat with multiple geometry revisions this strip
    # prevents accumulated multi-KB SVGs from bloating chat_messages.
    # The chat as it is now, read with the item's row locked until the
    # commit: the turn ran for up to CHAT_TURN_DEADLINE_S, and the teacher
    # may have accepted, discarded or cleared meanwhile. The new turn goes
    # on the end of that, not of the list read when the turn started. A
    # resend of this same message may have been saved meanwhile too (its
    # first try lost on the browser's side but still running here): then
    # that turn stands, and this one isn't saved twice.
    await db.refresh(item, ["chat_messages"], with_for_update=True)
    current = list(item.chat_messages or [])
    if (saved := saved_turn(current, client_message_id)) is not None:
        await db.commit()  # nothing to write: just let go of the row
        raise AlreadyAnsweredError(saved)
    superseded_history = [
        _strip_figure_svg_on_supersede({**m, "superseded": True})
        if (
            m.get("role") == "ai"
            and m.get("proposal")
            and not m.get("accepted")
            and not m.get("discarded")
            and not m.get("superseded")
        )
        else m
        for m in [*current, teacher_msg]
    ]
    item.chat_messages = [*superseded_history, ai_msg]
    await db.commit()

    return ai_msg


def saved_turn(messages: list[dict[str, Any]], client_message_id: str | None) -> dict[str, Any] | None:
    """The AI reply already saved for the teacher message sent under
    `client_message_id`, if there is one."""
    if not client_message_id:
        return None
    for i, m in enumerate(messages):
        if m.get("role") == "teacher" and m.get("client_message_id") == client_message_id:
            return next((r for r in messages[i + 1:] if r.get("role") == "ai"), None)
    return None


_CHAT_PROMPT_IDS = ("bank_chat_system", "bank_chat_construction_figures", "construction_figure_rules")
# call_claude_vision doesn't take the chat's role as a separate system
# prompt here: it is inlined ahead of the documents. The preamble is loud on
# purpose: without it Claude tends to read the source docs as "the question
# to edit" rather than reference material.
_SOURCE_PREAMBLE = (
    "The attached documents are the SOURCE MATERIALS the question "
    "was originally generated from — textbook pages, worksheets, "
    "or notes. They are reference for style/notation/topic only. "
    "They are NOT the question you are revising. The question to "
    "revise is in the 'Current question:' text further down."
)


async def _call_chat(
    system_prompt: str, seed: str, images: list[Any], *, user_id: uuid.UUID, deadline: TurnDeadline | None = None,
) -> dict[str, Any]:
    """One chat turn: with the source documents when there are any (the
    retry goes without them: a miss is arithmetic, and the documents are
    most of a call's cost). Thinks first (CHAT_THINKING_BUDGET).

    Both paths make CHAT_ATTEMPTS logged attempts at most, with no SDK
    retries hidden inside them, and the second only for a failure another
    ask can fix and only while the turn has time for it."""
    content = build_vision_content(images, f"{system_prompt}\n\n{_SOURCE_PREAMBLE}\n\n{seed}") if images else None
    for attempt in range(1, CHAT_ATTEMPTS + 1):
        try:
            if content is not None:
                return await call_claude_vision(
                    content,
                    mode=LLMMode.BANK_CHAT,
                    tool_schema=BANK_CHAT_REPLY_CONSTRUCTION_SCHEMA,
                    user_id=str(user_id),
                    model=MODEL_REASON,
                    max_tokens=CHAT_MAX_TOKENS,
                    thinking_budget=CHAT_THINKING_BUDGET,
                    prompt_ids=_CHAT_PROMPT_IDS,
                    transport_retries=0,
                )
            return await call_claude_json(
                system_prompt,
                seed,
                mode=LLMMode.BANK_CHAT,
                tool_schema=BANK_CHAT_REPLY_CONSTRUCTION_SCHEMA,
                user_id=str(user_id),
                model=MODEL_REASON,
                max_tokens=CHAT_MAX_TOKENS,
                thinking_budget=CHAT_THINKING_BUDGET,
                timeout=CHAT_TIMEOUT_S,
                max_retries=1,
                transport_retries=0,
                prompt_ids=_CHAT_PROMPT_IDS,
            )
        except (RuntimeError, httpx.TransportError) as e:
            # httpx.TransportError: the documents call streams, and a
            # connection that drops or stalls mid-stream reaches us as
            # httpx's own error, not wrapped by the SDK.
            if attempt == CHAT_ATTEMPTS or not _worth_asking_again(e):
                raise
            if deadline is not None and not deadline.allows_optional():
                logger.warning("Bank chat attempt %d failed (%s); no time to ask again", attempt, e)
                raise
            logger.warning("Bank chat attempt %d failed (%s); asking once more", attempt, e)
            await asyncio.sleep(CHAT_RETRY_PAUSE_S)
    raise AssertionError("unreachable")


def _worth_asking_again(error: Exception) -> bool:
    """A failure another ask can fix: an answer that came back unusable
    (with thinking the tool can't be forced, so the model may answer
    without it: the solver, on the same setup, 12 of 353 text calls in
    prod; or it ran out of tokens), or a transient API failure (overloaded,
    rate limited, a dropped or timed-out connection, a 5xx). Not a request
    the API refused (4xx), the cost limit, or the circuit breaker."""
    if isinstance(error, httpx.TransportError):
        return True  # dropped, reset or timed out while the stream was read
    cause = error if isinstance(error, OutputTruncatedError) else error.__cause__
    if isinstance(cause, (ValueError, OutputTruncatedError, anthropic.APIConnectionError, httpx.TransportError)):
        return True  # APITimeoutError is an APIConnectionError
    if isinstance(cause, anthropic.APIStatusError):
        # An error sent mid-stream comes with the stream's status, 200: its
        # body says what it was.
        err = cause.body.get("error") if isinstance(cause.body, dict) else None
        kind = err.get("type") if isinstance(err, dict) else None
        return (
            cause.status_code in (408, 409, 429)
            or cause.status_code >= 500
            or kind in _TRANSIENT_ERROR_TYPES
        )
    return False


def _retry_improves(first: ChatOutcome, retry: ChatOutcome) -> bool:
    """Take the retry only when it is a new rewrite the solver verified, and
    it keeps any figure the first one drew. One that couldn't be re-solved
    would show the chat's own unchecked answer, one with no proposal would
    drop a verified one, and one with the same numbers can claim the answer
    it was just told and so hide the miss (review of PR #1112)."""
    def numbers(outcome: ChatOutcome) -> list[str]:
        # In order and signed: 3x + 5 → 5x + 3 or 3x - 5 is a new rewrite.
        question = re.sub(r"[−–]", "-", str((outcome.proposal or {}).get("question") or ""))
        return re.findall(r"-?\d+(?:\.\d+)?", re.sub(r"-(?:\s|\\[,;: ])*", "-", question))

    def drew(outcome: ChatOutcome) -> bool:
        return bool((outcome.proposal or {}).get("figure_svg"))

    # The solver's answer is the same: whatever the formatting (1,200 vs
    # 1200, \frac12 vs \frac{1}{2}), the retry didn't change the problem.
    same_answer = safe_compare(first.solved_answer, retry.solved_answer).agree is True
    return (retry.resolved and not same_answer and numbers(retry) != numbers(first)
            and (drew(retry) or not drew(first)))


def _missed_answer_feedback(outcome: ChatOutcome) -> str:
    """What the retry is told: its rewrite, the answer it claimed, and the
    answer that rewrite really has."""
    question = (outcome.proposal or {}).get("question") or outcome.question_text
    return (
        "\n\nYour proposal rewrote the question as:\n"
        f"{question}\n"
        f"You said its answer is: {outcome.claimed_answer}\n"
        f"Solved independently, that question's answer is: {outcome.solved_answer}\n"
        "So the rewrite does not do what you meant it to. Propose it again. Before you "
        "write the new question, work out its numbers and solve it yourself, and only "
        "keep numbers that give the answer you state and do what the teacher asked."
    )


def _missed_answer_note(outcome: ChatOutcome) -> str:
    """Told to the teacher when the version shown doesn't give the answer
    its chat reply aimed for: the proposal is still correct (its answer is
    the solver's), it just isn't what was meant. Measured against the shown
    version's own aim, not the first try's: a retry may fairly aim for a
    different whole number. Plain text, from the parts that disagree (the
    chat bubble doesn't render LaTeX); "" when nothing disagrees."""
    if not outcome.resolved:
        return ""
    misses = safe_compare(outcome.claimed_answer, outcome.solved_answer).misses
    if not misses:
        return ""

    def said(which: int) -> str:
        return " and ".join(f"{m[0]} = {m[which]}" if m[0] else m[which] for m in misses)

    return (
        f"Heads up: I aimed for {said(1)}, but this version works out to {said(2)} (shown below). "
        "Ask me again, or edit the numbers yourself."
    )


def _construction_reply(
    reply: str,
    proposal: dict[str, Any] | None,
    item: QuestionBankItem,
    teacher_message: str,
    question_text: str,
    *,
    top_construction: bool,
    top_issues: list[str],
    step_drops: dict[int, list[str]],
    figure_drop: str | None = None,
    other_step_drops: list[str] | None = None,
    resolved: bool = False,
    touches_figure: bool | None = None,
) -> str:
    """The teacher-facing reply.

    When the proposal touches a figure (one is added, changed, or couldn't
    be drawn, for the question or a step), the whole reply is written by
    code from the proposal: what changed in the question, its steps and its
    answer, and what came of each figure. The model's own words are not
    shown then: it wrote them before anything was drawn, and no list of
    words can tell its description of a picture ("the hexagon is now
    rotated", "the answer is written inside") from the rest.

    Otherwise the model's reply is kept, less any sentence claiming a
    figure that wasn't drawn."""
    from api.core.question_bank_generation import _FIGURE_REFERENCE

    other_step_drops = other_step_drops or []
    drew_top = bool(proposal and proposal.get("figure_svg"))
    steps = (proposal or {}).get("solution_steps") or []
    drew_step = any(isinstance(s, dict) and s.get("figure_svg") for s in steps)
    if touches_figure is None:
        touches_figure = bool(
            top_construction or step_drops or figure_drop or other_step_drops or drew_top
            or any(isinstance(s, dict) and s.get("figure_spec") for s in steps)
        )
    rewrites = bool(proposal and proposal.get("question"))
    has_figure = drew_top or (not rewrites and bool(item.figure_svg))
    missing = (not has_figure and _FIGURE_REFERENCE.search(question_text or "") is not None
               and not (top_construction and not drew_top))
    removed = _removal_notes(proposal, item, drew_top=drew_top, rewrites=rewrites, failed=top_construction)
    if not touches_figure:
        notes: list[str] = []
        if not drew_top and not drew_step and _CLAIMS_FIGURE.search(reply):
            reply = " ".join(s for s in _sentences(reply) if not _CLAIMS_FIGURE.search(s))
            notes.append("No diagram was added.")
        notes += removed
        if missing:
            notes.append("This problem refers to a figure, and it doesn't have one yet.")
        return "\n\n".join(filter(None, [reply, *notes])).strip()

    # What changed in the words, from the proposal itself.
    said: list[str] = []
    if proposal:
        if proposal.get("question"):
            said.append("I reworded the question.")
        if resolved:
            said.append(
                "The solution steps and final answer below were re-derived independently for the new wording "
                "rather than written by hand.",
            )
        else:
            old_steps = [(s.get("title"), s.get("description")) for s in (item_steps(item))]
            new_steps = [(s.get("title"), s.get("description")) for s in steps if isinstance(s, dict)]
            if steps and new_steps != old_steps:
                said.append("I rewrote the solution steps.")
            answer = proposal.get("final_answer")
            if answer and str(answer).strip() != str(getattr(item, "final_answer", "") or "").strip():
                said.append(f"The final answer is now “{str(answer).strip()}”.")
    # What came of each figure, from what was drawn.
    figures: list[str] = []
    if top_construction and drew_top:
        assert proposal is not None
        figures.append(figure_sentence(
            proposal["figure_spec"], teacher_message, updated=bool(item.figure_spec),
            problem_text=question_text, facts=proposal.get("figure_facts"),
        ))
    elif top_construction:
        figures.append(failure_sentence(top_issues or ["the figure didn't pass its check"]))
    elif drew_top:
        figures.append("I've updated the diagram." if item.figure_spec else "I've added a diagram.")
    elif figure_drop:
        figures.append(figure_drop + (" This proposal doesn't include one." if proposal else ""))
    drawn_steps = [
        str(n) for n, s in enumerate(steps, start=1) if isinstance(s, dict) and s.get("figure_svg")
    ]
    if drawn_steps:
        plural = "s" if len(drawn_steps) > 1 else ""
        figures.append(f"I've added a diagram to step{plural} {_join(drawn_steps)}.")
    figures += [
        f"{failure_sentence(issues, step=n)} That step is shown without one."
        for n, issues in sorted(step_drops.items())
    ]
    figures += [f"{d} That step is shown without one." for d in other_step_drops]
    figures += removed
    if missing:
        figures.append("This problem refers to a figure, and it doesn't have one yet.")
    if proposal is None:
        figures.append("Nothing was changed.")
    return "\n\n".join(filter(None, [" ".join(said), " ".join(figures)])).strip()


def _removal_notes(
    proposal: dict[str, Any] | None, item: Any, *, drew_top: bool, rewrites: bool, failed: bool,
) -> list[str]:
    """What accepting the proposal takes away: the question's diagram when
    the question is reworded without a new one (accept clears it, since it
    no longer matches), and a step's diagram when the steps are rewritten
    without it."""
    if not proposal:
        return []
    out: list[str] = []
    if rewrites and not drew_top and getattr(item, "figure_svg", None):
        why = "the new diagram didn't pass its check" if failed else "the reworded question comes without one"
        out.append(f"Accepting this removes the current diagram: {why}.")
    new_steps = proposal.get("solution_steps")
    if isinstance(new_steps, list):
        new = [s for s in new_steps if isinstance(s, dict)]
        lost = [str(n) for n, s in enumerate(item_steps(item), start=1)
                if s.get("figure_svg") and not (n <= len(new) and new[n - 1].get("figure_svg"))]
        if lost:
            plural = "s" if len(lost) > 1 else ""
            out.append(f"Accepting this removes the diagram{plural} on step{plural} {_join(lost)}.")
    return out


def item_steps(item: Any) -> list[dict[str, Any]]:
    steps = getattr(item, "solution_steps", None)
    return [s for s in steps if isinstance(s, dict)] if isinstance(steps, list) else []


def _proposal_has_construction_step(proposal: dict[str, Any] | None) -> bool:
    from api.core.question_bank_generation import _is_construction

    return bool(proposal) and any(
        isinstance(s, dict) and _is_construction(s.get("figure_spec"))
        for s in (proposal or {}).get("solution_steps") or []
    )


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


# A sentence saying a figure was made or changed: "I added a diagram",
# "I connected B to D", "I've included the diagonal BD", "BD now appears".
_PART = r"(?!(?:SAS|ASA|AAS|SSS|HL|AA|SSA|CPCTC|OK)(?![A-Za-z]))(?:[A-Z][0-9]*'*){2,3}(?![A-Za-z])"
_CLAIMS_FIGURE = re.compile(
    r"\b(?:add(?:ed)?|drew|drawn|draw|includ(?:e|ed)|attach(?:ed)?|label(?:l)?ed|mark(?:ed)?|updat(?:e|ed)|creat(?:e|ed))\b"
    r"[^.!?]*\b(?:diagram|figure|drawing|sketch|picture)s?\b"
    r"|\b(?:diagram|figure|drawing|sketch|picture)s?\b[^.!?]*\b(?:added|drawn|included|attached|updated|created|labell?ed|marked)\b"
    r"|\b(?:connect(?:ed|s)?|join(?:ed|s)?|drew|drawn|add(?:ed)?|includ(?:e|ed|es)|extend(?:ed|s)?|show(?:s|n|ed)?"
    r"|label(?:l)?ed|mark(?:ed)?)\b[^.!?]*"
    rf"(?:(?<![A-Za-z])[A-Z][0-9]*'*\s+(?:and|to|with)\s+[A-Z][0-9]*'*(?![A-Za-z])|(?<![A-Za-z]){_PART}"
    r"|\b(?:diagonals?|segments?|rays?|lines?|angles?)\b)"
    rf"|\b(?:diagonals?|segments?|rays?)\s+{_PART}[^.!?]*\b(?:appears?|drawn|shown|added|included|connects?)\b",
)
