"""Grading a question's method tags: the grader checks, code prices.

A tagged problem (api/core/method_requirements.py) lists its tags under
THE ASSIGNMENT. The grader reports, per tag, whether the work followed it
(`method_checks`: yes / no / unclear, with the step that decides it) and
grades the mathematics WITHOUT pricing the tag itself. This module then
prices each broken tag deterministically, from the class's settings
(`Course.method_ignored_cap_percent`, `Course.wrong_form_deduct_percent`):

- a broken `no_solving`, `required_method` or `show_prove` CAPS the problem
  at the class's percent;
- a broken `exact_form` DEDUCTS the class's percent, after any cap, so two
  broken tags price the same whatever their types.

On a graph problem graded in two parts (`graph_grading`), the price is
applied to the WHOLE problem once the two parts are combined: a cap of 50%
caps the problem at 50% of all its points, drawing included (Ben, Dec 17).

Each broken tag is its own deduction line (`source: "method_requirement"`,
its reason quoting the grader's evidence), shown even when it costs 0
because the score was already under the cap. `unclear`, or a tag the
grader didn't report, costs nothing and flags the problem for the
teacher; so does nothing at all on a blank problem. Nothing blocks
approval: the teacher decides.

Homework with no tagged problem sends the grader exactly the prompt and
schema it always did (the fragment and the `method_checks` field are added
only when a problem is tagged), so untagged grading is unchanged, #1125's
general restriction wording included.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from api.core.llm_schemas import AI_GRADING_SCHEMA, ToolSchema
from api.core.method_requirements import TAG_TYPES
from api.core.prompts import load_prompt

GRADING_METHOD_CHECKS = load_prompt("grading_method_checks")
SOURCE = "method_requirement"
_IGNORED_METHOD = ("no_solving", "required_method", "show_prove")
_LABEL = {
    "no_solving": "without solving",
    "required_method": "required method",
    "exact_form": "required form",
    "show_prove": "show or prove",
}
FOLLOWED = ("yes", "no", "unclear")


def _with_method_checks(schema: ToolSchema) -> ToolSchema:
    out = copy.deepcopy(schema)
    item = out["input_schema"]["properties"]["grades"]["items"]
    item["properties"]["method_checks"] = {
        "type": "array",
        "description": (
            "One entry per method requirement listed under this problem (none when "
            "it lists none): did the student's work follow it?"
        ),
        "items": {
            "type": "object",
            "properties": {
                "tag": {"type": "string", "enum": list(TAG_TYPES)},
                "followed": {"type": "string", "enum": list(FOLLOWED)},
                "evidence": {
                    "type": "string",
                    "description": "One short sentence naming the student's step that decides it.",
                },
            },
            "required": ["tag", "followed", "evidence"],
            "additionalProperties": False,
        },
    }
    item["required"] = [*item["required"], "method_checks"]
    # A deduction cites the listed requirement it is about, so code can
    # take it back: the class setting prices the requirement, never the
    # grader (`strip_tagged_deductions`).
    ded = item["properties"]["deductions"]["items"]
    # anyOf, not a ["string", "null"] type with a null in the enum: the
    # API rejects enum values that don't match a type union (prod 400s,
    # Dec 18), so the null branch is its own schema.
    ded["properties"]["method_tag"] = {
        "anyOf": [{"type": "string", "enum": list(TAG_TYPES)}, {"type": "null"}],
        "description": (
            "The listed method requirement this deduction is about, else null. Don't deduct for a "
            "listed requirement; if a deduction is about one anyway, name it here."
        ),
    }
    ded["required"] = [*ded["required"], "method_tag"]
    return out


# The grading schema for homework with a tagged problem.
AI_GRADING_METHODS_SCHEMA = _with_method_checks(AI_GRADING_SCHEMA)


def strip_tagged_deductions(grade: dict[str, Any], tags: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Take back, in place, every grader deduction that cites one of the
    problem's tags, restoring its points to the grade, and return them.

    The structural guard against a double penalty: the grader is told not
    to price a listed requirement, and any deduction it makes on one anyway
    must cite it (`method_tag`, required by AI_GRADING_METHODS_SCHEMA). Code
    removes those before applying the class's own cost, so for a broken tag
    the class cost REPLACES the grader's, never adds to it. Residual risk:
    a deduction about the requirement that cites no tag is not recognized;
    the prompt forbids it, and no Chapter 7 replay paper showed one.
    """
    kinds = {t["type"] for t in tags}
    cited = [
        d for d in grade.get("deductions") or []
        if isinstance(d, dict) and d.get("method_tag") in kinds
    ]
    if not cited:
        return []
    back = sum(
        float(d["points_off"]) for d in cited
        if isinstance(d.get("points_off"), (int, float)) and not isinstance(d.get("points_off"), bool)
    )
    status = grade.get("score_status")
    percent = 100.0 if status == "full" else 0.0 if status == "zero" else float(grade.get("percent") or 0)
    percent = max(0.0, min(100.0, percent + back))
    grade["deductions"] = [d for d in grade.get("deductions") or [] if d not in cited]
    grade["percent"] = percent
    grade["score_status"] = "full" if percent >= 100 else "zero" if percent <= 0 else "partial"
    return cited


