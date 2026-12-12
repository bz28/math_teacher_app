r"""answers_agree / compare: does a claimed answer agree with the solver's?

A miss costs a paid retry and a note to the teacher, so False must be sure;
anything unusual is None. Cases come from the prod report (2026-12-06) and
three cold review rounds of PR #1112.
"""

import pytest

from api.core.answer_agreement import answers_agree, compare, numbers

MISS = [
    # The prod report: whole numbers claimed, fractions real.
    (r"$x = 15, \quad m\angle AEB = 107°, \quad m\angle CED = 107°$",
     r"$x = \dfrac{89}{6}, \quad m\angle AEB = \dfrac{1243}{12}° \approx 103.6°$"),
    (r"$x = 13, \quad m\angle AEB = 124°$", r"$x = \frac{170}{13} \approx 13.08$"),
    (r"$x = 11$", r"$x = \frac{151}{11}$"),
    (r"$x = 15, \quad m\angle AEB = 107°$", r"$x = \dfrac{89}{6} \approx 14.83, \quad m\angle AEB = 107°$"),
    # The June bug: two bare numbers.
    (r"$166°$", r"$178°$"),
    # Signs, decimals, named angles, markup on a name, money.
    (r"$x = -3$", r"$x = 3$"),
    (r"$x = -\frac{1}{2}$", r"$x = \frac{1}{2}$"),
    ("x = 15", "x = 89/6"),
    (r"x = 14, m\angle ABC = 47°", r"x = 5"),
    (r"m\angle 1 = 40°, m\angle 2 = 50°", r"m\angle 1 = 50°, m\angle 2 = 40°"),
    (r"\overline{AB} = 12, x = 3", "AB = 13, x = 3"),
    (r"\text{Cost} = \$12, x = 3", r"\text{Cost} = \$15, x = 3"),
    (r"$\theta = 30^\circ$", r"$\theta = 45^\circ$"),
    (r"$\boxed{x = 2,\ y = 3}$", "$x = 2, y = 4$"),
]

