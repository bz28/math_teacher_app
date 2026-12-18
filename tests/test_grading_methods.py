"""Grading a question's method tags: the grader checks, code prices.

The Chapter 7 report (197fb723): on "Without solving, determine whether the
system has one, no, or infinitely many solutions", the AI gave 100% to
work that substituted its way to 10 = 10. With the question tagged, the
grader only reports whether the restriction was followed; the class's
setting prices a broken one, the same way for every student.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from api.core.grading_ai import (
    _build_breakdown,
    _build_problem_set_block,
    _build_system_prompt,
    grade_submission_with_ai,
)
from api.core.grading_ai import run_ai_grading_for_submission as _real_run_ai_grading
from api.core.grading_methods import (
    AI_GRADING_METHODS_SCHEMA,
    GRADING_METHOD_CHECKS,
    MethodCosts,
)
from api.core.llm_schemas import AI_GRADING_SCHEMA
from api.database import get_session_factory
from api.models.assignment import Assignment, Submission, SubmissionGrade
from api.models.course import Course
from api.models.question_bank import QuestionBankItem
from tests.test_teacher_review_checkpoint import _seed_hw


def needs_review(entry: dict[str, Any]) -> str | None:
    """The flag the review page raises (web review/_lib): "no" over "unclear"."""
    states = {c.get("followed") for c in entry.get("method_checks") or []}
    return "not_followed" if "no" in states else "unclear" if "unclear" in states else None

NO_SOLVING = {"type": "no_solving", "phrase": "Without solving", "source": "keyword"}
EXACT = {"type": "exact_form", "phrase": "exact value", "source": "keyword"}
COSTS = MethodCosts(ignored_method_cap=50, wrong_form_deduct=25)


def _grade(status: str, percent: float, checks: list[dict[str, Any]] | None, **kw: Any) -> dict[str, Any]:
    g: dict[str, Any] = {
        "problem_position": 1, "score_status": status, "percent": percent, "confidence": 0.9,
        "student_answer": "infinitely many", "reasoning": "r", "student_feedback": "Nice work.",
        "deductions": [] if status == "full" else [{"points_off": 100 - percent, "reason": "slip",
                                                   "step_ref": None, "rule_id": None}],
        **kw,
    }
    if checks is not None:
        g["method_checks"] = checks
    return g


def _breakdown(grade: dict[str, Any], tags: list[dict[str, Any]], *, points: int = 10,
               costs: MethodCosts = COSTS) -> dict[str, Any]:
    (entry,), _ = _build_breakdown([grade], {1: "p1"}, points={"p1": points},
                                   method=({"p1": tags}, costs))
    return entry


def _check(followed: str, tag: str = "no_solving", evidence: str = "Substituted to get 10 = 10.") -> dict[str, Any]:
    return {"tag": tag, "followed": followed, "evidence": evidence}


# ── pricing ──────────────────────────────────────────────────────────


def test_substitution_to_an_identity_is_capped_whatever_the_grader_thought() -> None:
    e = _breakdown(_grade("full", 100, [_check("no")]), [NO_SOLVING])
    assert (e["score_status"], e["percent"]) == ("partial", 50.0)
    (line,) = e["deductions"]
    assert line["source"] == "method_requirement" and line["points_off"] == 50.0
    assert "without solving" in line["reason"] and "10 = 10" in line["reason"]
    assert '("Without solving")' not in line["reason"]  # no echo of the label
    # The student is told why, in their own feedback.
    assert e["feedback"].startswith("Nice work.") and "Without solving" in e["feedback"]
    assert needs_review(e) == "not_followed"


def test_followed_costs_nothing_and_flags_nothing() -> None:
    e = _breakdown(_grade("partial", 80, [_check("yes", evidence="Second equation is -1/2 the first.")]),
                   [NO_SOLVING])
    assert (e["percent"], [d["source"] for d in e["deductions"]]) == (80.0, ["ai_judgment"])
    assert needs_review(e) is None
    assert e["method_checks"] == [{"type": "no_solving", "phrase": "Without solving", "followed": "yes",
                                   "evidence": "Second equation is -1/2 the first."}]


def test_under_the_cap_already_still_shows_the_line_at_zero() -> None:
    e = _breakdown(_grade("partial", 30, [_check("no")]), [NO_SOLVING])
    assert e["percent"] == 30.0
    assert [d["points_off"] for d in e["deductions"] if d["source"] == "method_requirement"] == [0.0]


@pytest.mark.parametrize("checks", [[_check("unclear")], [], None])
def test_unclear_or_unreported_costs_nothing_and_flags_it(checks: list[dict[str, Any]] | None) -> None:
    e = _breakdown(_grade("full", 100, checks), [NO_SOLVING])
    assert (e["score_status"], e["percent"], e["deductions"]) == ("full", 100.0, [])
    assert needs_review(e) == "unclear"


def test_a_blank_problem_has_nothing_to_check() -> None:
    e = _breakdown(_grade("zero", 0, [_check("unclear")], student_answer=None), [NO_SOLVING])
    assert "method_checks" not in e and needs_review(e) is None


def test_wrong_form_deducts_exactly_the_percent_its_line_says() -> None:
    e = _breakdown(_grade("full", 100, [_check("no", "exact_form", "Gave 1.41.")]), [EXACT], points=5)
    # 25% of 5 points is 1.25 points: the amount matches the "25% off" it reads.
    assert e["percent"] == pytest.approx(75.0)
    assert e["deductions"][-1]["points_off"] == pytest.approx(25.0)
    assert "25% off" in e["deductions"][-1]["reason"]


def test_a_cap_is_exactly_the_percent_its_line_says() -> None:
    e = _breakdown(_grade("full", 100, [_check("no")]), [NO_SOLVING], points=3,
                   costs=MethodCosts(ignored_method_cap=75, wrong_form_deduct=25))
    assert e["percent"] == pytest.approx(75.0)


def test_a_teacher_tag_without_wording_reads_cleanly() -> None:
    bare = {"type": "show_prove", "phrase": "", "source": "teacher"}
    assert _build_problem_set_block([{**_P, "method_requirements": [bare]}]).count('- show_prove\n') == 1
    e = _breakdown(_grade("full", 100, [_check("no", "show_prove", "")]), [bare])
    assert '("")' not in e["deductions"][0]["reason"] and '""' not in e["feedback"]


def test_two_broken_tags_each_get_a_line_and_the_cap_applies_once() -> None:
    show = {"type": "show_prove", "phrase": "Justify", "source": "keyword"}
    e = _breakdown(_grade("full", 100, [_check("no"), _check("no", "show_prove", "No reason given.")]),
                   [NO_SOLVING, show])
    assert e["percent"] == 50.0
    assert [d["points_off"] for d in e["deductions"]] == [50.0, 0.0]


def test_cap_and_form_price_the_same_whatever_the_tag_types() -> None:
    show = {"type": "show_prove", "phrase": "Justify", "source": "keyword"}
    for broken in (NO_SOLVING, show):
        e = _breakdown(_grade("full", 100, [_check("no", broken["type"]), _check("no", "exact_form")]),
                       [broken, EXACT], points=4)
        assert e["percent"] == 25.0, broken["type"]
        # Shown in the stored tag order, whatever order they were priced in.
        assert [c["type"] for c in e["method_checks"]] == (
            ["no_solving", "exact_form"] if broken is NO_SOLVING else ["exact_form", "show_prove"]
        )


@pytest.mark.parametrize(("cap", "percent"), [(0, 0.0), (100, 100.0), (75, 75.0)])
def test_the_class_sets_the_cap(cap: int, percent: float) -> None:
    e = _breakdown(_grade("full", 100, [_check("no")]), [NO_SOLVING],
                   costs=MethodCosts(ignored_method_cap=cap, wrong_form_deduct=25))
    assert e["percent"] == percent
    assert e["score_status"] == ("zero" if cap == 0 else "full" if cap == 100 else "partial")


def test_untagged_problems_are_untouched() -> None:
    g = _grade("full", 100, [_check("no")])
    e = _breakdown(g, [])
    assert (e["percent"], e["deductions"], "method_checks" in e) == (100.0, [], False)


# ── the prompt ───────────────────────────────────────────────────────

_P = {"position": 1, "bank_item_id": "p1", "question": "Without solving, decide.", "final_answer": "inf"}


def test_untagged_homework_sends_the_prompt_and_schema_it_always_did() -> None:
    prompt = _build_system_prompt(None, [_P])
    assert GRADING_METHOD_CHECKS not in prompt and "Method requirements" not in prompt


def test_a_tagged_problem_lists_its_tags_and_adds_the_instructions() -> None:
    problems = [{**_P, "method_requirements": [NO_SOLVING]}]
    assert '- no_solving: "Without solving"' in _build_problem_set_block(problems)
    assert GRADING_METHOD_CHECKS in _build_system_prompt(None, problems)


@pytest.mark.parametrize(("tags", "schema"), [([], AI_GRADING_SCHEMA), ([NO_SOLVING], AI_GRADING_METHODS_SCHEMA)])
async def test_the_schema_asks_for_method_checks_only_when_tagged(
    tags: list[dict[str, Any]], schema: dict[str, Any],
) -> None:
    call = AsyncMock(return_value={"grades": []})
    with patch("api.core.grading_ai.call_claude_json", new=call):
        await grade_submission_with_ai({"steps": [], "final_answers": []},
                                       [{**_P, "method_requirements": tags}], None)
    assert call.await_args.kwargs["tool_schema"] is schema
    assert ("grading_method_checks" in call.await_args.kwargs["prompt_ids"]) is bool(tags)


def test_the_methods_schema_requires_a_check_per_grade() -> None:
    item = AI_GRADING_METHODS_SCHEMA["input_schema"]["properties"]["grades"]["items"]
    assert "method_checks" in item["required"]
    assert "method_checks" not in AI_GRADING_SCHEMA["input_schema"]["properties"]["grades"]["items"]["properties"]


# ── a grading run ────────────────────────────────────────────────────

_EXTRACTION: dict[str, Any] = {
    "steps": [{"step_num": 1, "problem_position": 1, "latex": "10 = 10", "plain_english": ""}],
    "final_answers": [{"problem_position": 1, "answer_latex": "infinitely many", "answer_plain": ""}],
    "confidence": 0.9,
}


async def test_a_run_prices_with_the_class_setting_and_freezes_it() -> None:
    world = await _seed_hw()
    sid = world["submission_ids"][0]
    async with get_session_factory()() as s:
        a = (await s.execute(select(Assignment).where(Assignment.id == world["assignment_id"]))).scalar_one()
        course = (await s.execute(select(Course).where(Course.id == a.course_id))).scalar_one()
        course.method_ignored_cap_percent = 40
        pid = uuid.UUID(a.content["problem_ids"][0])
        item = (await s.execute(select(QuestionBankItem).where(QuestionBankItem.id == pid))).scalar_one()
        item.method_requirements = [NO_SOLVING]
        sub = (await s.execute(select(Submission).where(Submission.id == sid))).scalar_one()
        sub.extraction = _EXTRACTION
        sub.extraction_confirmed_at = datetime.now(UTC)
        await s.commit()
    grader = AsyncMock(return_value={"grades": [_grade("full", 100, [_check("no")])]})
    async with get_session_factory()() as s:
        with patch("api.core.grading_ai.grade_submission_with_ai", new=grader):
            await _real_run_ai_grading(sid, _EXTRACTION, s)
        await s.commit()
    assert grader.await_args.args[1][0]["method_requirements"] == [NO_SOLVING]
    async with get_session_factory()() as s:
        grade = (await s.execute(select(SubmissionGrade).where(SubmissionGrade.submission_id == sid))).scalar_one()
    entry = grade.breakdown[0]
    assert entry["percent"] == 40.0 and entry["method_checks"][0]["followed"] == "no"
    assert grade.rubric_snapshot == {"method_costs": {"ignored_method_cap": 40, "wrong_form_deduct": 25}}
    # The AI's call on the review page is the priced one.
    assert grade.ai_breakdown["grades"][0]["percent"] == 40.0


async def test_a_teacher_save_keeps_the_method_line(client: Any) -> None:
    """The review page sends the stored ledger back on every save; a method
    line must pass the grade endpoint's validation and survive it."""
    from tests.conftest import auth_headers

    world = await _seed_hw()
    sid = world["submission_ids"][0]
    async with get_session_factory()() as s:
        a = (await s.execute(select(Assignment).where(Assignment.id == world["assignment_id"]))).scalar_one()
        pid = a.content["problem_ids"][0]
    entry = _breakdown(_grade("full", 100, [_check("no")]), [NO_SOLVING])
    entry["problem_id"] = pid
    r = await client.patch(
        f"/v1/teacher/submissions/{sid}/grade", headers=auth_headers(world["teacher_token"]),
        json={"breakdown": [{k: entry[k] for k in ("problem_id", "score_status", "percent", "feedback",
                                                   "deductions")}]},
    )
    assert r.status_code == 200, r.text
    async with get_session_factory()() as s:
        grade = (await s.execute(select(SubmissionGrade).where(SubmissionGrade.submission_id == sid))).scalar_one()
    (line,) = grade.breakdown[0]["deductions"]
    assert (line["source"], line["method_tag"]) == ("method_requirement", "no_solving")


