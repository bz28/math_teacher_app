"""LLM Tutor Layer: step-chat and answer checking modes.

All calls use call_claude_json from llm_client for consistent retry,
circuit breaker, cost tracking, and logging.

Cost optimizations:
- Haiku for classification/eval tasks
- Prompt caching via cache_control on static system prompts
- Trimmed conversation history (last 6 exchanges instead of 10)
"""

import logging
from dataclasses import dataclass

import anthropic

from api.core.constants import LLM_HISTORY_LIMIT
from api.core.llm_client import (
    MODEL_REASON,
    LLMMode,
    OutputTruncatedError,
    call_claude_json,
)
from api.core.llm_schemas import ANSWER_EQUIVALENCE_SCHEMA, FEEDBACK_SCHEMA
from api.core.prompts import load_prompt
from api.core.subjects import Subject, get_config

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

_STEP_CHAT_TEMPLATE = load_prompt("tutor_step_chat")

_COMPLETED_CHAT_TEMPLATE = load_prompt("tutor_completed_chat")

_ANSWER_EQUIVALENCE_TEMPLATE = load_prompt("tutor_answer_equivalence")


def _build_step_chat_prompt(subject: str) -> str:
    cfg = get_config(subject)
    return _STEP_CHAT_TEMPLATE.format(tutor_role=cfg["tutor_role"])


def _build_completed_chat_prompt(subject: str) -> str:
    cfg = get_config(subject)
    return _COMPLETED_CHAT_TEMPLATE.format(tutor_role=cfg["tutor_role"])


def _build_equivalence_prompt(subject: str) -> str:
    cfg = get_config(subject)
    return _ANSWER_EQUIVALENCE_TEMPLATE.format(
        tutor_role=cfg["tutor_role"],
        equivalence_adjective=cfg["equivalence_adjective"],
        equivalence_examples=cfg["equivalence_examples"],
    )


# ---------------------------------------------------------------------------
# Chat call settings (step chat + completed chat)
# ---------------------------------------------------------------------------

# The tutor thinks before it answers. Without it, a reply that needs
# arithmetic (a new example, a re-worked step) was worked out in the
# reply itself, and the student read the false starts: "...actually, let
# me give you a purely integer example" (3 of 34 replayed prod questions
# on the old settings, 0 of 34 with thinking). Replays used 130 thinking
# tokens at the median; 1024 is the API minimum and kept the slowest
# reply at 19.6 s where 2048 reached 27 s, with the same 0 of 34.
TUTOR_THINKING_BUDGET = 1024
# Thinking counts toward max_tokens, so this leaves ~1000 tokens for the
# reply. The longest real reply was ~470 (prod and replay); the old cap
# of 512 cut one prod reply mid-sentence (2026-10-26).
TUTOR_MAX_TOKENS = 2048
# The call isn't streamed, so the timeout bounds the whole generation.
# Replays generated at ~64 tokens/s (1256 tokens in 19.6 s): a reply that
# runs to the cap needs ~32 s plus time to first token. 45 s lets it
# finish (and come back as a truncation, not a timeout).
TUTOR_CALL_TIMEOUT_S = 45.0
TUTOR_ATTEMPTS = 2
# Worst case: every attempt runs its full timeout, plus the 1 s backoff
# between them. The web's TUTOR_TIMEOUT (web/src/lib/api.ts) sits above.
TUTOR_WORST_CASE_S = TUTOR_ATTEMPTS * TUTOR_CALL_TIMEOUT_S + (TUTOR_ATTEMPTS - 1)

# What the student reads when the answer ran past the cap, or so long it
# timed out, on every attempt. The question was fine, just too big for
# one answer.
TOO_LONG_REPLY = (
    "That's a big question, and my answer ran too long. "
    "Could you ask about one part of it at a time?"
)
# What the student reads when the model answered with nothing usable at
# all (no tool call and no text) on every attempt.
NO_ANSWER_REPLY = (
    "I couldn't put an answer together for that one. "
    "Could you ask it another way?"
)