AGREE = [
    (r"$x = 15$, $m\angle AEB = 107^\circ$", r"$x = 15,\ m\angle AEB = 107^{\circ},\ m\angle CED = 107^\circ$"),
    (r"$m\angle 1 = 40°$", r"$\angle 1 = 40^\circ$"),
    (r"$m\angle A = 107°$", r"$m\angle A = 107$"),
    (r"$x = -\frac{7}{2}$", r"$x = -3.5$"),
    (r"$-\tfrac{3}{4}$", r"$-0.75$"),
    (r"$\frac{-7}{2}$", r"$-\frac{7}{2}$"),
    (r"$x = 14\frac{5}{6}$", r"$x = \frac{89}{6}$"),
    (r"$14 5/6$", r"$89/6$"),
    (r"x = 3\frac12", "x = 3.5"),
    ("x = - 3", "x = -3"),
    (r"x = -\,3", "x = -3"),
    ("x = ‐3", "x = -3"),
    (r"$30{,}000$", r"$30000$"),
    (r"$30\,000$", r"$30000$"),
    ("x = 1,250, y = 3", "x = 1250, y = 3"),
    (r"$1,200$ square units", r"$1200$ square units"),
    (r"x \approx 14.83", r"x = 89/6"),
    (r"x = 1185/11", r"x \approx 107.7"),
    (r"$x = 14.83$", r"$x \approx 14.8$"),
    (r"$107.73$", r"$\approx 107.7$"),
    ("x = 0.4", "x = 0.35"),
    ("x = 2.68", "x = 2.675"),
    (r"x \approx 15", r"x = \frac{89}{6}"),  # the claim itself says "about"
    # Working inside a part; a claim naming more than the solver.
    (r"x = 15, m\angle AEB = 7(15) - 3 = 102^\circ", r"x = 15, \quad m\angle AEB = 102^\circ"),
    (r"x = \frac{180 - 46}{2} = 67", "x = 67"),
    ("x = 2(3) + 1 = 7", "x = 7"),
    (r"$3x + 4 = 19, x = 5$", r"$x = 5$"),
    (r"$x = 5, m\angle ABC = 47°$", r"$x = 5$"),
    # Wrappers and connectives (round 3).
    ("$x = 2, y = 3$", r"$\boxed{x = 2, y = 3}$"),
    ("$x = 2, y = 3$", r"$\text{x = 2, y = 3}$"),
    ("$x = 2, y = 3$", r"$\left\{ x = 2, y = 3 \right\}$"),
    ("$x = 2, y = 3$", r"$x = 2 \implies y = 3$"),
    ("$x = 12, AB = 20$", r"$x = 12 \Rightarrow AB = 20$"),
    ("$x = 12$", r"$x = 12 \text{ so } AB = 20$"),
    ("x = 3\ny = 5", "x = 3, y = 5"),
    ("$x = 3$\n$y = 5$", "$x = 3$, $y = 5$"),
    ("x = 3\n\nCheck: 2(3)+1 = 7", "x = 3"),
    ("x = 5. Check: 2(5) - 3 = 7", "x = 5"),
    ("x = 3 → y = 5", "x = 3, y = 5"),
    # Round 5: a check or line break after the answer.
    ("x = 4", r"x = 4 \\ 3(4) - 5 = 7"),
    ("x = 4", "x = 4\n3(4) - 5 = 7"),
    ("x = 4", "x = 4. 3(4) - 5 = 7"),
    ("x = 4", "x = 4 ⇒ 3(4) − 5 = 7"),
    ("x = 4", r"x = 4 \Longrightarrow 12 - 5 = 7"),
    ("x = 4", r"x = 4 \iff 3(4)-5 = 7"),
    ("x = 4", r"x = 4 \because 12 - 5 = 7"),
    (r"x = 3 \\ y = 5", "x = 3, y = 5"),
    # Round 6: fair roundings a unit apart in the last place; a cut-off decimal.
    (r"x \approx 14.83", r"x \approx 14.84"),
    (r"AC \approx 10.82", r"AC \approx 10.83"),
    (r"x \approx 14.84", r"x = \frac{89}{6}"),
    ("x = 0.666", r"x = \frac{2}{3}"),
    # Round 8: π as 3.14 on one side; an approximate number rounded to hundreds.
    (r"$A \approx 113.04$ square units", r"$A \approx 113.10 \text{ square units}$"),
    (r"$C \approx 43.96$ m", r"$C \approx 43.98 \text{ m}$"),
    (r"$A \approx \$1,500$", r"$A \approx \$1,503.65$"),
    (r"$h \approx 150$ ft", r"$h \approx 147.3 \text{ ft}$"),
    (r"\$12.50", "12.5"),  # units differ ($ vs none): not compared ...
]
AGREE.pop()  # ... so that one is can't-tell, below

