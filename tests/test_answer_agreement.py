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
