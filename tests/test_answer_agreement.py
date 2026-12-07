"""answers_agree: does a claimed answer agree with the solver's?"""

import pytest

from api.core.answer_agreement import answers_agree


@pytest.mark.parametrize(("claimed", "solved", "want"), [
    # The prod report (2026-12-06): claimed whole numbers, real fractions.
    (r"$x = 15, \quad m\angle AEB = 107°, \quad m\angle CED = 107°$",
     r"$x = \dfrac{89}{6}, \quad m\angle AEB \approx 103.6°$", False),
    (r"$x = 13, \quad m\angle AEB = 124°$", r"$x = \frac{170}{13} \approx 13.08$", False),
    (r"$166°$", r"$178°$", False),
    (r"$x = -3$", r"$x = 3$", False),
    # A decimal stands for what rounds to it; a rounded integer doesn't.
    (r"x \approx 14.83", r"x = 89/6", True),
    (r"x = 15", r"x = 89/6", False),
    (r"x = 1185/11", r"x \approx 107.7", True),
    # Degrees, thousands, angle names, and a solver that says more.
    (r"$x = 15$, $m\angle AEB = 107^\circ$", r"$x = 15,\ m\angle AEB = 107^{\circ},\ m\angle CED = 107^\circ$", True),
    (r"$m\angle 1 = 40°$", r"$\angle 1 = 40^\circ$", True),
    (r"$1,200$ square units", r"$1200$", True),
    # Can't tell: radicals, pi, exponents, or no number at all.
    (r"$\sqrt{130}$", r"$\sqrt{130}$", None),
    (r"$x = 3\sqrt{2}$", r"$x \approx 4.24$", None),
    (r"$\frac{3\pi}{2}$", r"$4.71$", None),
    (r"$y = x^2 + 1$", r"$y = x^2 + 1$", None),
    ("No solution", r"$x = 4$", None),
    ("", r"$x = 4$", None),
])
def test_answers_agree(claimed: str, solved: str, want: bool | None) -> None:
    assert answers_agree(claimed, solved) is want


@pytest.mark.parametrize(("claimed", "solved", "want"), [
    # Review round 1 (PR #1112): signs outside a fraction.
    (r"$x = -\frac{7}{2}$", r"$x = -3.5$", True),
    (r"$-\tfrac{3}{4}$", r"$-0.75$", True),
    (r"$\frac{-7}{2}$", r"$-\frac{7}{2}$", True),
    (r"$-\frac{1}{2}$", r"$\frac{1}{2}$", False),
    # Mixed numbers and thousands separators.
    (r"$x = 14\frac{5}{6}$", r"$x = \frac{89}{6}$", True),
    (r"$14 5/6$", r"$89/6$", True),
    (r"$30{,}000$", r"$30000$", True),
    (r"$30\,000$", r"$30000$", True),
    (r"$(1,250)$", r"$(1, 250)$", True),
    (r"$40,100,40$", r"$40°, 100°, 40°$", True),
    # Two decimals compare at the coarser precision, either way round.
    (r"$x = 14.83$", r"$x \approx 14.8$", True),
    (r"$107.73$", r"$\approx 107.7$", True),
    (r"$107.7$", r"$107.73$", True),
    # A claim saying more than the solver: named parts, working, percents.
    (r"$x = 5, m\angle ABC = 47°$", r"$x = 5$", True),
    (r"$x = 14, m\angle ABC = 47°$", r"$x = 5$", False),
    (r"$3x + 4 = 19, x = 5$", r"$x = 5$", True),
    (r"$50\%$", r"$0.5$", True),
    (r"$x = 15, \quad m\angle AEB = 107°$", r"$x = \frac{89}{6}, \quad m\angle AEB = \frac{1243}{12}°$", False),
])
def test_review_round_1(claimed: str, solved: str, want: bool | None) -> None:
    assert answers_agree(claimed, solved) is want
