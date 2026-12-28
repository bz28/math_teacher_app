"""LLM call log model — tracks every Claude API call for monitoring."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.database import Base


class LLMCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    # Denormalized at write time from users.school_id so the admin
    # dashboard can filter calls by school without a multi-hop join.
    # Null = "Internal" bucket (founder, test accounts, non-school
    # users). Snapshot semantics: a call keeps its original school_id
    # even if the user is later moved to a different school.
    school_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("schools.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    # The submission this call relates to (Vision extraction, integrity
    # equivalence/agent turns, AI grading). Lets the dashboard pull a
    # full per-submission LLM trace with one indexed query. Null on
    # calls that aren't tied to a submission (admin tools, etc).
    submission_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("submissions.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    # The generation job this call was made in service of (the question
    # call plus its per-problem `decompose` solutions and
    # `generate_distractors` distractors). An EXPLICIT link so admin cost
    # attribution is exact per generation instead of a time-window
    # heuristic that misattributes when two jobs overlap. Rows written
    # before the distractor/answer-equivalence label split carry the
    # legacy `practice_eval` function instead — see LLMMode in
    # api/core/llm_client.py. Null on calls unrelated to a generation job
    # (grading, tutoring, integrity, standalone regenerate). SET NULL on
    # job delete keeps the cost row for aggregate spend.
    generation_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("question_bank_generation_jobs.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    # The system prompt this call sent, content-addressed in
    # `llm_payloads` so ~18KB isn't duplicated per row. NULL means
    # "not recorded" — either a call from before this column existed, or
    # one that genuinely sends no system prompt. It is deliberately NOT
    # backfilled: the text was never captured, so inventing a value would
    # be worse than an honest null, and every surface that reads it says
    # so rather than rendering a blank.
    system_prompt_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("llm_payloads.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    # The tool schema forced on this call — the output contract. Measured
    # at 656 of 962 input tokens on a real grading call, larger than the
    # system prompt, and it is what determines the SHAPE of the answer
    # (the deduction ledger, the score fields). Same NULL semantics.
    tool_schema_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("llm_payloads.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    function: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    # UNCACHED input tokens only — Anthropic reports cache traffic in the
    # two columns below, NOT inside input_tokens. Summing input_tokens
    # alone therefore understates how much context a call actually sent.
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)

    # Prompt-cache traffic, priced differently from ordinary input:
    # a write costs 1.25x base input, a read 0.05x-0.1x depending on the
    # model (see api/core/model_pricing.py). Split out rather than folded into
    # input_tokens so the dashboard can show a real cache HIT RATE —
    # without these two numbers there is no way to tell whether the
    # cache_control we send is doing anything at all.
    # Backfilled to 0 for pre-instrumentation rows: those calls predate
    # the measurement, so 0 reads "we don't know", and their persisted
    # cost_usd is left exactly as it was originally computed.
    cache_read_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0,
    )
    cache_write_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0,
    )

    latency_ms: Mapped[float] = mapped_column(Float, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
    input_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Free-form per-call structured tags. Different functions stamp
    # different keys (posture, tier, selection_reason, student_turn,
    # loop_iter, phase, n_trivial_matches, etc). The dashboard renders
    # whatever's there as labeled chips — no consumer code needs to
    # know all possible keys at once. Column is named call_metadata
    # because `metadata` is reserved on SQLAlchemy's Base class.
    # none_as_null: no metadata is SQL NULL, never the jsonb literal null
    # (jsonb operators such as the retention pass's `-` raise on it).
    call_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True,
    )

    # When this call was de-identified (links cleared, known names
    # replaced): on account deletion, every link to that person; by the
    # daily job once the call is 60 days old, every link to a student, a
    # teacher's own link kept. Null means not yet. See api/core/deidentify.py.
    deidentified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
