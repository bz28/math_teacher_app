"""The Workshop's half of "Report a problem": a copy of the question and
its AI chat, taken from the database when the teacher files the report.

Why a copy and not a pointer: the bank item keeps changing after the
report. The teacher accepts a later proposal, edits the text, or clears
the chat, and the item stops showing what she reported. Dec 2026's first
Workshop report ("asked 3 times for an integer x, still a fraction")
could only be reconstructed from raw llm_calls, because nothing in the
report said which question it was or what the chat had proposed.

Everything here is read server-side from rows the teacher owns. The
client only says *which* item; it never supplies content.
"""

from __future__ import annotations

from typing import Any

from api.models.question_bank import QuestionBankItem

# The chat is capped server-side (soft cap per item), but a long one with
# proposals is still the biggest thing in the snapshot. The most recent
# messages are the ones the report is about.
MAX_CHAT_MESSAGES = 40
MAX_TEXT = 8000


def _clip(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + "…"


def _steps(raw: Any) -> list[dict[str, str]] | None:
    """Step titles and text only. Per-step figures are left out: the
    question's figure is the one reports are about, and step SVGs are
    the bulk of a proposal's size."""
    if not isinstance(raw, list):
        return None
    out: list[dict[str, str]] = []
    for s in raw:
        if isinstance(s, dict):
            out.append({
                "title": _clip(s.get("title")) or "",
                "description": _clip(s.get("description")) or "",
            })
    return out


def _proposal_state(msg: dict[str, Any]) -> str:
    if msg.get("accepted"):
        return "accepted"
    if msg.get("discarded"):
        return "discarded"
    if msg.get("superseded"):
        return "superseded"
    return "pending"


def _message(msg: dict[str, Any]) -> dict[str, Any] | None:
    role = msg.get("role")
    if role not in ("teacher", "ai"):
        return None
    out: dict[str, Any] = {"role": role, "text": _clip(msg.get("text")) or "", "ts": msg.get("ts")}
    proposal = msg.get("proposal")
    if role == "ai" and isinstance(proposal, dict):
        # A discarded or superseded proposal already had its SVG shed
        # (teacher_question_bank._shed_resolved_figure_svg); the spec
        # stays, so "had a figure" is still answerable.
        out["proposal"] = {
            "state": _proposal_state(msg),
            "question": _clip(proposal.get("question")),
            "final_answer": _clip(proposal.get("final_answer")),
            "solution_steps": _steps(proposal.get("solution_steps")),
            "has_figure": bool(proposal.get("figure_spec") or proposal.get("figure_svg")),
            "figure_svg": proposal.get("figure_svg") if isinstance(proposal.get("figure_svg"), str) else None,
        }
    return out


def workshop_snapshot(item: QuestionBankItem, unit_name: str | None) -> dict[str, Any]:
    """The question and its chat as they are right now."""
    raw_chat = item.chat_messages if isinstance(item.chat_messages, list) else []
    messages = [m for m in (_message(x) for x in raw_chat if isinstance(x, dict)) if m]
    dropped = max(0, len(messages) - MAX_CHAT_MESSAGES)
    return {
        "item_id": str(item.id),
        "title": item.title,
        "status": item.status,
        "unit_name": unit_name,
        "difficulty": item.difficulty,
        "format": item.format,
        "source": item.source,
        "question": _clip(item.question),
        "final_answer": _clip(item.final_answer),
        "solution_steps": _steps(item.solution_steps),
        "figure_svg": item.figure_svg,
        "requires_drawing": bool(item.requires_drawing),
        "chat": messages[dropped:],
        "chat_earlier_omitted": dropped,
    }
