"""Does an answer someone claimed agree with the answer a solver found?

The workshop chat rewrites a question and states the answer it meant the
new numbers to give; the trusted solver then solves the rewrite on its
own. When the two disagree, the rewrite doesn't do what the chat set out
to do (prod, 2026-12-06: asked three times for a whole-number x, the chat
claimed x = 14, 11 and 11 for rewrites whose x is 89/6, 170/13, 151/11).

False is acted on (a paid retry, then a note to the teacher), so it is said
only when sure; anything unusual is None ("can't tell"), which leaves the
proposal as it is. Read: integers, decimals, signed fractions (a/b, \\frac,
\\dfrac, \\tfrac, \\frac12), mixed numbers, thousands separators, degrees.
Can't tell: radicals, pi, trig, logs, exponents, percents, no number.

When both answers name their parts ("x = 15, m∠AEB = 107°"), each part both
name is compared by the value after its last '='. Otherwise every number
the claim states must be one of the solver's, and a claim stating more
numbers than the solver's answer is can't-tell (shown working, an extra part).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_UNREADABLE = re.compile(
    r"\\sqrt|\\pi|π|√|\\(?:sin|cos|tan|cot|sec|csc|log|ln|exp)\b|\b(?:sin|cos|tan|log|ln)\b"
    r"|\^|\\infty|∞|\bi\b|%",
)
# A degree sign is a unit, not an exponent: ^\circ, ^{\circ}, \degree.
_DEGREES = re.compile(r"\^\s*\{?\s*\\circ\s*\}?|\\degree\b")
# Markup that wraps a name or a value without changing it.
_MARKUP = re.compile(r"\\(?:overline|text|textbf|mathrm|boxed|left|right|displaystyle)\b|\\[()\[\]]")
_N = r"\d+(?:\.\d+)?"
# Signed fractions with an optional whole part (a mixed number: 14\frac{5}{6},
# 3\frac12, 14 5/6). A sign may sit outside or inside the numerator.
_FRAC = re.compile(
    rf"(?<![\w.])(-\s*)?(?:(\d+)\s*)?\\[dt]?frac\s*(?:\{{\s*(-?{_N})\s*\}}\s*\{{\s*({_N})\s*\}}|(\d)(\d))"
    rf"|(?<![\w.])(-\s*)?(?:(\d+)\s+)?(-?{_N})\s*/\s*({_N})(?![\d.])",
)
_NUMBER = re.compile(r"(?<![\w.])(-\s*)?(\d+)(?:\.(\d+))?(?!\d)")
# Thousands separators: LaTeX's {,} and \, between digit groups; a bare
# comma only in a lone number (not a list "40,100,40" or a point "(1,250)").
_LATEX_THOUSANDS = re.compile(r"(?<=\d)(?:\{,\}|\\,)(?=\d{3}(?!\d))")
_BARE_THOUSANDS = re.compile(r"(?<![\d,(.])\d{1,3}(?:,\d{3})+(?!\d|,\d)")
# Where one part of an answer ends and the next begins (at bracket depth 0).
_SEPARATOR = re.compile(r"\\quad|\\qquad|\\\\|;|,|\band\b|\bor\b|(?<!\\)\$")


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
    text = _MARKUP.sub(" ", text).replace("\\$", " ")
    text = _LATEX_THOUSANDS.sub("", text)
    text = _BARE_THOUSANDS.sub(lambda m: m.group(0).replace(",", ""), text)
    # Subscripts are names, not values (A_1, x_2).
    return re.sub(r"_\{?\w+\}?", "", text)


def _values(text: str) -> list[Value]:
    # Digits naming an angle (m∠1) are part of its name.
    text = re.sub(r"(?:∠|\\angle)\s*\d+", " ", text)
    out: list[Value] = []

    def frac(m: re.Match[str]) -> str:
        g = m.groups()
        sign, whole, num, den = (g[0], g[1], g[2] or g[4], g[3] or g[5]) if (g[2] or g[4]) else g[6:10]
        if float(den):
            v = abs(float(num)) / float(den) + (float(whole) if whole else 0.0)
            out.append(Value(-v if bool(sign) != num.startswith("-") else v, None))
        return " "

    text = _FRAC.sub(frac, text)
    for m in _NUMBER.finditer(text):
        v = float(f"{m.group(2)}.{m.group(3)}" if m.group(3) else m.group(2))
        out.append(Value(-v if m.group(1) else v, len(m.group(3)) if m.group(3) else None))
    return out


def values(answer: str) -> list[Value] | None:
    """The numbers in an answer, or None when it holds something we can't
    compare by value (see module doc)."""
    text = _clean(answer)
    return None if text is None else _values(text)


def _parts(text: str) -> list[str]:
    """Split at separators outside brackets: "A = (1, 2), B = (3, 4)" is two parts."""
    out, depth, start, i = [], 0, 0, 0
    while i < len(text):
        c = text[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(depth - 1, 0)
        elif depth == 0 and (m := _SEPARATOR.match(text, i)):
            out.append(text[start:i])
            start = i = m.end()
            continue
        i += 1
    return [*out, text[start:]]


def _named(answer: str) -> dict[str, list[Value]] | None:
    """Each named part's values after its last '=' ("x = 2(3) + 1 = 7" →
    {"x": [7]}). A part with no '=' belongs to the named part before it
    ("x = 2, 3"). None when the answer can't be read."""
    text = _clean(answer)
    if text is None:
        return None
    out: dict[str, list[Value]] = {}
    name = ""
    for part in _parts(text):
        sides = re.split(r"=|\\approx|≈", part)
        if len(sides) > 1:
            label = re.sub(r"\\angle|∠", "∠", sides[0])
            label = re.sub(r"\bm(?=\s*∠)|[\s{}\\]", "", label).lower()
            name = label if label and not re.fullmatch(r"[\d.+\-*/()]*", label) else ""
            if name:
                out.setdefault(name, []).extend(_values(sides[-1]))
        elif name:
            out[name].extend(_values(part))
    return out


def _same(a: Value, b: Value) -> bool:
    """A value written with decimals stands for anything that rounds to it
    (both written with decimals: compared at the coarser one); two exact
    values must be equal. Half-way values count either way."""
    places = [v.places for v in (a, b) if v.places is not None]
    tolerance = 0.5 * 10 ** -min(places) + 1e-9 if places else 1e-9
    return abs(a.value - b.value) <= tolerance


def _match(claimed: list[Value], solved: list[Value]) -> bool | None:
    if not claimed or not solved:
        return None
    if len({x.value for x in claimed}) > len({y.value for y in solved}):
        return None
    return all(any(_same(x, y) for y in solved) for x in claimed)


def answers_agree(claimed: str, solved: str) -> bool | None:
    """True when the claimed answer agrees with the solved one, False when
    a number of the claim surely isn't the solver's, None when we can't tell
    (see module doc)."""
    a, b = values(claimed), values(solved)
    if a is None or b is None:
        return None
    na, nb = _named(claimed) or {}, _named(solved) or {}
    shared = [k for k in na if k in nb]
    if not shared:
        return _match(a, b)
    verdicts = [_match(na[k], nb[k]) for k in shared]
    if False in verdicts:
        return False
    return True if all(v is True for v in verdicts) else None