async def test_a_broken_tag_caps_the_whole_graph_problem_drawing_included() -> None:
    """Ben (Dec 17): the cap is the whole problem's. A perfect drawing
    and written work that broke "without solving" score 50% of ALL the
    problem's points, not 50% of the written part plus the drawing."""
    from api.core.drawing_check import ChecklistItem, ItemResult
    from api.core.graph_grading import GraphPart, ProblemGraphCheck
    from api.core.homework_points import assignment_points

    world = await _seed_hw()
    sid = world["submission_ids"][0]
    async with get_session_factory()() as s:
        a = (await s.execute(select(Assignment).where(Assignment.id == world["assignment_id"]))).scalar_one()
        pid = a.content["problem_ids"][0]
        total = assignment_points(a)[pid]
        item = (await s.execute(select(QuestionBankItem).where(QuestionBankItem.id == uuid.UUID(pid)))).scalar_one()
        item.method_requirements = [NO_SOLVING]
        sub = (await s.execute(select(Submission).where(Submission.id == sid))).scalar_one()
        sub.extraction = _EXTRACTION
        sub.extraction_confirmed_at = datetime.now(UTC)
        await s.commit()
    part = GraphPart(items=[ChecklistItem("Line drawn through both points", 2)], points=total)
    drawn = ProblemGraphCheck("tight", "whole", [ItemResult(1, "yes", "the line")])
    grader = AsyncMock(return_value={"grades": [_grade("full", 100, [_check("no")])]})
    async with get_session_factory()() as s:
        with (
            patch("api.core.grading_ai.grade_submission_with_ai", new=grader),
            patch("api.core.grading_ai._graph_parts", new=AsyncMock(return_value={pid: part})),
            patch("api.core.graph_grading.check_graphs", new=AsyncMock(return_value={pid: drawn})),
            patch("api.core.grading_ai._rewrite_graph_notes", new=AsyncMock()),
        ):
            await _real_run_ai_grading(sid, _EXTRACTION, s)
        await s.commit()
    async with get_session_factory()() as s:
        grade = (await s.execute(select(SubmissionGrade).where(SubmissionGrade.submission_id == sid))).scalar_one()
    entry = next(e for e in grade.breakdown if e["problem_id"] == pid)
    assert entry["percent"] == pytest.approx(50.0)
    assert [d["source"] for d in entry["deductions"]] == ["method_requirement"]
    raw = next(g for g in grade.ai_breakdown["grades"] if g["problem_position"] == 1)
    assert raw["percent"] == pytest.approx(50.0) and raw["method_checks"][0]["followed"] == "no"


