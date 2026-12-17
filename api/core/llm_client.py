"""Shared LLM client: singleton, call helpers, circuit breaker, pricing.

All modules that call Claude should use call_claude_json() from here
instead of raw client.messages.create(). This ensures every call gets:
- Circuit breaker (fail-fast after repeated errors)
- Daily cost limit enforcement
- Retry with exponential backoff
- Cost tracking and DB persistence
- Prompt caching on system prompts
- Request timeout (30s)
"""

import asyncio
import functools
import inspect
import json
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, TypeVar

import anthropic
from anthropic.types import ToolChoiceToolParam, ToolParam

from api.config import settings
from api.core.cost_tracker import PlatformStopError, cost_tracker
from api.core.llm_logging import fire_and_forget_persist
from api.core.llm_schemas import ToolSchema
from api.core.model_pricing import cost_usd, price_for_billing
from api.core.prompts import load_prompt, prompt_version

logger = logging.getLogger(__name__)


class OutputTruncatedError(RuntimeError):
    """The model hit `max_tokens` before finishing its tool call.

    A RuntimeError so every caller that already handles a failed call keeps
    working. Not retried at temperature 0 — the same request truncates the
    same way, so a retry only pays for an identical failure; a sampled call
    keeps its retries and raises this once they're spent. Callers that can do
    better (the grader) catch it to tell the teacher why there's no result.
    """


class LLMMode:
    """Labels for LLM call modes used in logging and persistence."""

    DECOMPOSE = "decompose"
    DECOMPOSE_DIAGNOSIS = "decompose_diagnosis"
    STEP_CHAT = "step_chat"
    PRACTICE_GENERATE = "practice_generate"
    # LEGACY — read-only. Never stamp a new call with this. It was one
    # label over two unrelated calls: distractor generation and the
    # tutor's answer-equivalence check, now GENERATE_DISTRACTORS and
    # ANSWER_EQUIVALENCE below. Every LLMCall row written before that
    # split carries this string, so the value stays defined and stays
    # in the readers that aggregate history (admin_generation's
    # _GENERATION_FUNCTIONS, dashboard/src/lib/llm_modes.ts).
    PRACTICE_EVAL = "practice_eval"
    GENERATE_DISTRACTORS = "generate_distractors"
    ANSWER_EQUIVALENCE = "answer_equivalence"
    IMAGE_EXTRACT = "image_extract"
    DIAGNOSE_WORK = "diagnose_work"
    # Used by the TEST HARNESS (tests/harness/eval.py)
    # to label its own grading calls. Unrelated to the deleted
    # solution-quality judge — removing it broke six harness call sites,
    # and CI could not see it because mypy runs over api/ only.
    JUDGE = "judge"
    SUGGEST_UNITS = "suggest_units"
    GENERATE_QUESTIONS = "generate_questions"
    REGENERATE_BANK_ITEM = "regenerate_bank_item"
    BANK_CHAT = "bank_chat"
    INTEGRITY_EXTRACT = "integrity_extract"
    INTEGRITY_AGENT = "integrity_agent"
    INTEGRITY_ANSWER_EQUIVALENCE = "integrity_answer_equivalence"
    INTEGRITY_DIAGNOSE_WRONG = "integrity_diagnose_wrong"
    BANK_EXTRACT = "bank_extract"
    AI_GRADING = "ai_grading"
    CLASSIFY_REQUIRES_DRAWING = "classify_requires_drawing"
    CLASSIFY_METHOD_REQUIREMENTS = "classify_method_requirements"
    GRAPH_CHECKLIST = "graph_checklist"
    DRAWING_CHECK = "drawing_check"
    GRAPH_FEEDBACK = "graph_feedback"
    RETEACH_REASONS = "reteach_reasons"

_client: anthropic.AsyncAnthropic | None = None

MODEL_SONNET = settings.llm_model_sonnet
MODEL_HAIKU = settings.llm_model_haiku
MODEL_CLASSIFY = MODEL_HAIKU
MODEL_REASON = MODEL_SONNET
MODEL_OPUS = settings.llm_model_opus

# Models that always think. They reject `temperature`, a thinking budget and
# a forced tool choice. `call_claude_json` asks them for JSON through
# structured outputs instead of a tool; `call_claude_vision` still uses
# tool_choice "auto" and tells them to answer with the tool.
_ALWAYS_THINKS = {MODEL_OPUS}

# Pricing lives in api/core/model_pricing.py — one table, shared with the
# admin unit-economics simulator so the two can never disagree about what
# a call costs. It is also per-model where Anthropic's rates are per-model:
# the cache-READ multiplier used to be a single constant here, which
# over-charged every cached Opus 5.5 read by 2x.

MAX_RETRIES = 3

# Vision timeout. This is passed to a STREAMING call, where it behaves as
# a stall detector rather than a generation budget: httpx applies the read
# timeout to the gap between chunks, so it fires only when nothing at all
# arrives for this long. Total generation time is deliberately unbounded —
# that is the entire point of the switch. A dense page that needs three
# minutes to transcribe now takes three minutes instead of being thrown
# away at ninety seconds.
#
# Sized against time-to-FIRST-token, not total output: the model has to
# ingest up to ten images before it emits anything, and a stall longer
# than this is a real fault worth surfacing rather than waiting out.
VISION_STREAM_TIMEOUT_S = 120.0

# Extended thinking: minimum budget enforced by the Anthropic API.
MIN_THINKING_BUDGET = 1024

# Safety preamble prepended to every system prompt. Constrains Claude to the
# educational tutoring scope Veradic ships as and refuses jailbreak attempts
# that would produce harmful, political, medical, legal, or explicit content.
# Required for Apple App Store Guideline 4.1 (generative AI content).
SAFETY_PREAMBLE = load_prompt("safety_preamble")


def _with_safety(user_system_prompt: str | None) -> str:
    """Prepend the safety preamble to a task-specific system prompt.

    An empty string / None for `user_system_prompt` is valid — a caller may
    rely on the tool-use schema alone to constrain output. Most vision
    callers do; the work extractor does NOT (see
    `integrity_ai.extract_student_work`), because "transcribe, never solve"
    is a rule about behaviour that no field description can carry.
    """
    if not user_system_prompt:
        return SAFETY_PREAMBLE
    return f"{SAFETY_PREAMBLE}\n\n{user_system_prompt}"


