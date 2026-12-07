"""Does an answer someone claimed agree with the answer a solver found?

The workshop chat rewrites a question and states the answer it meant the
new numbers to give; the trusted solver then solves the rewrite on its
own. When the two disagree, the rewrite doesn't do what the chat set out
to do (prod, 2026-12-06: asked three times for a whole-number x, the chat
claimed x = 14, 11 and 11 for rewrites whose x is 89/6, 170/13, 151/11).

Only plain numbers are compared: integers, decimals, fractions (a/b,
\\frac, \\dfrac, \\tfrac), signs. An answer with a radical, pi, a trig
function or an exponent can be written too many equivalent ways to compare
by its digits, so that answer gives None ("can't tell"), never a false
disagreement.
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
_FRAC = re.compile(r"\\[dt]?frac\s*\{\s*(-?\d+(?:\.\d+)?)\s*\}\s*\{\s*(-?\d+(?:\.\d+)?)\s*\}")
_SLASH = re.compile(r"(?<![\d.])(-?\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)(?![\d.])")
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.(\d+))?(?![\d])")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")


@dataclass(frozen=True)
class Value:
    value: float
    # Decimal places written; None for an exact value (an integer or a fraction).
    places: int | None


def values(answer: str) -> list[Value] | None:
    """The numbers in an answer, or None when it holds something we can't
    compare by value (see module doc)."""
    text = (answer or "").replace("−", "-").replace("–", "-")
    text = _DEGREES.sub(" ", text)
    if _UNREADABLE.search(text):
        return None
    text = _THOUSANDS.sub("", text)
    # Point labels and subscripts carry digits that are names, not values
    # (m∠1, A_1, x_2): drop them.
    text = re.sub(r"_\{?\w+\}?", "", text)
    text = re.sub(r"(?:∠|\\angle)\s*\d+", "", text)
    out: list[Value] = []

    def frac(m: re.Match[str]) -> str:
        num, den = float(m.group(1)), float(m.group(2))
        if den:
            out.append(Value(num / den, None))
        return " "

    text = _FRAC.sub(frac, text)
    text = _SLASH.sub(frac, text)
    for m in _NUMBER.finditer(text):
        out.append(Value(float(m.group(0)), len(m.group(1)) if m.group(1) else None))
    return out


def _same(a: Value, b: Value) -> bool:
    """A value written with decimals stands for anything that rounds to it;
    two exact values must be equal."""
    for written, other in ((a, b), (b, a)):
        if written.places is not None:
            return bool(abs(round(other.value, written.places) - written.value) < 10 ** -(written.places + 3))
    return abs(a.value - b.value) < 1e-9


def answers_agree(claimed: str, solved: str) -> bool | None:
    """True when every number the claimed answer states is a number of the
    solved answer; False when one isn't; None when either can't be read or
    the claim states no number. One-way on purpose: the solver often states
    more (every part, a decimal beside a fraction) than a claim does."""
    a, b = values(claimed), values(solved)
    if a is None or b is None or not a or not b:
        return None
    return all(any(_same(x, y) for y in b) for x in a)