# ── no double penalty: the class prices a tag, never the grader ─────


def _tagged(points: float, tag: str | None, reason: str = "x") -> dict[str, Any]:
    return {"points_off": points, "reason": reason, "step_ref": None, "rule_id": None, "method_tag": tag}


def test_a_grader_deduction_citing_a_broken_tag_is_replaced_by_the_class_cost() -> None:
    """The grader docked 25 for the decimal AND reports the form broken:
    code takes its 25 back and applies the class's 25 once (75%, not 50%)."""
    g = _grade("partial", 75, [_check("no", "exact_form", "Gave 1.41.")])
    g["deductions"] = [_tagged(25, "exact_form", "Decimal, not exact")]
    e = _breakdown(g, [EXACT])
    assert e["percent"] == pytest.approx(75.0)
    assert [d["source"] for d in e["deductions"]] == ["method_requirement"]


def test_a_followed_tag_takes_back_a_grader_deduction_citing_it() -> None:
    g = _grade("partial", 60, [_check("yes", evidence="Compared slopes.")])
    g["deductions"] = [_tagged(40, "no_solving", "Should not solve")]
    e = _breakdown(g, [NO_SOLVING])
    assert (e["score_status"], e["percent"], e["deductions"]) == ("full", 100.0, [])


def test_only_the_cited_deduction_comes_back_and_the_cap_then_applies() -> None:
    g = _grade("partial", 50, [_check("no")])
    g["deductions"] = [_tagged(40, "no_solving"), _tagged(10, None, "Sign slip")]
    e = _breakdown(g, [NO_SOLVING])
    # 90 after the take-back, then capped at 50: the slip and the cap, once each.
    assert e["percent"] == pytest.approx(50.0)
    assert sorted(d["source"] for d in e["deductions"]) == ["ai_judgment", "method_requirement"]