def _with_prompt_versions(
    call_metadata: dict[str, Any] | None, prompt_ids: Sequence[str],
) -> dict[str, Any]:
    """Record which versioned prompts built this call (see api/core/prompts).

    The safety preamble wraps every system prompt, so it's always listed.
    Lives in call_metadata so it's persisted on llm_calls without a schema
    change and stays out of the harness cassette key."""
    return {
        **(call_metadata or {}),
        "prompt_versions": [prompt_version(p) for p in ("safety_preamble", *prompt_ids)],
    }


def _build_thinking_kwargs(
    thinking_budget: int | None,
    max_tokens: int,
    tool_choice: Any,
) -> tuple[dict[str, Any], Any]:
    """Build the `thinking` kwarg and effective tool_choice for a Claude call.

    Extended thinking requires tool_choice to be "auto" (forced tool_use is
    rejected) and max_tokens to exceed the thinking budget so there is room
    for the actual output after the hidden reasoning block.

    Returns a (kwargs_to_merge, effective_tool_choice) pair. When
    `thinking_budget` is None, the kwargs dict is empty and tool_choice is
    passed through unchanged.
    """
    if thinking_budget is None:
        return {}, tool_choice
    if thinking_budget < MIN_THINKING_BUDGET:
        raise ValueError(
            f"thinking_budget must be >= {MIN_THINKING_BUDGET}, got {thinking_budget}"
        )
    if max_tokens <= thinking_budget:
        raise ValueError(
            f"max_tokens ({max_tokens}) must exceed thinking_budget ({thinking_budget})"
        )
    return (
        {"thinking": {"type": "enabled", "budget_tokens": thinking_budget}},
        {"type": "auto"},
    )


def get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=settings.claude_api_key)
    return _client


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------

class CircuitState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitBreaker:
    failure_threshold: int = 5
    cooldown_seconds: float = 30.0
    _failure_count: int = field(default=0, init=False)
    _state: CircuitState = field(default=CircuitState.CLOSED, init=False)
    _last_failure_time: float = field(default=0.0, init=False)

    def record_success(self) -> None:
        self._failure_count = 0
        self._state = CircuitState.CLOSED

    def record_failure(self) -> None:
        self._failure_count += 1
        self._last_failure_time = time.monotonic()
        if self._failure_count >= self.failure_threshold:
            self._state = CircuitState.OPEN
            logger.warning("Circuit breaker OPEN after %d failures", self._failure_count)

    def allow_request(self) -> bool:
        if self._state == CircuitState.CLOSED:
            return True
        elapsed = time.monotonic() - self._last_failure_time
        if elapsed >= self.cooldown_seconds:
            self._state = CircuitState.HALF_OPEN
            return True
        return False

    def reset(self) -> None:
        """Reset to closed state. Used by tests."""
        self._failure_count = 0
        self._state = CircuitState.CLOSED
        self._last_failure_time = 0.0


_circuit = CircuitBreaker()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _calc_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    """Price one call, accounting for prompt-cache traffic.

    Anthropic bills cached input at a different rate from fresh input and
    reports it in SEPARATE usage fields — `input_tokens` covers only the
    uncached remainder. Pricing on `input_tokens` alone (what we did
    before these two args existed) therefore undercharges every cached
    call and makes a cache hit indistinguishable from a short prompt.
    """
    return cost_usd(
        price_for_billing(model),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
    )


def _usage_cache_tokens(usage: Any) -> tuple[int, int]:
    """Pull (cache_read, cache_write) off a response's usage block.

    Both fields are absent/None on responses that touched no cache, and
    on older SDK versions, so every access is defensive — a missing field
    must degrade to "no cache traffic", never raise inside the logging
    path of an otherwise-successful call.
    """
    read = getattr(usage, "cache_read_input_tokens", None)
    write = getattr(usage, "cache_creation_input_tokens", None)
    return (
        read if isinstance(read, int) else 0,
        write if isinstance(write, int) else 0,
    )


