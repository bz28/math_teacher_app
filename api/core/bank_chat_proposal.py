"""Turn the workshop chat's raw reply into the proposal the teacher sees.

The chat model returns a reply and a scoped proposal. This checks and
pre-renders the proposal's figures, and when the proposal rewrites the
question, re-solves it with the trusted solver (the chat owns the
question text and figure; the solver owns the answer). What comes back
is everything the reply is then written from.
"""

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from api.core.answer_agreement import answers_agree
from api.core.llm_client import LLMMode
from api.models.course import Course
from api.models.question_bank import QuestionBankItem

logger = logging.getLogger(__name__)

# Why a step diagram goes when the question's diagram does: it was drawn on
# top of a figure the checker rejected, so nothing left vouches for it.
QUESTION_FIGURE_DROPPED = "it was drawn on the question's diagram, which couldn't be drawn"


class TurnDeadline:
    """How long one chat turn has left. The required work (the chat call,
    the solve, the first check of each figure) runs to the turn's hard
    limit; optional work (a second ask, a redraw after the solve) starts
    only with `optional_needs` seconds still left."""

    def __init__(self, seconds: float, *, optional_needs: float) -> None:
        self.ends = time.monotonic() + seconds
        self.optional_needs = optional_needs

    def remaining(self) -> float:
        return max(0.0, self.ends - time.monotonic())

    def allows_optional(self) -> bool:
        return self.remaining() >= self.optional_needs


def _allows_optional(deadline: TurnDeadline | None) -> bool:
    return deadline is None or deadline.allows_optional()


def _drop_step_figures(steps: list[Any] | None) -> dict[int, list[str]]:
    """Take the construction figures off `steps` (in place), because the
    question figure they were drawn on was dropped. Returns why, per 1-based
    step number, for the reply."""
    from api.core.question_bank_generation import _is_construction

    drops: dict[int, list[str]] = {}
    for n, step in enumerate(steps or [], start=1):
        if isinstance(step, dict) and _is_construction(step.get("figure_spec")):
            for key in ("figure_spec", "figure_svg", "figure_facts"):
                step.pop(key, None)
            drops[n] = [QUESTION_FIGURE_DROPPED]
    return drops


@dataclass
class ChatOutcome:
    """One chat reply, processed: its proposal and what came of its figures."""

    reply: str
    proposal: dict[str, Any] | None
    question_text: str
    top_construction: bool = False
    top_issues: list[str] = field(default_factory=list)
    construction_step_drops: dict[int, list[str]] = field(default_factory=dict)
    figure_drop: str | None = None
    step_drops: list[str] = field(default_factory=list)
    resolved: bool = False
    touches_figure: bool = False
    # When a rewrite was re-solved: the answer the chat said its new
    # numbers give, and the answer the solver found for them.
    claimed_answer: str = ""
    solved_answer: str = ""

    @property
    def missed_its_answer(self) -> bool:
        """The rewrite doesn't give the answer the chat wrote it for. None
        from the comparison ("can't tell") is not a miss."""
        return self.resolved and answers_agree(self.claimed_answer, self.solved_answer) is False