def test_a_deduction_citing_a_tag_the_problem_does_not_have_stays() -> None:
    g = _grade("partial", 80, [])
    g["deductions"] = [_tagged(20, "exact_form", "Decimal")]
    e = _breakdown(g, [NO_SOLVING])
    assert e["percent"] == pytest.approx(80.0)


def test_the_methods_schema_makes_every_deduction_say_which_tag_it_is_about() -> None:
    ded = AI_GRADING_METHODS_SCHEMA["input_schema"]["properties"]["grades"]["items"]["properties"]["deductions"]
    assert "method_tag" in ded["items"]["required"]
    tag = ded["items"]["properties"]["method_tag"]
    # A nullable enum as anyOf: the API 400s on an enum inside a type union.
    assert {"type": "null"} in tag["anyOf"]
    assert any(b.get("enum") and b.get("type") == "string" for b in tag["anyOf"])
    plain = AI_GRADING_SCHEMA["input_schema"]["properties"]["grades"]["items"]["properties"]["deductions"]
    assert "method_tag" not in plain["items"]["properties"]


@pytest.mark.parametrize("checks", [[_check("unclear")], None])
def test_unclear_or_missing_never_costs_even_with_a_tagged_grader_deduction(
    checks: list[dict[str, Any]] | None,
) -> None:
    """Unclear (or no answer) never applies the cap or deduction; it only
    flags for review, and the grader's tagged deduction is still taken back."""
    g = _grade("partial", 70, checks)
    g["deductions"] = [_tagged(30, "no_solving")]
    e = _breakdown(g, [NO_SOLVING])
    assert (e["percent"], e["deductions"]) == (100.0, [])
    assert needs_review(e) == "unclear"