CANT_TELL = [
    # Expressions, equations, sequences: not plain numbers (round 3, F1).
    (r"$y = \frac{x}{2} + 3$", r"$y = \frac{1}{2}x + 3$"),
    (r"$y = 2x + 1$", r"$y - 3 = 2(x - 1)$"),
    (r"$y = -\frac{2}{3}x + 2$", r"$2x + 3y = 6$"),
    (r"$2(x + 3)$", r"$2x + 6$"),
    (r"$a_1 = 3, d = 4$", r"$a_n = 4n - 1$"),
    # Lists, points, several roots, inequalities, sets.
    ("A = (1, 2), B = (3, 4)", "A = (1, 2), B = (3, 5)"),
    ("P = (3, 4)", "P = (3, 5)"),
    ("$(3, 4)$", "$(4, 3)$"),
    ("x = 2, 3", "x = 2, 4"),
    ("$x = 3$", "$x = 3, x = -7$"),
    ("$x > 3$", "$x < 3$"),
    (r"$(1,250)$", r"$(1, 250)$"),
    (r"$40,100,40$", r"$40°, 100°, 40°$"),
    ("$x = 3$", "$y = 3$"),
    # A part with a reason after it.
    ("$x = 4$", r"$x = 4 \text{ (since } 2x = 8)$"),
    # Radicals, pi, exponents, percents, ratios, repeating decimals, e-notation.
    (r"$\sqrt{130}$", r"$\sqrt{130}$"),
    (r"$x = 3\sqrt{2}$", r"$x \approx 4.24$"),
    (r"$\frac{3\pi}{2}$", r"$4.71$"),
    (r"$y = x^2 + 1$", r"$y = x^2 + 1$"),
    (r"$50\%$", r"$0.5$"),
    (r"25\%", "25"),
    ("$x = 0.25$", "25 percent"),
    ("$3/2$", "$3:2$"),
    (r"$x = \frac{1}{3}$", r"$x = 0.\overline{3}$"),
    (r"$x = \frac{2}{3}$", r"$x = 0.\bar{6}$"),
    ("x = 1e5", "x = 100000"),
    # Units that differ are not compared (round 3, F6).
    (r"$x = 6 \text{ ft}$", r"$x = 72 \text{ in}$"),
    ("$120$ cm", "$1.2$ m"),
    (r"\$12.50", "12.5"),
    # Nothing to compare.
    ("No solution", r"$x = 4$"),
    ("", r"$x = 4$"),
    ("x = " + "9" * 400, "x = " + "9" * 400),
    # Round 4: a chain that runs into another part, a condition or a check
    # (the next part's number used to be credited to this part's name).
    (r"$x = 3 \; y = 5$", "x = 3, y = 5"),
    (r"$\boxed{x=3}\boxed{y=5}$", "x = 3, y = 5"),
    ("$x = 3$ $y = 5$", "x = 3, y = 5"),
    ("y = 9 when x = 3", "y = 9"),
    ("x = 5 because 2x = 10", "x = 5"),
    ("x = 3 Therefore y = 5", "x = 3, y = 5"),
    ("x = 3 is correct", "x = 4 is correct"),
    # Round 5: a bare number against a named one may be another quantity.
    (r"$166°$", r"$m\angle TB = 178°$"),
    ("x = 4", "12"),
    ("x = 4" + " " * 16000 + "!", "x = 4"),
    # Round 6: a check after a connector that isn't a listed separator.
    ("x = 15 -> 3(15) - 5 = 40", "x = 15"),
    ("x = 15 ⟹ 3(15) − 5 = 40", r"x = \frac{89}{6}"),
    ("x = 4 ⟹ 2(4) + 3 = 11", "x = 4"),
    ("x = -3 -> -3 + 5 = 2", "x = -3"),
    (r"x = 4 \;\Longleftrightarrow\; -2(4) = -8", "x = 4"),
    (r"x = 4 \hfill -2(4) = -8", "x = 4"),
    # Round 7: a spaced en dash or -- sets off a check; degrees vs a bare value
    # may be radians; our own token marks in the input.
    ("x = 4 – 3(4) − 1 = 11", "$x = 4$"),
    ("x = 4 -- 3(4) - 1 = 11", "$x = 4$"),
    ("θ = 30°", "θ ≈ 0.52"),
    ("x = ⟨F 3⟩", "x = 1"),
    ("x = " + "1" * 16000, "x = 1"),
]


@pytest.mark.parametrize(("claimed", "solved"), MISS)
def test_a_sure_miss(claimed: str, solved: str) -> None:
    assert answers_agree(claimed, solved) is False


@pytest.mark.parametrize(("claimed", "solved"), AGREE)
def test_agreement(claimed: str, solved: str) -> None:
    assert answers_agree(claimed, solved) is True


@pytest.mark.parametrize(("claimed", "solved"), CANT_TELL)
def test_cant_tell(claimed: str, solved: str) -> None:
    assert answers_agree(claimed, solved) is None


@pytest.mark.parametrize("odd", ["", "0/0", "1/0", "{", r"\frac{", "((((", "$$$", "=", "½", "x = ", "١٢"])
def test_odd_input_never_raises(odd: str) -> None:
    compare(odd, "x = 3")
    compare("x = 3", odd)
    numbers(odd)


def test_a_miss_names_each_part_in_plain_text() -> None:
    # What the teacher's note is written from: no LaTeX.
    got = compare(r"$x = 15, \quad m\angle AEB = 107°$", r"$x = \dfrac{89}{6}, \quad m\angle AEB = \dfrac{1243}{12}°$")
    assert got.misses == [("x", "15", "89/6"), ("∠AEB", "107°", "1243/12°")]


def test_numbers_reads_every_plain_number() -> None:
    got = numbers(r"$x = -\frac{7}{2}, \quad m\angle 1 = 107^\circ$")
    assert got is not None and [n.value for n in got] == [-3.5, 107.0]
    assert numbers(r"$x = \sqrt{2}$") is None
