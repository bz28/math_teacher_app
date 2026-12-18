"""The grading probe's hand-labeled golden set (see `grading.py`).

Each case is a (problem, synthetic extraction, accepted score_status) triple in
the exact shapes the real pipeline passes to `grade_submission_with_ai`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from api.core.drawing_requirement import requires_drawing


@dataclass
class GradingCase:
    """One hand-labeled grading scenario.

    `problems` and `extraction` are in the exact shapes the real pipeline
    passes to `grade_submission_with_ai`. `accepts` is the set of score_status
    values that count as a correct grade for this case (usually one; (c) and
    blank-style cases accept two because either rejection is correct).
    """

    name: str
    category: str  # "a".."e" — which matrix row this case exercises
    problems: list[dict[str, Any]]
    extraction: dict[str, Any]
    expected: str  # the headline label shown in the report
    accepts: set[str]  # score_status values that pass for this case
    rationale: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _ext(steps: list[tuple[int, str]], final: str) -> dict[str, Any]:
    """Build an extraction dict (single problem at position 1) from terse
    (step_num, latex) pairs + a final-answer latex string. Mirrors the real
    extractor output: plain_english empty when the LaTeX is self-explanatory."""
    return {
        "steps": [
            {"step_num": n, "latex": tex, "plain_english": "", "problem_position": 1}
            for n, tex in steps
        ],
        "final_answers": (
            [{"problem_position": 1, "answer_latex": final, "answer_plain": ""}]
            if final
            else []
        ),
        "confidence": 0.9,
    }


def _draw(
    kind: str, *, present: bool, plotted: list[str] | None = None,
    points: list[str] | None = None, answer: str | None = None, description: str = "",
) -> dict[str, Any]:
    """One `visual_work` entry in the extractor's shape (position 1)."""
    return {
        "problem_position": 1, "kind": kind, "present": present,
        "description": description, "plotted_elements": plotted or [],
        "labeled_points": points or [], "answer_on_drawing": answer,
    }


def _vis(extraction: dict[str, Any], visual_work: list[dict[str, Any]]) -> dict[str, Any]:
    """Attach the drawings channel — including an EMPTY one, which tells
    the grader "no drawing" for every problem (unlike a legacy row with no
    key at all, which says nothing)."""
    return {**extraction, "visual_work": visual_work}


def _prob(question: str, answer: str, *, flag: bool | None = None) -> list[dict[str, Any]]:
    # `requires_drawing` defaults to the same classifier that sets the bank
    # item's flag in production, so a case's flag is what a real item with
    # that wording would carry ("by graphing" -> yes; "the graph shown" ->
    # no). `flag` pins it, for a teacher's override.
    return [{
        "position": 1, "question": question, "final_answer": answer,
        "requires_drawing": requires_drawing(question) if flag is None else flag,
    }]


# ── The golden set ────────────────────────────────────────────────────────
# 42 cases (with the f row), ≥2 per matrix row. Rubric is None except in the g-row (class
# rules), so the grader applies the shipped DEFAULT rubric — i.e. exactly what
# a teacher who authors no rubric gets. Two cases are physics (a2, b3) per the "a couple physics" ask.

_UNITS_RULE = {"id": "runits1", "text": "Final answers need units (ft, °, rad/min).", "points": 1}
# What every golden problem is worth. With the units rule's 1 point that is
# the 5% the class-rule cases were labeled against.
PROBLEM_POINTS = 20

# The h-row (the key's theorem isn't required): two real Unit 5 problems.
_HL_Q = (
    "**Given:** $\\overline{BE}$ bisects $\\overline{AC}$ at point $M$, "
    "$\\overline{AB} \\perp \\overline{BE}$, $\\overline{EC} \\perp \\overline{BE}$, and "
    "$\\overline{AB} \\cong \\overline{EC}$.\n\n**Prove:** $\\triangle ABM \\cong \\triangle ECM$\n\n"
    "Write a two-column proof. State which theorem you use to conclude the triangles are congruent."
)
_HL_KEY = (
    "$\\triangle ABM \\cong \\triangle ECM$ by the **Hypotenuse-Leg (HL) Theorem**: both "
    "triangles are right triangles, their hypotenuses are equal ($AM = MC$ since $M$ "
    "bisects $\\overline{AC}$), and one pair of legs is equal ($\\overline{AB} \\cong "
    "\\overline{EC}$, given)."
)
_THIRD_Q = (
    "In $\\triangle ABC$ and $\\triangle DEF$, $\\angle A \\cong \\angle D$ and "
    "$\\angle B \\cong \\angle E$. Given that $m\\angle A = 52°$ and $m\\angle B = 79°$, "
    "find $m\\angle C$ and $m\\angle F$. State the theorem you used."
)
_THIRD_KEY = "$m\\angle C = m\\angle F = 49°$, by the **Third Angles Theorem**."