# ── A teacher's save keeps the method lines ──


def test_a_teacher_save_keeps_method_deductions_and_checks() -> None:
    """The review page sends the whole breakdown back on every save; a
    method line (even 0 points) and the grader's checks must survive it,
    or the save 422s and the "Method not followed" signal is lost."""
    from api.routes.teacher_assignments import BreakdownEntry, _normalize_breakdown

    check = {"type": "no_solving", "phrase": "without solving", "followed": "no", "evidence": "Solved for x."}
    entry = BreakdownEntry.model_validate({
        "problem_id": "p1", "score_status": "partial", "percent": 50.0, "feedback": None,
        "deductions": [
            {"points_off": 50.0, "reason": "Method not followed — without solving", "step_ref": None,
             "source": "method_requirement", "method_tag": "no_solving"},
        ],
        "method_checks": [check],
    })
    [out] = _normalize_breakdown([entry])
    assert out["deductions"][0]["source"] == "method_requirement"
    assert out["deductions"][0]["method_tag"] == "no_solving"
    assert out["method_checks"] == [check]


def test_a_save_without_method_checks_adds_none() -> None:
    from api.routes.teacher_assignments import BreakdownEntry, _normalize_breakdown

    [out] = _normalize_breakdown([BreakdownEntry(problem_id="p1", score_status="full")])
    assert "method_checks" not in out
