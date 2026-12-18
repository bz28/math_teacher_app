"""A class's grading rubric: the teacher's standing rules for every homework.

A teacher's grading standards — "final answers need units", "write the
axis as y = 1", "label every key point" — hold across a whole class, not
one homework. They live on `Course.rubric` as a list of rules, and every
homework in the course inherits them. A homework's own rubric
(`Assignment.rubric`) adds to them: extra rules (`notes`), common
mistakes, and `skipped_rule_ids` to opt out of a class rule. Where the two
disagree, the homework wins — the grading prompt says so.

The class also holds its credit guidance (`full_credit`, `partial_credit`):
what the AI uses for any mistake no rule covers. Unset = the defaults in
`grading_ai`.

The class also prices its questions' method tags
(api/core/method_requirements.py): `Course.method_ignored_cap_percent`
and `Course.wrong_form_deduct_percent`, set with `MethodCosts`.

`effective_rubric` merges the two into the one dict the grader reads and
`SubmissionGrade.rubric_snapshot` freezes, so a grade always records
exactly which rules it was graded under.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from api.core.constants import MAX_RUBRIC_FIELD_CHARS

MAX_CLASS_RULES = 30
MAX_RULE_CHARS = 300
CREDIT_FIELDS = ("full_credit", "partial_credit")


def new_rule_id() -> str:
    """Short, stable id the grader cites back on a deduction. Opaque on
    purpose: a rule's text can be edited without breaking the grades that
    already cite it."""
    return f"r{uuid.uuid4().hex[:8]}"


class ClassRubricRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Omitted on a new rule — the server assigns one.
    id: str | None = Field(default=None, max_length=40)
    text: str = Field(min_length=1, max_length=MAX_RULE_CHARS)
    # Points off a problem when the rule is broken, in the problem's own
    # points (api/core/homework_points.py), not percent. None = the
    # teacher didn't say; the grader sizes it like a small slip.
    points: int | None = Field(default=None, ge=0, le=100)
    added_at: str | None = None

    @field_validator("text")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("A rule needs some text")
        return v


class ClassRubric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[ClassRubricRule] = Field(default_factory=list, max_length=MAX_CLASS_RULES)
    # The revision the editor last loaded (`rubric_revision`). A write
    # carrying an older one is refused — it would replace rules the
    # editor never saw (added from a review page, another tab, a
    # co-teacher). None skips the check (server-side appends).
    rev: int | None = None

    def to_stored(self, previous: dict[str, Any] | None) -> dict[str, Any]:
        """The value written to `Course.rubric`. Keeps each existing
        rule's id and `added_at`, stamps new ones, and bumps the revision.
        An emptied list is still stored (not None) so its revision
        survives: a stale editor must still be told the rules moved on."""
        known = {
            r.get("id"): r for r in (previous or {}).get("rules") or []
            if isinstance(r, dict)
        }
        now = datetime.now(UTC).isoformat()
        rules: list[dict[str, Any]] = []
        seen: set[str] = set()
        for rule in self.rules:
            # A repeated id (a hand-built request) gets a fresh one, so a
            # cited or skipped id always means exactly one rule.
            prior = known.get(rule.id) if rule.id and rule.id not in seen else None
            if prior and rule.id:
                seen.add(rule.id)
            rules.append({
                "id": rule.id if prior else new_rule_id(),
                "text": rule.text,
                "points": rule.points,
                "added_at": prior.get("added_at") if prior else now,
            })
        return {**credit_guidance(previous), "rules": rules, "rev": rubric_revision(previous) + 1}


class CreditGuidance(BaseModel):
    """The class's full- and partial-credit guidance. Empty or None goes
    back to the default."""

    model_config = ConfigDict(extra="forbid")

    full_credit: str | None = Field(default=None, max_length=MAX_RUBRIC_FIELD_CHARS)
    partial_credit: str | None = Field(default=None, max_length=MAX_RUBRIC_FIELD_CHARS)

    def apply(self, course_rubric: dict[str, Any] | None) -> dict[str, Any]:
        stored = {k: v for k, v in (course_rubric or {}).items() if k not in CREDIT_FIELDS}
        for k in CREDIT_FIELDS:
            v = (getattr(self, k) or "").strip()
            if v:
                stored[k] = v
        return stored


class MethodCosts(BaseModel):
    """What breaking a question's method tag costs, in percent of the
    problem: ignoring a required method caps the problem at
    `ignored_method_cap`; an answer not in the required form loses
    `wrong_form_deduct`."""

    model_config = ConfigDict(extra="forbid")

    ignored_method_cap: int = Field(ge=0, le=100)
    wrong_form_deduct: int = Field(ge=0, le=100)


def credit_guidance(course_rubric: dict[str, Any] | None) -> dict[str, str]:
    """The class's own credit guidance; a field it never set is absent."""
    return {
        k: v for k in CREDIT_FIELDS
        if isinstance(v := (course_rubric or {}).get(k), str) and v
    }


def rubric_revision(course_rubric: dict[str, Any] | None) -> int:
    """How many times the class's rules have been written (0 = never)."""
    rev = (course_rubric or {}).get("rev")
    return rev if isinstance(rev, int) else 0


def class_rules(course_rubric: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The stored rules, tolerating a null rubric."""
    return [
        r for r in (course_rubric or {}).get("rules") or []
        if isinstance(r, dict) and r.get("id") and r.get("text")
    ]


def effective_rubric(
    course_rubric: dict[str, Any] | None,
    assignment_rubric: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """What the grader applies to one homework: the homework's own fields,
    the class's credit guidance, and the class rules it hasn't skipped.

    `rules` carries only what the grader and the drift check need (id,
    text, points). Returns None when there is nothing at all, matching the
    "no rubric" meaning of None everywhere else.
    """
    hw = {**credit_guidance(course_rubric), **(assignment_rubric or {})}
    skipped = set(hw.pop("skipped_rule_ids", None) or [])
    rules = [
        {"id": r["id"], "text": r["text"], "points": r.get("points")}
        for r in class_rules(course_rubric)
        if r["id"] not in skipped
    ]
    if rules:
        hw["rules"] = rules
    return hw or None