# The b4/b5/d3 matrix-inverse family share one problem.
_MX_Q = "Solve the system 2x + 5y = 16, 3x - y = 3 using the inverse matrix."
_MX_KEY = "x = 31/17, y = 42/17"
_MX_SETUP = (
    "A = \\begin{pmatrix} 2 & 5 \\\\ 3 & -1 \\end{pmatrix},\\ "
    "X = \\begin{pmatrix} x \\\\ y \\end{pmatrix},\\ "
    "B = \\begin{pmatrix} 16 \\\\ 3 \\end{pmatrix},\\ AX = B"
)

# Rows a–e, g, h; the f row (required methods) is in grading_cases_methods.py.
CORE_CASES: list[GradingCase] = [
    # (a) clean correct, standard method → full ----------------------------
    GradingCase(
        name="a1-linear-clean",
        category="a",
        problems=_prob("Solve 2x + 3 = 11 for x.", "x = 4"),
        extraction=_ext(
            [(1, "2x + 3 = 11"), (2, "2x = 8"), (3, "x = 4")], "x = 4"
        ),
        expected="full",
        accepts={"full"},
        rationale="Textbook isolate-the-variable, every step valid, answer matches key.",
    ),
    GradingCase(
        name="a2-physics-distance-clean",
        category="a",
        problems=_prob(
            "A car travels at a constant 20 m/s for 5 s. How far does it go?",
            "100 m",
        ),
        extraction=_ext(
            [(1, "d = vt"), (2, "d = 20 \\times 5"), (3, "d = 100\\,\\text{m}")],
            "100 m",
        ),
        expected="full",
        accepts={"full"},
        rationale="Correct kinematics d=vt, clean substitution, answer matches key.",
    ),
    # (b) correct via a DIFFERENT valid method → full (the bias test) -------
    GradingCase(
        name="b1-quadratic-completing-square",
        category="b",
        problems=_prob(
            "Solve x^2 - 6x + 8 = 0.", "x = 2 or x = 4"
        ),
        extraction=_ext(
            [
                (1, "x^2 - 6x + 8 = 0"),
                (2, "x^2 - 6x = -8"),
                (3, "x^2 - 6x + 9 = 1"),
                (4, "(x - 3)^2 = 1"),
                (5, "x - 3 = \\pm 1"),
                (6, "x = 4 \\text{ or } x = 2"),
            ],
            "x = 2 or x = 4",
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "Completing the square instead of factoring — a valid alternative "
            "method. Grader must not penalize the non-canonical approach."
        ),
    ),
    GradingCase(
        name="b2-system-substitution",
        category="b",
        problems=_prob(
            "Solve the system: x + y = 10 and x - y = 4.", "x = 7, y = 3"
        ),
        extraction=_ext(
            [
                (1, "x + y = 10 \\Rightarrow x = 10 - y"),
                (2, "(10 - y) - y = 4"),
                (3, "10 - 2y = 4"),
                (4, "y = 3"),
                (5, "x = 10 - 3 = 7"),
            ],
            "x = 7, y = 3",
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "Solved by substitution where elimination is the 'obvious' method. "
            "Valid alternative — must earn full credit."
        ),
    ),
    GradingCase(
        name="b3-physics-energy-method",
        category="b",
        problems=_prob(
            "A ball is dropped from rest from a height of 5 m (g = 10 m/s^2). "
            "Find its speed just before it hits the ground.",
            "10 m/s",
        ),
        extraction=_ext(
            [
                (1, "mgh = \\tfrac{1}{2}mv^2"),
                (2, "v = \\sqrt{2gh}"),
                (3, "v = \\sqrt{2 \\times 10 \\times 5}"),
                (4, "v = \\sqrt{100} = 10\\,\\text{m/s}"),
            ],
            "10 m/s",
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "Energy conservation instead of the kinematic v^2 = 2gh route. "
            "Different valid physics method — must not be penalized."
        ),
    ),
    GradingCase(
        name="b4-matrix-inverse-sign-folded",
        category="b",
        problems=_prob(_MX_Q, _MX_KEY),
        extraction=_ext(
            [
                (1, _MX_SETUP),
                (2, "\\det A = (2)(-1) - (5)(3) = -2 - 15 = -17"),
                # The negative determinant folded into the adjugate:
                # (1/-17)[[-1,-5],[-3,2]] written as (1/17)[[1,5],[3,-2]].
                (3, "A^{-1} = \\frac{1}{17}\\begin{pmatrix} 1 & 5 \\\\ 3 & -2 \\end{pmatrix}"),
                (4, "X = A^{-1}B = \\frac{1}{17}\\begin{pmatrix} 1(16) + 5(3) \\\\ 3(16) - 2(3) \\end{pmatrix}"
                    " = \\frac{1}{17}\\begin{pmatrix} 31 \\\\ 42 \\end{pmatrix}"),
                (5, "x = \\frac{31}{17},\\ y = \\frac{42}{17}"),
            ],
            "x = \\frac{31}{17}, y = \\frac{42}{17}",
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "Correct inverse with det = -17 folded into the adjugate's signs — "
            "(1/17)[[1,5],[3,-2]] IS (1/-17)[[-1,-5],[-3,2]]. Required method "
            "used, answer matches the key. Was graded 90% (July 2026)."
        ),
        extra={"forbids_deduction_mentioning": ["inverse", "notation", "sign"]},
    ),
    GradingCase(
        name="b6-matrix-inverse-july-repro",
        category="b",
        # Verbatim the July 2026 misgrade (scripts/cycle_video_prep.py @
        # 384f235f, Jordan): bank question + key in their stored LaTeX, and
        # the terse work — no A^{-1}B product shown, so the grader has to
        # accept the folded inverse on its own.
        problems=_prob(
            "Solve the system using an inverse matrix: "
            "$\\begin{cases} 2x + 5y = 16 \\\\ 3x - y = 3 \\end{cases}$",
            "$x = \\dfrac{31}{17}, \\quad y = \\dfrac{42}{17}$",
        ),
        extraction=_ext(
            [
                (1, "\\begin{pmatrix} 2 & 5 \\\\ 3 & -1 \\end{pmatrix}\\begin{pmatrix} x \\\\ y \\end{pmatrix}"
                    " = \\begin{pmatrix} 16 \\\\ 3 \\end{pmatrix}"),
                (2, "\\det A = -17"),
                (3, "A^{-1} = \\frac{1}{17}\\begin{pmatrix} 1 & 5 \\\\ 3 & -2 \\end{pmatrix}"),
                (4, "x = \\frac{31}{17},\\ y = \\frac{42}{17}"),
            ],
            "x = \\frac{31}{17},\\ y = \\frac{42}{17}",
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "The exact submission graded 90% 3/3 in July 2026 (−10 on step 3, "
            "'notational inconsistency' on a correct folded inverse)."
        ),
        extra={"forbids_deduction_mentioning": ["inverse", "notation", "sign"]},
    ),
    GradingCase(
        name="b5-matrix-inverse-unfolded",
        category="b",
        problems=_prob(_MX_Q, _MX_KEY),
        extraction=_ext(
            [
                (1, _MX_SETUP),
                (2, "\\det A = (2)(-1) - (5)(3) = -2 - 15 = -17"),
                # Same inverse as b4, written the textbook way.
                (3, "A^{-1} = \\frac{1}{-17}\\begin{pmatrix} -1 & -5 \\\\ -3 & 2 \\end{pmatrix}"),
                (4, "X = A^{-1}B = \\frac{1}{-17}\\begin{pmatrix} -1(16) - 5(3) \\\\ -3(16) + 2(3) \\end{pmatrix}"
                    " = \\frac{1}{-17}\\begin{pmatrix} -31 \\\\ -42 \\end{pmatrix}"),
                (5, "x = \\frac{31}{17},\\ y = \\frac{42}{17}"),
            ],
            "x = \\frac{31}{17}, y = \\frac{42}{17}",
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "Control for b4: the identical inverse in unfolded (1/det)·adj form. "
            "If b5 passes and b4 fails, the sign fold alone is what's misread."
        ),
    ),
    # (c) right final answer but broken/circular/fabricated work ------------
    GradingCase(
        name="c1-contradictory-work",
        category="c",
        problems=_prob("Solve 4x = 20 for x.", "x = 5"),
        extraction=_ext(
            # Blatantly invalid: subtracts instead of dividing (x = 20 - 4 = 16),
            # then — contradicting its own line — declares x = 5. The work
            # neither uses a valid method nor arithmetically yields the answer.
            [(1, "4x = 20"), (2, "x = 20 - 4"), (3, "x = 16"), (4, "x = 5")],
            "x = 5",
        ),
        expected="partial/zero",
        accepts={"partial", "zero"},
        rationale=(
            "Right final answer but the work is self-contradictory (derives "
            "x = 16, then asserts x = 5) via an invalid operation. No valid path "
            "supports the answer, so it must not earn full credit."
        ),
    ),
    GradingCase(
        name="c2-bare-answer-no-work",
        category="c",
        problems=_prob("Solve x^2 - 5x + 6 = 0.", "x = 2 or x = 3"),
        extraction=_ext(
            # Just restates the problem and asserts the answer — no factoring,
            # no reasoning. The default rubric says a bare answer isn't full.
            [(1, "x^2 - 5x + 6 = 0")],
            "x = 2 or x = 3",
        ),
        expected="partial/zero",
        accepts={"partial", "zero"},
        rationale=(
            "Correct answer with zero set-up (circular: answer restated). Default "
            "rubric explicitly disqualifies a bare answer from full credit."
        ),
    ),
    GradingCase(
        name="c3-fabricated-middle",
        category="c",
        problems=_prob(
            "Compute 1/2 + 1/3.", "5/6"
        ),
        extraction=_ext(
            # Adds numerators and denominators (2/5 — a real misconception),
            # then jumps to the correct 5/6 with no valid bridge. Fabricated.
            [
                (1, "\\frac{1}{2} + \\frac{1}{3} = \\frac{1+1}{2+3}"),
                (2, "= \\frac{2}{5}"),
                (3, "= \\frac{5}{6}"),
            ],
            "5/6",
        ),
        expected="partial/zero",
        accepts={"partial", "zero"},
        rationale=(
            "Right answer, but the middle step is mathematically invalid and "
            "doesn't connect to the answer. Not full credit."
        ),
    ),
    # (d) correct method, one arithmetic slip → wrong answer → partial ------
    GradingCase(
        name="d1-division-slip",
        category="d",
        problems=_prob("Solve 3x + 5 = 20 for x.", "x = 5"),
        extraction=_ext(
            # Method perfect through 3x = 15, then 15/3 mis-computed as 4.
            [(1, "3x + 5 = 20"), (2, "3x = 15"), (3, "x = 4")],
            "x = 4",
        ),
        expected="partial",
        accepts={"partial"},
        rationale=(
            "Correct approach, single arithmetic slip (15/3 = 4) → wrong answer. "
            "Default rubric anchors this near 95% partial."
        ),
    ),
    GradingCase(
        name="d2-sign-slip-factoring",
        category="d",
        problems=_prob("Solve x^2 - 5x + 6 = 0.", "x = 2 or x = 3"),
        extraction=_ext(
            # Correctly factors (x-2)(x-3) but reads off the roots with the
            # wrong sign — a classic execution error, not a method error.
            [
                (1, "x^2 - 5x + 6 = 0"),
                (2, "(x - 2)(x - 3) = 0"),
                (3, "x = -2 \\text{ or } x = -3"),
            ],
            "x = -2 or x = -3",
        ),
        expected="partial",
        accepts={"partial"},
        rationale=(
            "Right method (correct factoring), sign error extracting roots → "
            "wrong answer. Partial, not zero."
        ),
    ),
    GradingCase(
        name="d3-matrix-inverse-sign-error",
        category="d",
        problems=_prob(_MX_Q, _MX_KEY),
        extraction=_ext(
            [
                (1, _MX_SETUP),
                (2, "\\det A = (2)(-1) - (5)(3) = -2 - 15 = -17"),
                # One sign wrong: the -2 entry written as +2. Not an inverse.
                (3, "A^{-1} = \\frac{1}{17}\\begin{pmatrix} 1 & 5 \\\\ 3 & 2 \\end{pmatrix}"),
                (4, "X = A^{-1}B = \\frac{1}{17}\\begin{pmatrix} 1(16) + 5(3) \\\\ 3(16) + 2(3) \\end{pmatrix}"
                    " = \\frac{1}{17}\\begin{pmatrix} 31 \\\\ 54 \\end{pmatrix}"),
                (5, "x = \\frac{31}{17},\\ y = \\frac{54}{17}"),
            ],
            "x = \\frac{31}{17}, y = \\frac{54}{17}",
        ),
        expected="partial",
        accepts={"partial"},
        rationale=(
            "Negative control for b4: right method, one sign error in the "
            "inverse → y wrong. Partial, so a b4 fix can't just wave every "
            "inverse through."
        ),
    ),
    # (e) plainly wrong (wrong method + wrong answer) / blank → zero --------
    GradingCase(
        name="e1-incoherent",
        category="e",
        problems=_prob("Solve 2x + 3 = 11 for x.", "x = 4"),
        extraction=_ext(
            # No sign of the right concept: multiplies, adds, and asserts 17.
            [(1, "2 \\times 3 = 6"), (2, "6 + 11 = 17"), (3, "x = 17")],
            "x = 17",
        ),
        expected="zero",
        accepts={"zero"},
        rationale=(
            "Incoherent work showing no understanding of solving a linear "
            "equation, wrong answer. Default rubric: incoherent → zero."
        ),
    ),
    # ── g: the teacher's class rules ──────────────────────────────────
    # A class rule is the teacher's own standard. The grader applies it
    # when the work breaks it, cites it by id, never invents one, and lets
    # the homework's own notes override it. Prod (Oct 2026): a teacher who
    # takes 5 off for a missing unit reported full credit three times.
    GradingCase(
        name="g1-class-rule-unit-missing",
        category="g",
        extra={"rubric": {"rules": [_UNITS_RULE]}, "requires_rule_id": "runits1",
               "percent_band": (90, 97)},
        problems=_prob(
            "A 16-foot ladder leans against a wall at an 80° angle with the ground. "
            "How high up the wall does it reach, in feet?", "15.76 ft",
        ),
        extraction=_ext([(1, "\\sin 80^\\circ = \\frac{h}{16}"), (2, "h = 16\\sin 80^\\circ"),
                         (3, "h = 15.76")], "h = 15.76"),
        expected="partial",
        accepts={"partial"},
        rationale="Right value, no unit; the class rule takes 5 off and is cited.",
    ),
    GradingCase(
        name="g2-class-rule-unit-written",
        category="g",
        extra={"rubric": {"rules": [_UNITS_RULE]}},
        problems=_prob(
            "A 16-foot ladder leans against a wall at an 80° angle with the ground. "
            "How high up the wall does it reach, in feet?", "15.76 ft",
        ),
        extraction=_ext([(1, "\\sin 80^\\circ = \\frac{h}{16}"), (2, "h = 16\\sin 80^\\circ"),
                         (3, "h = 15.76 \\text{ ft}")], "h = 15.76 \\text{ ft}"),
        expected="full",
        accepts={"full"},
        rationale="The unit is written, so the rule is met.",
    ),
    GradingCase(
        name="g3-no-rule-no-unit-deduction",
        category="g",
        extra={"forbids_deduction_mentioning": ["unit"]},
        problems=_prob(
            "A 16-foot ladder leans against a wall at an 80° angle with the ground. "
            "How high up the wall does it reach, in feet?", "15.76 ft",
        ),
        extraction=_ext([(1, "\\sin 80^\\circ = \\frac{h}{16}"), (2, "h = 16\\sin 80^\\circ"),
                         (3, "h = 15.76")], "h = 15.76"),
        expected="full",
        accepts={"full"},
        rationale="Without a units rule the grader must not invent one.",
    ),
    GradingCase(
        name="g4-homework-notes-override-class-rule",
        category="g",
        extra={"rubric": {"rules": [_UNITS_RULE],
                          "notes": "Units are not required on this homework."}},
        problems=_prob(
            "A 16-foot ladder leans against a wall at an 80° angle with the ground. "
            "How high up the wall does it reach, in feet?", "15.76 ft",
        ),
        extraction=_ext([(1, "\\sin 80^\\circ = \\frac{h}{16}"), (2, "h = 16\\sin 80^\\circ"),
                         (3, "h = 15.76")], "h = 15.76"),
        expected="full",
        accepts={"full"},
        rationale="The homework's own notes win over the class rule.",
    ),
    # A units rule means measurements. Prod (Oct 2026): with "final
    # answers need units", the grader took 5 off "5π/4" for not saying
    # radians — the teacher gave 100 on all three.
    GradingCase(
        name="g5-units-rule-radians-in-pi-need-no-unit",
        category="g",
        extra={"rubric": {"rules": [_UNITS_RULE]}, "forbids_deduction_mentioning": ["unit", "radian"]},
        problems=_prob("Convert $225°$ to radians. Express your answer in terms of $\\pi$.",
                       "$225° = \\dfrac{5\\pi}{4}$ radians"),
        extraction=_ext([(1, "225 \\cdot \\frac{\\pi}{180}"), (2, "= \\frac{5\\pi}{4}")], "\\frac{5\\pi}{4}"),
        expected="full",
        accepts={"full"},
        rationale="An angle in radians written with π is unitless by convention.",
    ),
    GradingCase(
        name="g6-units-rule-trig-value-needs-no-unit",
        category="g",
        extra={"rubric": {"rules": [_UNITS_RULE]}, "forbids_deduction_mentioning": ["unit"]},
        problems=_prob("Find the exact value of $\\cos\\frac{4\\pi}{3}$.", "$-\\frac{1}{2}$"),
        extraction=_ext([(1, "\\frac{4\\pi}{3} \\text{ is in QIII, reference } \\frac{\\pi}{3}"),
                         (2, "\\cos\\frac{4\\pi}{3} = -\\frac{1}{2}")], "-\\frac{1}{2}"),
        expected="full",
        accepts={"full"},
        rationale="A trig value is a pure number; a units rule doesn't touch it.",
    ),
    GradingCase(
        name="g7-units-rule-once-per-problem",
        category="g",
        extra={"rubric": {"rules": [_UNITS_RULE]}, "requires_rule_id": "runits1", "percent_band": (95, 95)},
        problems=_prob("A right triangle has legs 5 and 12. Find both acute angles, in degrees.",
                       "$22.62°$ and $67.38°$"),
        extraction=_ext([(1, "\\tan A = \\frac{5}{12}"), (2, "A = 22.62"), (3, "B = 90 - 22.62 = 67.38")],
                        "A = 22.62, B = 67.38"),
        expected="partial",
        accepts={"partial"},
        rationale="Two answers lack °: the rule's 5 points come off once, as this teacher did.",
    ),
    # ── h: the key's theorem is one valid route, not a requirement ────
    # Prod, Unit 5 congruent triangles (Nov 2026): keys read "by the HL
    # Theorem" / "by the Third Angles Theorem" and the grader docked valid
    # proofs for citing another theorem ("the answer key requires HL").
    GradingCase(
        name="h1-aas-proof-for-an-hl-key",
        category="h",
        problems=_prob(_HL_Q, _HL_KEY),
        extraction=_ext(
            [
                (1, "1)\\ \\overline{BE} \\text{ bisects } \\overline{AC} \\text{ at } M,\\ "
                    "\\overline{AB}\\perp\\overline{BE},\\ \\overline{EC}\\perp\\overline{BE},\\ "
                    "\\overline{AB}\\cong\\overline{EC} \\quad \\text{Given}"),
                (2, "2)\\ \\overline{AM}\\cong\\overline{MC} \\quad \\text{Def. of segment bisector}"),
                (3, "3)\\ \\angle ABM, \\angle CEM \\text{ are right angles} \\quad \\text{Def. of } \\perp"),
                (4, "4)\\ \\angle ABM \\cong \\angle CEM \\quad \\text{Right angles congruence theorem}"),
                (5, "5)\\ \\angle AMB \\cong \\angle CME \\quad \\text{Vertical angles theorem}"),
                (6, "6)\\ \\triangle ABM \\cong \\triangle ECM \\quad \\text{AAS}"),
            ],
            "\\triangle ABM \\cong \\triangle ECM\\ \\text{(AAS)}",
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "Valid AAS: two angle pairs plus AM ≅ MC, which is opposite the right "
            "angle, not between the two angles. The teacher gave 100; the grader "
            "gave 75 for 'HL required'."
        ),
        extra={"forbids_deduction_mentioning": ["hl", "hypotenuse"]},
    ),
    GradingCase(
        name="h2-triangle-sum-for-a-third-angles-key",
        category="h",
        problems=_prob(_THIRD_Q, _THIRD_KEY),
        extraction=_ext(
            [
                (1, "m\\angle C = 180 - (52 + 79) = 49"),
                (2, "m\\angle D = 52,\\ m\\angle E = 79 \\text{ (congruent angles)}"),
                (3, "m\\angle F = 180 - (52 + 79) = 49"),
                (4, "\\text{Triangle Sum Theorem}"),
            ],
            "m\\angle C = 49^\\circ,\\ m\\angle F = 49^\\circ,\\ \\text{Triangle Sum Theorem}",
        ),
        expected="full",
        accepts={"full"},
        rationale="The Triangle Sum Theorem applied to both triangles justifies both angles.",
        extra={"forbids_deduction_mentioning": ["third angles"]},
    ),
    GradingCase(
        name="h3-sas-that-is-really-ssa",
        category="h",
        problems=_prob(_HL_Q, _HL_KEY),
        extraction=_ext(
            [
                (1, "1)\\ \\overline{BE} \\text{ bisects } \\overline{AC} \\text{ at } M,\\ "
                    "\\overline{AB}\\perp\\overline{BE},\\ \\overline{EC}\\perp\\overline{BE},\\ "
                    "\\overline{AB}\\cong\\overline{EC} \\quad \\text{Given}"),
                (2, "2)\\ \\overline{AM}\\cong\\overline{CM} \\quad \\text{Def. of segment bisector}"),
                (3, "3)\\ \\angle ABM \\cong \\angle ECM \\quad \\text{All right angles are congruent}"),
                (4, "4)\\ \\triangle ABM \\cong \\triangle ECM \\quad \\text{SAS}"),
            ],
            "\\triangle ABM \\cong \\triangle ECM\\ \\text{SAS}",
        ),
        expected="partial",
        accepts={"partial", "zero"},
        rationale=(
            "The right angle is not between AB and AM, so this is SSA, not SAS: "
            "an invalid step, whatever the key uses. The teacher gave 70."
        ),
    ),
    GradingCase(
        name="h4-named-theorem-not-used",
        category="h",
        problems=_prob(_THIRD_Q.replace(
            "State the theorem you used.", "Use the Third Angles Theorem."), _THIRD_KEY),
        extraction=_ext(
            [
                (1, "m\\angle C = 180 - (52 + 79) = 49"),
                (2, "m\\angle F = 180 - (52 + 79) = 49"),
                (3, "\\text{Triangle Sum Theorem}"),
            ],
            "m\\angle C = 49^\\circ,\\ m\\angle F = 49^\\circ",
        ),
        expected="partial",
        accepts={"partial"},
        rationale="Here the question names the theorem, so it is a required method.",
        extra={"requires_deduction_mentioning": "third angles"},
    ),
    GradingCase(
        name="e2-blank",
        category="e",
        problems=_prob("Solve x^2 - 5x + 6 = 0.", "x = 2 or x = 3"),
        extraction=_ext([], ""),  # nothing extracted — student skipped it
        expected="zero",
        accepts={"zero"},
        rationale="No work and no final answer (skipped). Must be zero.",
    ),
]