def is_tagged(problems: list[dict[str, Any]]) -> bool:
    return any(p.get("method_requirements") for p in problems)


def problem_lines(problem: dict[str, Any]) -> list[str]:
    """The problem's tags, under its answer key in THE ASSIGNMENT."""
    tags = problem.get("method_requirements") or []
    if not tags:
        return []
    return [
        "Method requirements (report each in method_checks; don't deduct for them):",
        *(f'- {t["type"]}' + (f': "{t["phrase"]}"' if t.get("phrase") else "") for t in tags),
    ]


@dataclass(frozen=True)
class MethodCosts:
    """The class's prices, in percent of the problem."""

    ignored_method_cap: int
    wrong_form_deduct: int


def _quoted(phrase: str, label: str) -> str:
    """The question's own words, quoted; nothing when there are none (a tag
    a teacher added) or they only repeat the label ("Without solving")."""
    return f' ("{phrase}")' if phrase and phrase.lower() != label else ""


def _reported(grade: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for c in (grade or {}).get("method_checks") or []:
        if isinstance(c, dict) and c.get("tag") in TAG_TYPES and c["tag"] not in out:
            followed = c.get("followed") if c.get("followed") in FOLLOWED else "unclear"
            out[c["tag"]] = {"followed": followed, "evidence": str(c.get("evidence") or "").strip()}
    return out


def apply_method_checks(
    entry: dict[str, Any], grade: dict[str, Any] | None,
    tags: list[dict[str, Any]], costs: MethodCosts, points: int,
) -> None:
    """Price the problem's broken tags into its breakdown entry, in place.

    Runs after the grade is sized in points (`_charge_in_points`). Sets
    `entry["method_checks"]`: each tag with what the grader reported
    (a missing report is `unclear`). A blank problem (zero, no answer)
    has nothing to check and keeps no checks.
    """
    if not tags:
        return
    if grade is None or (entry["score_status"] == "zero" and not entry.get("student_answer")):
        return
    reported = _reported(grade)
    checks = []
    total = points if points > 0 else 100
    earned = entry["percent"] * total / 100
    notes: list[str] = []
    # Caps before the form deduction, so two broken tags price the same
    # whatever their types: capped, then the form's percent off on top.
    for t in sorted(tags, key=lambda t: t["type"] == "exact_form"):
        check = {"type": t["type"], "phrase": t.get("phrase") or "",
                 **reported.get(t["type"], {"followed": "unclear", "evidence": ""})}
        checks.append(check)
        if check["followed"] != "no":
            continue
        if t["type"] in _IGNORED_METHOD:
            off = max(0.0, earned - costs.ignored_method_cap * total / 100)
            how = f"capped at {costs.ignored_method_cap}%"
        else:
            off = min(earned, costs.wrong_form_deduct * total / 100)
            how = f"{costs.wrong_form_deduct}% off"
        earned -= off
        evidence = f": {check['evidence']}" if check["evidence"] else ""
        label = _LABEL[t["type"]]
        entry["deductions"].append({
            "points_off": off * 100 / total,
            "reason": f"Method not followed — {label}{_quoted(check['phrase'], label)}, {how}{evidence}",
            "step_ref": None, "rule_id": None, "source": SOURCE, "method_tag": t["type"],
        })
        asks = f'says "{check["phrase"]}"' if check["phrase"] else f"asks for {_LABEL[t['type']]}"
        notes.append(f"The question {asks}, and your work didn't follow it ({how}).")
    entry["method_checks"] = sorted(checks, key=lambda c: TAG_TYPES.index(c["type"]))
    if notes:
        entry["percent"] = earned * 100 / total
        entry["score_status"] = "full" if earned >= total else "zero" if earned <= 0 else "partial"
        entry["feedback"] = " ".join([*(f for f in [entry.get("feedback")] if f), *notes])