async def build_outcome(
    result: dict[str, Any],
    item: QuestionBankItem,
    course: Course,
    *,
    teacher_message: str,
    user_id: uuid.UUID,
    deadline: TurnDeadline | None = None,
) -> ChatOutcome:
    # Local import — keeps the chat module loadable without the
    # geometry render path, but lets us pre-render the proposal's
    # figures here so the preview UI can show them before the teacher
    # clicks Accept. Without pre-rendering, the preview reads
    # figure_svg=None (since the proposal carries raw figure_spec)
    # and the diagram only appears post-accept — confusing UX.
    from api.core.geometry.facts import as_facts
    from api.core.question_bank_generation import (
        _check_figure,
        _figure_drop_reason,
        _is_construction,
        _render_step_figures_with_retry,
        _resolve_figure,
        _resolve_figure_with_retry,
    )

    reply = str(result.get("reply") or "").strip()
    proposal_raw = result.get("proposal")
    claimed_answer = solved_answer = ""
    proposal: dict[str, Any] | None = None
    # Figures the model emitted that didn't survive rendering. Its reply
    # was written before that ("I've added the diagram"), so without a
    # note the teacher reads a promise and sees nothing (prod, 2026-11-01).
    figure_drop: str | None = None
    step_drops: list[str] = []
    # Construction figures: what was asked of the figure and what came of
    # it, so the sentence about it is written here from what was drawn.
    top_construction = False
    top_issues: list[str] = []
    construction_step_drops: dict[int, list[str]] = {}
    top_text = item.question
    # The problem's agreed reading the construction figure was checked
    # against (stored with the figure on accept).
    top_facts: Any = None
    step_facts: Any = None
    # Whether the model's proposal touched a figure (the question's or a
    # step's): then the whole reply is written by code.
    touches_figure = False
    resolved = False
    if isinstance(proposal_raw, dict):
        steps_raw = proposal_raw.get("solution_steps")
        top_spec_raw = proposal_raw.get("figure_spec")
        top_text = proposal_raw.get("question") or item.question
        rewrites_question = bool(proposal_raw.get("question"))
        touches_figure = isinstance(top_spec_raw, dict) or (isinstance(steps_raw, list) and any(
            isinstance(s, dict) and isinstance(s.get("figure_spec"), dict) for s in steps_raw
        ))

        # Top-level question figure: pass through + pre-render so the
        # preview UI shows the diagram alongside the question text. A
        # construction is checked against the problem (and the teacher's
        # request), with one retry on the checker's errors.
        top_construction = _is_construction(top_spec_raw)
        # A problem written from its fact card (source "author"), question
        # unchanged: a new figure is held to that card, never to readings of
        # code's words (which would miss what the student constructs).
        stored = None if rewrites_question else getattr(item, "figure_facts", None)
        author_card = stored if isinstance(stored, dict) and stored.get("source") == "author" else None
        if top_construction:
            # The figure is held to an answer only when that answer is one we
            # trust. A rewrite's answer is the chat's own claim until the
            # solver has checked it (below), and a wrong claim made the
            # figure fail ("the answer makes ∠AEB 130°, but the figure has it
            # at 116°") and spent its one redraw on it: three of the five
            # replies in the prod report (2026-12-06) lost their diagram that
            # way. So a rewrite's figure is checked here without an answer,
            # and against the solver's answer once there is one.
            answer = "" if rewrites_question else str(item.final_answer or "")
            top_figure_spec, top_figure_svg, top_issues, top_facts = await _resolve_figure_with_retry(
                top_spec_raw, top_text, mode=LLMMode.BANK_CHAT, user_id=str(user_id),
                final_answer=answer, request=teacher_message, facts=author_card,
            )
        else:
            top_figure_spec, top_figure_svg = _resolve_figure(top_spec_raw, top_text, facts=author_card)
            if isinstance(top_spec_raw, dict) and top_figure_svg is None:
                figure_drop = f"I couldn't draw the diagram. {_figure_drop_reason(top_spec_raw, top_text)}"

        # Filter to well-formed steps. Required: title (str) +
        # description (str). Optional pass-through: figure_spec when
        # the AI emitted one (dict — rendered by accept_chat_proposal
        # via _render_step_figures). Earlier versions of this filter
        # dropped figure_spec; the chat looked like it was producing
        # diagrams in the reply text but never actually populated the
        # field, so step diagrams silently never appeared.
        cleaned_steps: list[dict[str, Any]] | None = None
        if isinstance(steps_raw, list):
            tmp: list[dict[str, Any]] = []
            for s in steps_raw:
                if not isinstance(s, dict):
                    continue
                if not isinstance(s.get("title"), str) or not isinstance(s.get("description"), str):
                    continue
                step: dict[str, Any] = {
                    "title": s["title"], "description": s["description"],
                }
                if isinstance(s.get("figure_spec"), dict):
                    step["figure_spec"] = s["figure_spec"]
                tmp.append(step)
            # A step figure is checked against the figure the question
            # will have: the proposal's new one, else (question unchanged)
            # the current one.
            step_base = top_figure_spec if top_figure_spec is not None else (
                None if rewrites_question else item.figure_spec
            )
            # ...and against that question's reading: the proposal's, else
            # (question unchanged) the stored one, else it is read once.
            step_facts = top_facts if top_figure_svg else (
                None if rewrites_question else item.figure_facts
            )
            # A rewrite whose new question figure was dropped has nothing
            # for a step's construction to be drawn on.
            question_figure_dropped = rewrites_question and top_construction and not top_figure_svg
            dropped_with_question = _drop_step_figures(tmp) if question_figure_dropped else {}
            # Pre-render any per-step figures so the preview can
            # display them; accept_chat_proposal re-runs the same
            # path to write the final state.
            if tmp:
                cleaned_steps, construction_step_drops, step_facts = await _render_step_figures_with_retry(
                    tmp, question_text=top_text, question_spec=step_base,
                    mode=LLMMode.BANK_CHAT, user_id=str(user_id), facts=step_facts,
                )
                construction_step_drops = {**construction_step_drops, **dropped_with_question}
            # _render_step_figures keeps every (dict) step, in order.
            step_drops = [
                f"I couldn't draw the diagram for step {i}. "
                f"{_figure_drop_reason(raw['figure_spec'], '')}"
                for i, (raw, out) in enumerate(zip(tmp, cleaned_steps or []), start=1)
                if "figure_spec" in raw and "figure_svg" not in out
                and not _is_construction(raw["figure_spec"])
            ]

        proposal = {
            "question": proposal_raw.get("question") if proposal_raw.get("question") else None,
            "solution_steps": cleaned_steps,
            "final_answer": proposal_raw.get("final_answer")
            if proposal_raw.get("final_answer")
            else None,
            "figure_spec": top_figure_spec,
            "figure_svg": top_figure_svg,
        }
        # Drop the proposal entirely if every field is null
        if all(v is None for v in proposal.values()):
            proposal = None
        else:
            if top_figure_svg and top_facts is not None:
                proposal["figure_facts"] = as_facts(top_facts).model_dump()  # type: ignore[union-attr]

    # Deterministic correctness: when the proposal rewrites the QUESTION, the
    # chat's own inline solution can silently disagree with it — it may fudge a
    # value to land a rounder answer, or "verify" against a stale number (we
    # saw exactly this: a tangent–secant rewrite that reported 166° for a
    # problem whose real answer is 178°). Rather than trust the chat to grade
    # itself, re-solve the new question with the SAME decomposition path that
    # first-pass generation uses, and take the solution + final answer from the
    # solver. The chat owns the question text (and figure); the solver owns the
    # answer. If the solver itself fails, we keep the chat's inline solution
    # (no worse than before) rather than block the proposal.
    if proposal and proposal.get("question"):
        from api.core.assignment_generation import generate_solutions
        from api.core.constants import SOLUTION_FAILED_SENTINEL_PREFIX

        try:
            solved = await generate_solutions(
                [{"text": proposal["question"], "figure_spec": proposal["figure_spec"]}],
                subject=course.subject,
                user_id=str(user_id),
            )
        except Exception:
            logger.exception("Workshop re-solve failed; keeping chat's inline solution")
            solved = []
        sol = solved[0] if solved else None
        if sol and not str(sol.get("final_answer") or "").startswith(
            SOLUTION_FAILED_SENTINEL_PREFIX
        ):
            proposal["final_answer"] = str(sol.get("final_answer") or "") or None
            # The answer is the solver's now, so the figure is held to it
            # first: it must not print it, nor contradict it. A figure that
            # does gets its one redraw against this answer, when the turn
            # has time for one (else it is only checked).
            question_figure_dropped = False
            if _is_construction(proposal["figure_spec"]):
                if _allows_optional(deadline):
                    spec, svg, issues, _ = await _resolve_figure_with_retry(
                        proposal["figure_spec"], proposal["question"], mode=LLMMode.BANK_CHAT,
                        user_id=str(user_id), final_answer=proposal["final_answer"] or "",
                        request=teacher_message, facts=proposal.get("figure_facts"),
                    )
                else:
                    logger.warning("Workshop turn short on time; checking the figure without a redraw")
                    spec, svg, issues = _check_figure(
                        proposal["figure_spec"], proposal["question"],
                        final_answer=proposal["final_answer"] or "", request=teacher_message,
                        facts=proposal.get("figure_facts"),
                    )
                proposal["figure_spec"], proposal["figure_svg"] = spec, svg
                if not svg:
                    proposal.pop("figure_facts", None)
                    question_figure_dropped = True
                top_issues = issues
            # Then the solver's steps, drawn on the question figure as it
            # now stands; with that figure gone, their constructions go too.
            steps = sol.get("steps")
            resolved_step_drops: dict[int, list[str]] = {}
            if isinstance(steps, list) and steps:
                steps = [dict(s) if isinstance(s, dict) else s for s in steps]
                dropped_with_question = _drop_step_figures(steps) if question_figure_dropped else {}
                proposal["solution_steps"], resolved_step_drops, _ = await _render_step_figures_with_retry(
                    steps, question_text=proposal["question"], question_spec=proposal["figure_spec"],
                    mode=LLMMode.BANK_CHAT, user_id=str(user_id), facts=proposal.get("figure_facts"),
                )
                resolved_step_drops = {**resolved_step_drops, **dropped_with_question}
            else:
                proposal["solution_steps"] = None
            # Replace (not append) the chat's prose: its narrative may assert a
            # specific answer it computed free-hand, which can disagree with the
            # solver's verified one (we saw the reply claim 118° while the
            # solver returned the correct 178°). A contradictory reply next to
            # the preview reads as broken. State only what we can stand behind.
            reply = (
                "I've rewritten the problem. To make sure the rewrite is "
                "correct, the solution steps and final answer below were "
                "re-derived independently rather than written by hand."
            )
            resolved = True
            claimed_answer = str(proposal_raw.get("final_answer") or "") if isinstance(proposal_raw, dict) else ""
            solved_answer = proposal["final_answer"] or ""
            step_drops = []  # the chat's steps (and their figures) were replaced
            construction_step_drops = resolved_step_drops

    if proposal and proposal.get("question") and not resolved and _is_construction(proposal.get("figure_spec")):
        # The rewrite couldn't be re-solved, so the answer shown is the
        # chat's own. Its figure was checked without one (above): it must
        # still not print the answer shown with it.
        spec, svg, issues = _check_figure(
            proposal["figure_spec"], proposal["question"], final_answer=proposal.get("final_answer") or "",
            request=teacher_message, facts=proposal.get("figure_facts"),
        )
        proposal["figure_spec"], proposal["figure_svg"] = spec, svg
        if not svg:
            proposal.pop("figure_facts", None)
            # Its steps were drawn on it (above): they go with it.
            construction_step_drops = {
                **construction_step_drops, **_drop_step_figures(proposal.get("solution_steps")),
            }
        top_issues = issues

    return ChatOutcome(
        reply=reply,
        proposal=proposal,
        question_text=top_text,
        top_construction=top_construction,
        top_issues=top_issues,
        construction_step_drops=construction_step_drops,
        figure_drop=figure_drop,
        step_drops=step_drops,
        resolved=resolved,
        touches_figure=touches_figure,
        claimed_answer=claimed_answer,
        solved_answer=solved_answer,
    )