def _tool_schema_text(tool_schema: Any) -> str | None:
    """Canonical JSON for a tool schema, for content-addressing.

    `sort_keys` because two structurally identical schemas built in
    different key orders must hash to ONE row — otherwise the payload
    table grows a row per process restart and the dedupe that makes this
    affordable quietly stops working.
    """
    if not tool_schema:
        return None
    try:
        return json.dumps(tool_schema, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return None


async def _log_and_persist(
    model: str,
    mode: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: float,
    session_id: str | None,
    user_id: str | None,
    success: bool = True,
    retry_count: int = 0,
    input_text: str | None = None,
    output_text: str | None = None,
    submission_id: str | None = None,
    generation_job_id: str | None = None,
    call_metadata: dict[str, Any] | None = None,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    system_prompt: str | None = None,
    tool_schema_text: str | None = None,
) -> None:
    """Track cost, log, and persist an LLM call to the database.

    `system_prompt` is the cached half of the prompt — the rubric, the
    guardrails, the spec. It was previously sent and never stored, which
    left the log holding ~4% of what was actually transmitted. It is
    content-addressed into `llm_payloads`, so passing it here costs
    one row per DISTINCT prompt rather than one per call.
    """
    cost = _calc_cost(
        model, input_tokens, output_tokens,
        cache_read_tokens, cache_write_tokens,
    )
    await cost_tracker.add(cost)

    logger.info(
        "LLM call: mode=%s model=%s tokens=%d+%d cache=%dr/%dw cost=$%.4f "
        "latency=%.0fms",
        mode, model, input_tokens, output_tokens,
        cache_read_tokens, cache_write_tokens, cost, latency_ms,
        extra={
            "llm_mode": mode,
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens,
            "cost_usd": round(cost, 6),
            "latency_ms": latency_ms,
            "session_id": session_id,
            "user_id": user_id,
        },
    )

    fire_and_forget_persist(
        model=model,
        function=mode,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        latency_ms=latency_ms,
        cost_usd=round(cost, 6),
        session_id=session_id,
        user_id=user_id,
        success=success,
        retry_count=retry_count,
        input_text=input_text,
        output_text=output_text,
        submission_id=submission_id,
        generation_job_id=generation_job_id,
        call_metadata=call_metadata,
        system_prompt=system_prompt,
        tool_schema_text=tool_schema_text,
    )


def _system_with_cache(
    prompt: str,
) -> list[anthropic.types.TextBlockParam]:
    """Wrap a system prompt with cache_control for Anthropic prompt caching."""
    return [
        {"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}},
    ]


def _with_transcript_cache(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return `messages` with a prompt-cache breakpoint on its last block.

    A multi-turn agent re-sends the ENTIRE transcript on every round trip,
    so without a breakpoint the cost of a conversation is quadratic in its
    length: turn 10 pays full input price for turns 1-9 all over again.
    Marking the tail of the last message caches everything before it, so
    the next turn reads that prefix at the model's cache-read rate and writes
    the delta.

    The breakpoint ROLLS — it sits on whatever the last message is, which
    is what makes each turn's prefix a superset of the one cached last
    turn (that's the prefix match the read needs). Combined with the
    separate breakpoint on the system prompt that's 2 of Anthropic's 4.

    Returns a shallow copy: callers keep the transcript across turns and
    persist it, so mutating their list in place would leak an
    ever-growing pile of stale `cache_control` keys back into storage.

    A prefix shorter than the model's cacheable minimum is silently not
    cached by the API (no error), so this is safe to apply unconditionally
    — short openers simply get no benefit.
    """
    if not messages:
        return messages
    last = messages[-1]
    content = last.get("content")
    if isinstance(content, str) and content:
        # Plain-string content (the kickoff + every student turn) has to
        # become a block list before it can carry cache_control. Guarded
        # on non-empty: promoting "" would synthesize an empty text
        # block, which the API rejects outright — turning a caller's bad
        # input into a different, more confusing error.
        blocks: list[Any] = [{"type": "text", "text": content}]
    elif isinstance(content, list) and content:
        blocks = list(content)
    else:
        # Empty or unrecognized content — nothing to anchor a breakpoint
        # to. Send it through untouched rather than inventing a block.
        return messages

    tail = blocks[-1]
    if not isinstance(tail, dict):
        return messages
    blocks[-1] = {**tail, "cache_control": {"type": "ephemeral"}}
    return [*messages[:-1], {**last, "content": blocks}]


def _strict_json_schema(schema: Any) -> Any:
    """`schema` with `additionalProperties: false` on every object, which
    structured outputs requires. A schema that sets it to anything else is
    left as is, so the API rejects it loudly instead of the contract
    loosening silently. (The SDK's `transform_schema` would do this, but it
    can't take the `["string", "null"]` type unions our schemas use.)"""
    if isinstance(schema, dict):
        out = {k: _strict_json_schema(v) for k, v in schema.items()}
        if out.get("type") == "object":
            out.setdefault("additionalProperties", False)
        return out
    if isinstance(schema, list):
        return [_strict_json_schema(x) for x in schema]
    return schema


def _to_tool_params(schema: ToolSchema) -> tuple[list[ToolParam], ToolChoiceToolParam]:
    """Convert a ToolSchema dict to typed SDK params."""
    tool: ToolParam = {
        "name": schema["name"],
        "input_schema": schema["input_schema"],
        "description": schema.get("description", ""),
    }
    choice: ToolChoiceToolParam = {"type": "tool", "name": schema["name"]}
    return [tool], choice


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# ── Test-harness record/replay hook (off by default) ─────────────────
#
# The autonomous test harness (tests/harness/) needs to exercise real AI
# generation without paying for every rerun. When HARNESS_LLM_MODE is set,
# the three call_claude_* helpers route through a disk-backed cassette so
# responses are recorded once and replayed for free. In production the env
# var is unset, so _get_cassette() returns None after a single dict lookup
# and the call proceeds untouched — zero behavioral or import coupling.

_F = TypeVar("_F", bound=Callable[..., Awaitable[Any]])

# `(content_block_index, text_delta)` — see call_claude_conversation.
TextDeltaCallback = Callable[[int, str], Awaitable[None]]


async def _replay_text(on_text: TextDeltaCallback, blocks: Any) -> None:
    """Feed a replayed conversation response to a streaming caller, one
    delta per recorded text block, so the harness exercises the same
    path a live streamed call does."""
    if not isinstance(blocks, list):
        return
    for i, b in enumerate(blocks):
        if isinstance(b, dict) and b.get("type") == "text":
            await on_text(i, b.get("text") or "")


def _get_cassette() -> Any | None:
    """Return the harness cassette when active, else None. The test
    harness is imported lazily and ONLY when HARNESS_LLM_MODE is set, so
    production never imports tests/."""
    if os.environ.get("HARNESS_LLM_MODE", "off") == "off":
        return None
    from tests.harness.cassette import get_cassette

    return get_cassette()


def _cassetted(default_model: str) -> Callable[[_F], _F]:
    """Decorate a call_claude_* helper with record/replay. A no-op (one
    env check) unless the harness is active; never alters prod behavior."""

    def decorator(fn: _F) -> _F:
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            cassette = _get_cassette()
            if cassette is None:
                return await fn(*args, **kwargs)

            from tests.harness.cassette import (
                MISS,
                CassetteMissError,
                build_identity,
                note_prompt_versions,
                summarize,
            )

            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            args_dict = dict(bound.arguments)
            # A caller can pin a STABLE cassette key via
            # call_metadata["harness_cassette_key"] — used by the vision judge,
            # whose input image (a live-page screenshot) isn't byte-identical
            # across runs, so hashing it would miss on replay. Keying on the
            # card's identity instead makes replay reproducible.
            cm = args_dict.get("call_metadata")
            override = (
                cm.get("harness_cassette_key") if isinstance(cm, dict) else None
            )
            identity = build_identity(args_dict, default_model)
            versions = _with_prompt_versions(cm, args_dict.get("prompt_ids", ()))["prompt_versions"]
            note_prompt_versions(versions)
            if override is not None:
                key = cassette.key(fn.__name__, {"k": str(override)})
            else:
                key = cassette.key(fn.__name__, identity)

            cached = cassette.get(fn.__name__, key)
            # record always re-records (force-refresh); replay/auto reuse.
            if cassette.mode != "record" and cached is not MISS:
                on_text = args_dict.get("on_text")
                if on_text is not None:
                    await _replay_text(on_text, cached)
                return cached
            if cassette.mode == "replay":
                raise CassetteMissError(
                    f"no cassette for {fn.__name__} key={key} in replay mode "
                    f"(model={identity['model']}, mode={identity.get('mode')}). "
                    "Re-run with HARNESS_LLM_MODE=record or auto to record it.",
                )
            result = await fn(*args, **kwargs)
            await cassette.put(
                fn.__name__, key, result, {**summarize(identity), "prompt_versions": versions},
            )
            return result

        return wrapper  # type: ignore[return-value]

    return decorator


@_cassetted(default_model=MODEL_CLASSIFY)
async def call_claude_json(
    system_prompt: str,
    user_message: str,
    mode: str,
    *,
    tool_schema: ToolSchema,
    session_id: str | None = None,
    user_id: str | None = None,
    model: str | None = None,
    max_tokens: int = 512,
    max_retries: int = MAX_RETRIES,
    thinking_budget: int | None = None,
    temperature: float | None = None,
    submission_id: str | None = None,
    generation_job_id: str | None = None,
    call_metadata: dict[str, Any] | None = None,
    prompt_ids: Sequence[str] = (),
    timeout: float = 90.0,
    transport_retries: int | None = None,
    text_reply_key: str | None = None,
) -> dict[str, object]:
    """Call Claude and return a structured JSON dict via tool use.

    All LLM JSON calls across the backend should use this function.
    It provides circuit breaker, cost limiting, retry with exponential
    backoff, prompt caching, timeout, and cost/call logging.

    Uses Anthropic tool use — the API returns properly serialized JSON
    with no parsing issues (no LaTeX backslash escaping, no markdown
    fencing, no manual JSON parsing needed).

    Args:
        system_prompt: The system prompt.
        user_message: The user message text.
        mode: Label for logging/persistence (e.g. "decompose", "converse").
        tool_schema: Anthropic tool definition for structured output.
        session_id: Optional session ID for logging.
        user_id: Optional user ID for logging.
        model: Claude model to use. Defaults to MODEL_CLASSIFY (Haiku).
        max_tokens: Max tokens in response. Defaults to 512.
        max_retries: Number of retry attempts. Defaults to 3.
        thinking_budget: If set, enables extended thinking with this many
            scratchpad tokens. Forces tool_choice to "auto" (required by
            the API). Must be >= 1024 and < max_tokens. Thinking tokens
            are billed as output tokens.
        temperature: If set, pins the sampling temperature (0.0 = greedy /
            reproducible). Extended thinking forces temperature 1.0, so a
            custom temperature requires thinking_budget=None — passing both
            with temperature != 1.0 raises ValueError.
        timeout: Per-request timeout in seconds. Raise it alongside a large
            max_tokens — output streams at roughly 70 tokens/s.
        transport_retries: The SDK's own retries inside each attempt (its
            default is 2). The SDK retries a timeout too, unlogged, so one
            logged attempt can last three timeouts: a long call lowers it
            to bound its time at attempts x (1 + transport_retries) x timeout.
        text_reply_key: For a schema that is one free-text field. With
            thinking on, the tool can't be forced, and the model sometimes
            answers in plain text instead of calling it. When set, such an
            answer is returned as `{text_reply_key: text}` (thinking blocks
            excluded) instead of being retried as unusable.

    A model that always thinks (`_ALWAYS_THINKS`) can't be forced to call a
    tool, so it is asked for the same JSON through structured outputs: the
    tool's input schema becomes the response format, and the answer comes
    back as schema-valid JSON text. It takes neither `temperature` nor
    `thinking_budget` — passing either raises ValueError — and its thinking
    tokens count toward `max_tokens`. With no temperature 0 its truncations
    are retried like any sampled call's, so set `max_retries` to what one
    more truncated answer is worth.

    Raises:
        OutputTruncatedError: the response stopped at max_tokens. Not
            retried at temperature 0 — the same request truncates the
            same way.
    """
    call_metadata = _with_prompt_versions(call_metadata, prompt_ids)
    if not _circuit.allow_request():
        raise PlatformStopError("Circuit breaker is open — Claude API temporarily unavailable")
    await cost_tracker.check_limit()

    use_model = model or MODEL_CLASSIFY
    client = get_client()
    if transport_retries is not None:
        client = client.with_options(max_retries=transport_retries)
    last_error: Exception | None = None
    tools, tool_choice_default = _to_tool_params(tool_schema)
    structured = use_model in _ALWAYS_THINKS
    request_kwargs: dict[str, Any]
    if structured:
        # Raise rather than drop: temperature 0 is a request for a
        # reproducible answer, which this model can't give.
        if temperature is not None or thinking_budget is not None:
            raise ValueError(f"{use_model} takes neither temperature nor thinking_budget")
        request_kwargs = {"output_config": {"format": {
            "type": "json_schema",
            "schema": _strict_json_schema(tool_schema["input_schema"]),
        }}}
    else:
        thinking_kwargs, effective_tool_choice = _build_thinking_kwargs(
            thinking_budget, max_tokens, tool_choice_default
        )
        if temperature is not None:
            # Extended thinking requires temperature 1.0; the API rejects any
            # other value alongside a thinking block. Guard it here so a caller
            # asking for temp-0 reproducibility can't silently get thinking's 1.0.
            if thinking_budget is not None and temperature != 1.0:
                raise ValueError(
                    "extended thinking forces temperature 1.0; pass thinking_budget="
                    "None to use a custom temperature"
                )
            thinking_kwargs["temperature"] = temperature
        request_kwargs = {
            "tools": tools, "tool_choice": effective_tool_choice, **thinking_kwargs,
        }

    for attempt in range(max_retries):
        start = time.monotonic()
        try:
            response = await client.messages.create(
                model=use_model,
                max_tokens=max_tokens,
                system=_system_with_cache(_with_safety(system_prompt)),
                messages=[{"role": "user", "content": user_message}],
                timeout=timeout,
                **request_kwargs,
            )
            latency_ms = round((time.monotonic() - start) * 1000, 2)

            # When forcing tool use, the expected stop_reason is "tool_use".
            # "end_turn" can also occur if the model naturally finishes after
            # invoking the tool, and is how a structured-output answer ends.
            # "max_tokens" means truncation — the JSON is incomplete, and
            # handled below without a retry.
            if structured and response.stop_reason == "end_turn":
                result, resp_text = _extract_json_text(response, tool_schema)
            elif not structured and response.stop_reason in ("tool_use", "end_turn"):
                result, resp_text = _extract_tool_result(
                    response, tool_schema, text_reply_key=text_reply_key,
                )
            elif response.stop_reason == "max_tokens":
                raise OutputTruncatedError(
                    f"Response truncated at max_tokens={max_tokens} "
                    f"({response.usage.output_tokens} output tokens)"
                )
            else:
                expected = "'end_turn'" if structured else "'tool_use' or 'end_turn'"
                raise ValueError(
                    f"Unexpected stop_reason '{response.stop_reason}' "
                    f"(expected {expected}, may be truncated at {max_tokens} tokens)"
                )

            cache_read, cache_write = _usage_cache_tokens(response.usage)
            await _log_and_persist(
                use_model, mode,
                response.usage.input_tokens, response.usage.output_tokens,
                latency_ms, session_id, user_id,
                success=True, retry_count=attempt,
                input_text=user_message, output_text=resp_text,
                submission_id=submission_id,
                generation_job_id=generation_job_id, call_metadata=call_metadata,
                cache_read_tokens=cache_read, cache_write_tokens=cache_write,
                system_prompt=_with_safety(system_prompt),
                tool_schema_text=_tool_schema_text(tools),
            )
            _circuit.record_success()
            return result

        except (anthropic.APITimeoutError, anthropic.APIError) as e:
            latency_ms = round((time.monotonic() - start) * 1000, 2)
            last_error = e
            _circuit.record_failure()
            logger.warning("Claude API error (attempt %d): %s", attempt + 1, e)
            await _log_and_persist(
                use_model, mode, 0, 0, latency_ms, session_id, user_id,
                success=False, retry_count=attempt,
                input_text=user_message, output_text=str(e),
                submission_id=submission_id,
                generation_job_id=generation_job_id, call_metadata=call_metadata,
                system_prompt=_with_safety(system_prompt),
                tool_schema_text=_tool_schema_text(tools),
            )
        except (ValueError, OutputTruncatedError) as e:
            latency_ms = round((time.monotonic() - start) * 1000, 2)
            last_error = e
            logger.warning("Unusable Claude response (attempt %d): %s", attempt + 1, e)
            # The API call succeeded and billed us; only the response was
            # unusable (truncated, or no parseable tool call) — so log its
            # real usage, cache traffic included.
            cache_read, cache_write = _usage_cache_tokens(response.usage)
            await _log_and_persist(
                use_model, mode,
                response.usage.input_tokens, response.usage.output_tokens,
                latency_ms, session_id, user_id,
                success=False, retry_count=attempt,
                input_text=user_message, output_text=str(e),
                submission_id=submission_id,
                generation_job_id=generation_job_id, call_metadata=call_metadata,
                cache_read_tokens=cache_read, cache_write_tokens=cache_write,
                system_prompt=_with_safety(system_prompt),
                tool_schema_text=_tool_schema_text(tools),
            )
            # Billed and logged above; a truncation isn't an API outage, so
            # the circuit breaker is left alone. At temperature 0 the same
            # request truncates the same way, so a retry only pays for an
            # identical failure. A sampled call can come back shorter, so it
            # keeps its retries.
            if isinstance(e, OutputTruncatedError) and temperature == 0:
                raise

        if attempt < max_retries - 1:
            await asyncio.sleep(2**attempt)

    if isinstance(last_error, OutputTruncatedError):
        raise last_error  # callers (the grader) act on the type
    raise RuntimeError(f"Claude JSON call failed after {max_retries} retries: {last_error}") from last_error


def _extract_tool_result(
    response: anthropic.types.Message,
    schema: ToolSchema | None = None,
    *,
    text_reply_key: str | None = None,
) -> tuple[dict[str, object], str]:
    """Extract the tool_use result from a response.

    If a schema is provided, normalize fields whose declared type is "array"
    but came back as a JSON-encoded string. This works around an Anthropic
    tool-use quirk where complex content (e.g. LaTeX with heavy escaping)
    sometimes gets serialized as a string instead of an array.

    Returns (parsed_dict, text_for_logging).
    """
    for block in response.content:
        if block.type == "tool_use":
            result = block.input
            if isinstance(result, dict) and schema is not None:
                result = _normalize_arrays(result, schema)
            return result, json.dumps(result, ensure_ascii=False)
    if text_reply_key is not None:
        # Only "text" blocks: a thinking block is the model's scratchpad
        # and never part of the answer.
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        if text:
            result = {text_reply_key: text}
            return result, json.dumps(result, ensure_ascii=False)
    raise ValueError("No tool_use block in response")


def _extract_json_text(
    response: anthropic.types.Message,
    schema: ToolSchema,
) -> tuple[dict[str, object], str]:
    """Parse a structured-output response: its text is one JSON object
    matching the tool's input schema (thinking blocks are skipped). Text
    that isn't a JSON object raises ValueError, which `call_claude_json`
    treats like a missing tool call — a bad response, retried.

    Returns (parsed_dict, text_for_logging).
    """
    text = "".join(b.text for b in response.content if b.type == "text")
    try:
        result = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Structured output is not valid JSON: {e}") from e
    if not isinstance(result, dict):
        raise ValueError(f"Structured output is a {type(result).__name__}, not an object")
    result = _normalize_arrays(result, schema)
    return result, json.dumps(result, ensure_ascii=False)


# Control chars that are NEVER legitimate inside solution/extraction JSON, so
# their presence after a plain parse is the signature of LaTeX backslashes being
# read as JSON escapes (\frac -> \f formfeed, \rightarrow -> \r CR, \beta -> \b
# backspace, \vec -> \v vtab). \n (newline) and \t (tab) are intentionally
# EXCLUDED — they're legitimately used in descriptions, so we don't treat them
# as corruption on their own.
_CORRUPTION_CHARS = "\f\v\b\r"

# A backslash inside a single-escaped LaTeX array is literal LaTeX — INCLUDING
# the pair in a `\\` matrix line-break, which must become four so json.loads
# yields two. The only structural backslash is `\"` (an embedded quote), so we
# double every backslash that isn't followed by a quote.
_LATEX_BACKSLASH_RE = re.compile(r'\\(?!")')


def _escape_latex_backslashes(value: str) -> str:
    return _LATEX_BACKSLASH_RE.sub(r"\\\\", value)


def _has_corruption(obj: object) -> bool:
    """True if any string in the parsed structure contains a strong-corruption
    control char — the fingerprint of LaTeX mangled by a plain json.loads."""
    if isinstance(obj, str):
        return any(c in obj for c in _CORRUPTION_CHARS)
    if isinstance(obj, list):
        return any(_has_corruption(x) for x in obj)
    if isinstance(obj, dict):
        return any(_has_corruption(v) for v in obj.values())
    return False


def _try_json_list(value: str) -> list[object] | None:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, list) else None


def _normalize_arrays(
    result: dict[str, object],
    schema: ToolSchema,
) -> dict[str, object]:
    """Coerce stringified JSON array fields back into actual arrays.

    Claude's tool use occasionally returns array fields as JSON-encoded strings.
    A plain `json.loads` is correct for properly-escaped JSON (real arrays Claude
    stringified, plain text) — but when the inner LaTeX is single-escaped
    (`\\frac` written as `\frac`), `json.loads` silently decodes `\f/\r/\b/\v`
    into control characters, corrupting the math. So we parse plain first and,
    only when that produces the corruption fingerprint (or fails), re-parse with
    LaTeX backslashes escaped — preserving legit newlines and properly-escaped
    content untouched.

    The fingerprint is `\f\v\b\r` only: those are never legitimate here. `\t`/`\n`
    are intentionally excluded (they're legit tabs/newlines), so a `\t`/`\n`-only
    LaTeX command (`\times`, `\neq`) that's single-escaped *and* co-located with
    nothing from the `\f\v\b\r` family won't trip detection here — those are caught
    by the frontend restore net (math-text.tsx). The common case (any `\frac`/
    `\vec`/etc. present) does trip it and fixes the whole element.

    A field that is still a string after both parses raises ValueError, which
    `call_claude_json` treats as a bad response and retries with a fresh call.
    """
    properties = schema.get("input_schema", {}).get("properties", {})
    for key, prop in properties.items():
        if not isinstance(prop, dict) or prop.get("type") != "array":
            continue
        value = result.get(key)
        if not isinstance(value, str):
            continue

        plain = _try_json_list(value)
        if plain is None or _has_corruption(plain):
            safe = _try_json_list(_escape_latex_backslashes(value))
            if safe is not None and not _has_corruption(safe):
                result[key] = safe
                continue
        if plain is None:
            # Neither parse recovered a list — typically unescaped `"` inside
            # the stringified array (quoted English like **"If $p$, then $q$"**),
            # which no amount of re-escaping can disambiguate. Passing the
            # string through let the call log as a success and then blow up in
            # the caller, outside any retry. Raise so call_claude_json re-asks
            # the model instead.
            logger.warning(
                "Unparseable stringified array in tool field %r: %.300r", key, value,
            )
            raise ValueError(
                f"Tool field {key!r} is declared as an array but came back as "
                f"an unparseable string ({len(value)} chars)"
            )
        result[key] = plain
    return result


def _summarize_last_user_message(
    messages: list[dict[str, Any]],
) -> str | None:
    """Pick the last user-role message and render it as a logged input.

    Agent calls send the full transcript on every iteration; capturing
    everything would balloon the LLM-log table. The last user message
    is the prompt the agent's most recent decision was reacting to —
    that's the high-signal slice. Tool_result blocks are rendered as
    `[tool_result: <text>]` so the dashboard reader can tell the
    difference between a student message and a tool feedback.
    """
    for msg in reversed(messages):
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text":
                    text = block.get("text")
                    if isinstance(text, str):
                        parts.append(text)
                elif btype == "tool_result":
                    raw = block.get("content")
                    if isinstance(raw, str):
                        parts.append(f"[tool_result: {raw}]")
                    elif isinstance(raw, list):
                        sub = " ".join(
                            b.get("text", "") for b in raw
                            if isinstance(b, dict) and b.get("type") == "text"
                        ).strip()
                        if sub:
                            parts.append(f"[tool_result: {sub}]")
            return "\n".join(parts) if parts else None
        return None
    return None


def _serialize_content_blocks(blocks: list[Any]) -> list[dict[str, Any]]:
    """Reduce Anthropic response content blocks to JSON-native dicts.

    `call_claude_conversation` returns these dicts (not the SDK block
    objects) so the record/replay cassette can store + reload them
    losslessly — the SDK's pydantic blocks don't survive the cassette's
    `json.dumps(default=str)` round-trip. The shape mirrors exactly what
    the integrity agent loop reads off each block via getattr:
    `type` / `text` for text blocks, `type` / `id` / `name` / `input`
    for tool_use blocks. Any other block kind (e.g. a thinking block)
    is preserved by `type` alone; the agent loop ignores it.
    """
    out: list[dict[str, Any]] = []
    for b in blocks:
        btype = getattr(b, "type", None)
        if btype == "text":
            out.append({"type": "text", "text": getattr(b, "text", "") or ""})
        elif btype == "tool_use":
            raw_input = getattr(b, "input", {})
            out.append({
                "type": "tool_use",
                "id": getattr(b, "id", "") or "",
                "name": getattr(b, "name", "") or "",
                "input": raw_input if isinstance(raw_input, dict) else {},
            })
        else:
            out.append({"type": btype})
    return out


async def _stream_message(
    client: Any, request: dict[str, Any], on_text: TextDeltaCallback,
) -> Any:
    """`messages.stream` the request, forwarding each text delta, and
    return the final Message — the same one `create` returns."""
    async with client.messages.stream(**request) as stream:
        async for event in stream:
            if (
                event.type == "content_block_delta"
                and event.delta.type == "text_delta"
            ):
                await on_text(event.index, event.delta.text)
        return await stream.get_final_message()


def _stream_failure_is_retryable(e: Exception) -> bool:
    """Whether `create` could succeed where the stream failed. A request
    the API refused as invalid (a 4xx other than 429) fails the same way
    again; anything else — an error event mid-stream (which arrives on
    the 200), overload, 5xx, a broken connection — is what the SDK's
    own retries exist for."""
    if isinstance(e, anthropic.APIStatusError):
        return not (400 <= e.status_code < 500 and e.status_code != 429)
    return True


@_cassetted(default_model=MODEL_REASON)
async def call_claude_conversation(
    system_prompt: str,
    messages: list[dict[str, Any]],
    mode: str,
    *,
    tool_schemas: list[ToolSchema],
    session_id: str | None = None,
    user_id: str | None = None,
    model: str | None = None,
    max_tokens: int = 400,
    temperature: float | None = None,
    submission_id: str | None = None,
    call_metadata: dict[str, Any] | None = None,
    prompt_ids: Sequence[str] = (),
    on_text: TextDeltaCallback | None = None,
) -> list[dict[str, Any]]:
    """Run one conversational turn with multiple tools available and
    `tool_choice="auto"` — the model picks between replying in text,
    calling a tool, or both. Returns the assistant's content blocks as
    JSON-native dicts (text → `{type, text}`, tool_use →
    `{type, id, name, input}`) so the caller can inspect text + tool_use
    and decide how to proceed.

    The dict (not SDK-object) return is what lets the test harness
    record + replay this multi-turn agent at $0: each turn's cassette
    key is a hash of this call's identity (system_prompt + the full
    `messages` transcript + tool_schemas + model + max_tokens +
    temperature), so a branching conversation replays turn-by-turn
    because every turn sends a distinct, growing transcript. See the
    `@_cassetted` decorator + `tests/harness/cassette.py`.

    The transcript is sent with a rolling prompt-cache breakpoint on its
    last block (see `_with_transcript_cache`), so re-sending the whole
    conversation each turn costs a tenth rather than full price. The
    breakpoint is added INSIDE this function, after `@_cassetted` has
    already hashed the incoming args — existing cassettes still replay.

    `temperature` (if set) pins the sampling temperature — 0.0 makes the
    agent's verdict reproducible across runs. This path passes no
    `thinking` kwarg (extended thinking would force temperature 1.0), so
    a custom temperature is always safe here — no guard needed.

    Unlike `call_claude_json`, this helper does NOT force any
    particular tool. Callers handle tool_use blocks themselves and
    loop back with tool_result messages as needed.

    `on_text`, when given, streams the response: it's awaited with
    `(content_block_index, text)` for every text delta as the model
    writes it, so the caller can show words before the call finishes.
    The return value, logging and cost row are the same either way —
    `get_final_message()` hands back the same Message `create` would.
    On a cassette replay it's called once per recorded text block.

    Single attempt. Used by the integrity conversational agent; the
    caller handles retries when tool input validation fails.
    """
    call_metadata = _with_prompt_versions(call_metadata, prompt_ids)
    if not _circuit.allow_request():
        raise RuntimeError(
            "Circuit breaker is open — Claude API temporarily unavailable",
        )
    await cost_tracker.check_limit()

    use_model = model or MODEL_REASON
    client = get_client()
    input_summary = _summarize_last_user_message(messages)

    tools: list[ToolParam] = [
        {
            "name": s["name"],
            "input_schema": s["input_schema"],
            "description": s.get("description", ""),
        }
        for s in tool_schemas
    ]
    temp_kwargs: dict[str, Any] = (
        {} if temperature is None else {"temperature": temperature}
    )

    request: dict[str, Any] = {
        "model": use_model,
        "max_tokens": max_tokens,
        "system": _system_with_cache(_with_safety(system_prompt)),
        "messages": _with_transcript_cache(messages),
        "tools": tools,
        "tool_choice": {"type": "auto"},
        "timeout": 90.0,
        **temp_kwargs,
    }
    start = time.monotonic()
    try:
        if on_text is None:
            response = await client.messages.create(**request)
        else:
            try:
                response = await _stream_message(client, request, on_text)
            except Exception as e:
                if not _stream_failure_is_retryable(e):
                    raise
                # The SDK retries a failed `create` (overloaded, 5xx, a
                # dropped connection) but not a stream that fails after its
                # first byte — an overloaded error mid-stream, a transport
                # drop. Make the same call the unstreamed path makes, with
                # those retries, so streaming never fails a call `create`
                # would have survived. The caller's final result replaces
                # whatever partial text already streamed.
                logger.warning(
                    "streamed %s call failed (%s); retrying unstreamed",
                    mode, type(e).__name__,
                )
                response = await client.messages.create(**request)
        latency_ms = round((time.monotonic() - start) * 1000, 2)

        # Build a compact text summary of the final assistant output
        # (text + tool_use) for logging.
        out_parts: list[str] = []
        for block in response.content:
            if getattr(block, "type", None) == "text":
                out_parts.append(block.text)
            elif getattr(block, "type", None) == "tool_use":
                out_parts.append(f"[tool:{block.name}]")
        cache_read, cache_write = _usage_cache_tokens(response.usage)
        await _log_and_persist(
            use_model, mode,
            response.usage.input_tokens, response.usage.output_tokens,
            latency_ms, session_id, user_id,
            success=True, retry_count=0,
            input_text=input_summary,
            output_text="\n".join(out_parts) or None,
            submission_id=submission_id, call_metadata=call_metadata,
            cache_read_tokens=cache_read, cache_write_tokens=cache_write,
            system_prompt=_with_safety(system_prompt),
            tool_schema_text=_tool_schema_text(tools),
        )
        _circuit.record_success()
        return _serialize_content_blocks(list(response.content))

    except (anthropic.APITimeoutError, anthropic.APIError) as e:
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        _circuit.record_failure()
        await _log_and_persist(
            use_model, mode, 0, 0, latency_ms, session_id, user_id,
            success=False,
            input_text=input_summary, output_text=str(e),
            submission_id=submission_id, call_metadata=call_metadata,
            system_prompt=_with_safety(system_prompt),
            tool_schema_text=_tool_schema_text(tools),
        )
        raise RuntimeError(f"Claude conversation error: {e}") from e


@_cassetted(default_model=MODEL_REASON)
async def call_claude_vision(
    user_content: list[Any],
    mode: str,
    *,
    tool_schema: ToolSchema,
    system_prompt: str | None = None,
    session_id: str | None = None,
    user_id: str | None = None,
    model: str | None = None,
    max_tokens: int = 1024,
    thinking_budget: int | None = None,
    temperature: float | None = None,
    submission_id: str | None = None,
    generation_job_id: str | None = None,
    call_metadata: dict[str, Any] | None = None,
    prompt_ids: Sequence[str] = (),
    transport_retries: int | None = None,
) -> dict[str, object]:
    """Call Claude with image content (Vision) and return structured JSON via tool use.

    Single-attempt (no retry) — the user can retry from the UI.
    Still gets circuit breaker, cost limiting, timeout, and logging.
    `transport_retries` is the SDK's own retries (its default is 2), as
    in call_claude_json: a caller with a time budget sets it to 0.

    If `thinking_budget` is set, extended thinking is enabled for the
    call. This forces tool_choice to "auto" (required by the API). The
    budget must be >= 1024 and < max_tokens; thinking tokens are billed
    as output tokens.

    `temperature` (if set) pins the sampling temperature — 0.0 makes the
    read greedy/reproducible so the same image extracts the same work on
    every run. Mirrors call_claude_json's guard: extended thinking forces
    temperature 1.0, so a custom temperature requires thinking_budget=None.
    """
    call_metadata = _with_prompt_versions(call_metadata, prompt_ids)
    if not _circuit.allow_request():
        raise PlatformStopError("Circuit breaker is open — Claude API temporarily unavailable")
    await cost_tracker.check_limit()

    use_model = model or MODEL_REASON
    client = get_client()
    if transport_retries is not None:
        client = client.with_options(max_retries=transport_retries)
    tools, tool_choice_default = _to_tool_params(tool_schema)
    thinking_kwargs, effective_tool_choice = _build_thinking_kwargs(
        thinking_budget, max_tokens, tool_choice_default
    )
    if use_model in _ALWAYS_THINKS:
        if temperature is not None or thinking_budget is not None:
            raise ValueError(f"{use_model} takes neither temperature nor thinking_budget")
        effective_tool_choice = {"type": "auto"}
        system_prompt = (
            f"{system_prompt}\n\n" if system_prompt else ""
        ) + f"Give your answer by calling the `{tool_schema['name']}` tool."
    if temperature is not None:
        if thinking_budget is not None and temperature != 1.0:
            raise ValueError(
                "extended thinking forces temperature 1.0; pass thinking_budget="
                "None to use a custom temperature"
            )
        thinking_kwargs["temperature"] = temperature

    # Build a readable text summary of the input BEFORE the call, so it's
    # available to log on the FAILURE paths too (binary blocks replaced
    # with a placeholder). Previously this was built only after success,
    # so a failed Vision call logged input_text=None → the admin dashboard
    # showed "(not captured)" for exactly the failures we most need to see.
    input_parts: list[str] = []
    for block in user_content:
        if isinstance(block, dict):
            if block.get("type") == "text":
                input_parts.append(str(block["text"]))
            elif block.get("type") == "image":
                input_parts.append("[image]")
            elif block.get("type") == "document":
                input_parts.append("[document]")
        else:
            input_parts.append(str(block))
    input_summary = "\n".join(input_parts) if input_parts else None

    start = time.monotonic()
    try:
        # Streamed, not `messages.create`. A non-streaming request has to
        # produce its ENTIRE body inside one timeout, and this call's body
        # is large — a dense homework page runs 5-8k output tokens, and
        # latency tracks output volume almost linearly (measured r=0.83
        # over production extractions).
        #
        # That made the old 90s ceiling a coin toss rather than a safety
        # net: p50 57.7s, p95 87.2s. Under three seconds of headroom at
        # p95, on a number that has to cover the worst page a student can
        # hand in. Anthropic's throughput legitimately varies about 2x
        # (observed 42 vs 94 output tok/s); on the slow half the same page
        # needs ~175s and every attempt died. Retries did not help, because
        # a retry re-runs the identical request inside the same slow
        # window — which is why both production failures landed on an
        # identical 271s (3 x 90s, all three timing out).
        #
        # Streaming re-bases the timeout onto time-between-events instead
        # of total generation time, so a slow read arrives slowly rather
        # than being discarded whole. Anthropic's own guidance for long
        # requests, and what the SDK's own timeout docs assume.
        #
        # `get_final_message()` returns the same Message this code already
        # expects — stop_reason, content blocks, usage — so everything
        # downstream (tool extraction, cache accounting, cost logging) is
        # untouched. The only behavioural change is how the bytes arrive.
        async with client.messages.stream(
            model=use_model,
            max_tokens=max_tokens,
            system=_system_with_cache(_with_safety(system_prompt)),
            messages=[{"role": "user", "content": user_content}],
            tools=tools,
            tool_choice=effective_tool_choice,
            timeout=VISION_STREAM_TIMEOUT_S,
            **thinking_kwargs,
        ) as stream:
            response = await stream.get_final_message()
        latency_ms = round((time.monotonic() - start) * 1000, 2)

        # When forcing tool use, expected stop_reason is "tool_use" (or
        # "end_turn" if the model finishes naturally after the tool call).
        if response.stop_reason not in ("tool_use", "end_turn"):
            raise ValueError(
                f"Unexpected stop_reason '{response.stop_reason}' "
                f"(expected 'tool_use' or 'end_turn', may be truncated at {max_tokens} tokens)"
            )
        result, resp_text = _extract_tool_result(response, tool_schema)

        cache_read, cache_write = _usage_cache_tokens(response.usage)
        await _log_and_persist(
            use_model, mode,
            response.usage.input_tokens, response.usage.output_tokens,
            latency_ms, session_id=session_id, user_id=user_id,
            success=True, retry_count=0,
            input_text=input_summary, output_text=resp_text,
            submission_id=submission_id,
            generation_job_id=generation_job_id, call_metadata=call_metadata,
            cache_read_tokens=cache_read, cache_write_tokens=cache_write,
            system_prompt=_with_safety(system_prompt),
            tool_schema_text=_tool_schema_text(tools),
        )
        _circuit.record_success()
        return result

    except (anthropic.APITimeoutError, anthropic.APIError) as e:
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        _circuit.record_failure()
        await _log_and_persist(
            use_model, mode, 0, 0, latency_ms,
            session_id=session_id, user_id=user_id, success=False,
            input_text=input_summary, output_text=str(e),
            submission_id=submission_id,
            generation_job_id=generation_job_id, call_metadata=call_metadata,
            system_prompt=_with_safety(system_prompt),
            tool_schema_text=_tool_schema_text(tools),
        )
        raise RuntimeError(f"Claude Vision API error: {e}") from e
    except ValueError as e:
        # Reached when Anthropic returned HTTP 200 but the response is
        # unusable — truncation (stop_reason=max_tokens), missing tool
        # call, or malformed JSON. The API call DID consume tokens, so
        # persist a success=False row so these failures stay visible
        # in the admin dashboard instead of vanishing silently (which
        # is exactly how we lost sight of the max_tokens issue above).
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        _circuit.record_failure()
        await _log_and_persist(
            use_model, mode, 0, 0, latency_ms,
            session_id=session_id, user_id=user_id, success=False,
            input_text=input_summary, output_text=str(e),
            submission_id=submission_id,
            generation_job_id=generation_job_id, call_metadata=call_metadata,
            system_prompt=_with_safety(system_prompt),
            tool_schema_text=_tool_schema_text(tools),
        )
        raise RuntimeError(f"Failed to parse Claude Vision response: {e}") from e
    except Exception as e:
        # Anything the two handlers above don't name — most importantly a
        # TypeError from an SDK whose signature moved under us. On
        # 2026-09-03 `anthropic` floated to 1.3.0, which dropped the
        # `temperature` kwarg; every extraction raised TypeError, which is
        # not an APIError, so NOTHING was logged. The database showed a
        # submission with zero model calls and zero failures, and the only
        # evidence lived in the platform log stream.
        #
        # Re-raised unchanged, so behaviour is identical — this exists
        # purely to leave a trace. The logging is itself wrapped: failing
        # while recording a failure must not replace the real exception
        # with a confusing one.
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        _circuit.record_failure()
        try:
            await _log_and_persist(
                use_model, mode, 0, 0, latency_ms,
                session_id=session_id, user_id=user_id, success=False,
                input_text=input_summary,
                output_text=f"{type(e).__name__}: {e}",
                submission_id=submission_id,
                generation_job_id=generation_job_id,
                call_metadata=call_metadata,
                system_prompt=_with_safety(system_prompt),
                tool_schema_text=_tool_schema_text(tools),
            )
        except Exception:
            logger.exception("failed to log an unexpected LLM error")
        raise
