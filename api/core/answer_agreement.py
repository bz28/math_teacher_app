"""Does an answer someone claimed agree with the answer a solver found?

The workshop chat rewrites a question and states the answer it meant the
new numbers to give; the trusted solver then solves the rewrite on its
own. When the two disagree, the rewrite doesn't do what the chat set out
to do (prod, 2026-12-06: asked three times for a whole-number x, the chat
claimed x = 14, 11 and 11 for rewrites whose x is 89/6, 170/13, 151/11).

Only plain numbers are compared: integers, decimals, fractions (a/b,
\\frac, \\dfrac, \\tfrac, signed), mixed numbers, percents, thousands
separators. An answer with a radical, pi, a trig function or an exponent
can be written too many equivalent ways to compare by its digits, so that
answer gives None ("can't tell"), never a false disagreement.

Answers are compared part by part when both name their parts ("x = 15,
m∠AEB = 107°"): each part both sides name must agree. Otherwise every
number of the claim must be one of the solver's; a claim stating more
numbers than the solver's answer holds (shown working, an extra part) is
"can't tell".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Anything whose value we can't read off its digits.
_UNREADABLE = re.compile(
    r"\\sqrt|\\pi|π|√|\\(?:sin|cos|tan|cot|sec|csc|log|ln|exp)\b|\b(?:sin|cos|tan|log|ln)\b|\^|\\infty|∞|\bi\b",
)
# A degree sign is a unit, not an exponent: ^\circ, ^{\circ}, \degree.
_DEGREES = re.compile(r"\^\s*\{?\s*\\circ\s*\}?|\\degree\b")
_N = r"\d+(?:\.\d+)?"
# Signed fractions, with an optional whole part in front (a mixed number:
# 14\frac{5}{6}, 14 5/6). A sign may sit outside or inside the numerator.
_FRAC = re.compile(
    rf"(?<![\w.])(-\s*)?(?:(\d+)\s*)?\\[dt]?frac\s*\{{\s*(-?{_N})\s*\}}\s*\{{\s*({_N})\s*\}}"
    rf"|(?<![\w.])(-\s*)?(?:(\d+)\s+)?(-?{_N})\s*/\s*({_N})(?![\d.])",
)
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.(\d+))?(?!\d)(\s*(?:\\?%))?")
# Thousands separators: LaTeX's {,} and \, anywhere between digit groups; a
# bare comma only in a lone number (not a list "40,100,40" or a point "(1,250)").
_LATEX_THOUSANDS = re.compile(r"(?<=\d)(?:\{,\}|\\,)(?=\d{3}(?!\d))")
_BARE_THOUSANDS = re.compile(r"(?<![\d,(.])\d{1,3}(?:,\d{3})+(?![\d,])")
# Where one part of an answer ends and the next begins.
_PARTS = re.compile(r"\\quad|\\qquad|\\\\|;|,\s|\band\b|\$|\\text\{\s*and\s*\}")


@dataclass(frozen=True)
class Value:
    value: float
    # Decimal places written; None for an exact value (an integer or a fraction).
    places: int | None


def _clean(answer: str) -> str | None:
    text = (answer or "").replace("−", "-").replace("–", "-")
    text = _DEGREES.sub(" ", text)
    if _UNREADABLE.search(text):
        return None
    text = _LATEX_THOUSANDS.sub("", text)
    text = _BARE_THOUSANDS.sub(lambda m: m.group(0).replace(",", ""), text)
    # Point labels and subscripts carry digits that are names, not values
    # (m∠1, A_1, x_2): drop them.
    text = re.sub(r"_\{?\w+\}?", "", text)
    return re.sub(r"(?:∠|\\angle)\s*\d+", "", text)


def _values(text: str) -> list[Value]:
    out: list[Value] = []

    def frac(m: re.Match[str]) -> str:
        sign, whole, num, den = (m.group(1), m.group(2), m.group(3), m.group(4)) if m.group(3) else (
            m.group(5), m.group(6), m.group(7), m.group(8))
        if float(den):
            v = abs(float(num)) / float(den) + (float(whole) if whole else 0.0)
            negative = bool(sign) != num.startswith("-")
            out.append(Value(-v if negative else v, None))
        return " "

    text = _FRAC.sub(frac, text)
    for m in _NUMBER.finditer(text):
        n = re.match(r"-?\d+(?:\.\d+)?", m.group(0))
        assert n is not None
        places = len(m.group(1)) if m.group(1) else None
        if m.group(2):  # a percent is a hundredth
            out.append(Value(float(n.group(0)) / 100, None if places is None else places + 2))
        else:
            out.append(Value(float(n.group(0)), places))
    return out


def values(answer: str) -> list[Value] | None:
    """The numbers in an answer, or None when it holds something we can't
    compare by value (see module doc)."""
    text = _clean(answer)
    return None if text is None else _values(text)


def _named(answer: str) -> dict[str, list[Value]] | None:
    """The answer's named parts ("x = 15" → {"x": [15]}), or None when it
    can't be read. A part with no '=' isn't named."""
    text = _clean(answer)
    if text is None:
        return None
    out: dict[str, list[Value]] = {}
    for part in _PARTS.split(text):
        sides = re.split(r"=|\\approx|≈", part)
        name = re.sub(r"\\(?:m|angle)\b|\bm(?=\s*\\angle|\s*∠)|[\s{}∠\\]", "", sides[0]).lower()
        if len(sides) > 1 and name and not re.search(r"\d", name):
            out.setdefault(name, []).extend(v for side in sides[1:] for v in _values(side))
    return out


def _same(a: Value, b: Value) -> bool:
    """A value written with decimals stands for anything that rounds to it
    (both written with decimals: compared at the coarser one); two exact
    values must be equal."""
    if a.places is not None and b.places is not None:
        p = min(a.places, b.places)
        return round(a.value, p) == round(b.value, p)
    for written, other in ((a, b), (b, a)):
        if written.places is not None:
            return bool(abs(round(other.value, written.places) - written.value) < 10 ** -(written.places + 3))
    return abs(a.value - b.value) < 1e-9


def _match(claimed: list[Value], solved: list[Value]) -> bool:
    return all(any(_same(x, y) for y in solved) for x in claimed)


def answers_agree(claimed: str, solved: str) -> bool | None:
    """True when the claimed answer agrees with the solved one, False when
    a number of the claim isn't the solver's, None when we can't tell (see
    module doc)."""
    a, b = values(claimed), values(solved)
    if a is None or b is None or not a or not b:
        return None
    na, nb = _named(claimed) or {}, _named(solved) or {}
    shared = [k for k in na if k in nb and na[k] and nb[k]]
    if shared:
        return all(_match(na[k], nb[k]) for k in shared)
    if len({x.value for x in a}) > len({y.value for y in b}):
        return None
    return _match(a, b)