async def _ask_tutor(
    system_prompt: str,
    prompt: str,
    prompt_id: str,
    session_id: str | None,
    user_id: str | None,
) -> str:
    """One tutor reply.

    A failure the student's question caused ends in a friendly line, not
    an error: an answer that ran past the cap or timed out on every
    attempt (TOO_LONG_REPLY), or one with nothing in it (NO_ANSWER_REPLY).
    With thinking the tool can't be forced, so a plain-text answer is
    taken as the reply (`text_reply_key`), never the thinking. An outage
    (5xx, overloaded, rate limit, a dropped connection) still raises: it
    isn't the student's question, and saying so would be false.
    """
    try:
        data = await call_claude_json(
            system_prompt, prompt, LLMMode.STEP_CHAT,
            tool_schema=FEEDBACK_SCHEMA,
            session_id=session_id, user_id=user_id, model=MODEL_REASON,
            max_tokens=TUTOR_MAX_TOKENS,
            thinking_budget=TUTOR_THINKING_BUDGET,
            max_retries=TUTOR_ATTEMPTS,
            timeout=TUTOR_CALL_TIMEOUT_S,
            transport_retries=0,
            text_reply_key="feedback",
            prompt_ids=(prompt_id,),
        )
    except OutputTruncatedError:
        logger.warning("Tutor reply truncated on every attempt")
        return TOO_LONG_REPLY
    except RuntimeError as e:
        # call_claude_json raises from the LAST attempt's error, so this
        # classifies how the call finally ended.
        if isinstance(e.__cause__, anthropic.APITimeoutError):
            logger.warning("Tutor reply timed out on the last attempt")
            return TOO_LONG_REPLY
        if isinstance(e.__cause__, ValueError):
            logger.warning("Tutor gave no usable answer: %s", e.__cause__)
            return NO_ANSWER_REPLY
        raise
    return str(data.get("feedback", ""))


# ---------------------------------------------------------------------------
# Response types
# ---------------------------------------------------------------------------

@dataclass
class StepChatResult:
    feedback: str


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def step_chat(
    problem: str,
    step: dict[str, str],
    exchanges: list[dict[str, str]],
    student_input: str,
    session_id: str | None = None,
    user_id: str | None = None,
    subject: str = Subject.MATH,
) -> StepChatResult:
    """Answer a student's question about a specific step."""
    history_text = "\n".join(
        f"  {e['role']}: {e['content']}"
        for e in exchanges[-LLM_HISTORY_LIMIT:]
    ) if exchanges else "(no prior conversation)"

    prompt = (
        f"Problem: {problem}\n\n"
        f"Current step: {step['description']}\n\n"
        f"Conversation so far:\n{history_text}\n\n"
        f"Student's question: {student_input}"
    )
    feedback = await _ask_tutor(
        _build_step_chat_prompt(subject), prompt, "tutor_step_chat",
        session_id, user_id,
    )
    return StepChatResult(feedback=feedback)


async def completed_chat(
    problem: str,
    steps: list[dict[str, str]],
    exchanges: list[dict[str, str]],
    student_input: str,
    session_id: str | None = None,
    user_id: str | None = None,
    subject: str = Subject.MATH,
) -> StepChatResult:
    """Answer follow-up questions on a completed problem."""
    steps_text = "\n".join(
        f"  Step {i}: {s['description']}"
        for i, s in enumerate(steps, start=1)
    )
    history_text = "\n".join(
        f"  {e['role']}: {e['content']}"
        for e in exchanges[-LLM_HISTORY_LIMIT:]
    ) if exchanges else "(no prior conversation)"

    prompt = (
        f"Problem: {problem}\n\n"
        f"Solution steps:\n{steps_text}\n\n"
        f"Conversation so far:\n{history_text}\n\n"
        f"Student's question: {student_input}"
    )
    feedback = await _ask_tutor(
        _build_completed_chat_prompt(subject), prompt, "tutor_completed_chat",
        session_id, user_id,
    )
    return StepChatResult(feedback=feedback)


async def check_answer_equivalence(
    problem: str,
    correct_answer: str,
    student_response: str,
    session_id: str | None = None,
    *,
    user_id: str | None = None,
    subject: str = Subject.MATH,
) -> bool:
    """Check if a student's answer is equivalent to the correct answer."""
    user_msg = (
        f"Problem: {problem}\n"
        f"Correct final answer: {correct_answer}\n"
        f"Student's answer: {student_response}"
    )
    try:
        result = await call_claude_json(
            _build_equivalence_prompt(subject), user_msg,
            mode=LLMMode.ANSWER_EQUIVALENCE, tool_schema=ANSWER_EQUIVALENCE_SCHEMA,
            session_id=session_id, user_id=user_id,
            prompt_ids=("tutor_answer_equivalence",),
        )
        return bool(result.get("is_correct", False))
    except (anthropic.APIError, anthropic.APITimeoutError, RuntimeError):
        logger.exception("Answer equivalence check failed")
        return False
