"""Does an answer someone claimed agree with the answer a solver found?

The workshop chat rewrites a question and states the answer it meant the
new numbers to give; the trusted solver then solves the rewrite on its
own. When the two disagree, the rewrite doesn't do what the chat set out
to do (prod, 2026-12-06: asked three times for a whole-number x, the chat
claimed x = 14, 11 and 11 for rewrites whose x is 89/6, 170/13, 151/11).

A miss is acted on (a paid retry, then a note to the teacher), so one is
reported only when sure. Only the simplest shape is compared: a part that
both answers state as `name = number` ("x = 15", "m∠AEB = 107°", "AB = 12 cm"),
or two answers that are each one bare number ("166°"). The number may be an
integer, decimal, signed fraction or mixed number, with a degree sign, a
unit word or a dollar sign. Anything else in a part (an expression, a list,
a point, an inequality) leaves that part out, and an answer holding a
radical, pi, a trig or log function, an exponent, a percent, a ratio or a
repeating decimal isn't compared at all: "can't tell" keeps today's behavior.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

_UNREADABLE = re.compile(
    r"\\sqrt|\\pi|π|√|\\(?:sin|cos|tan|cot|sec|csc|log|ln|exp)\b|\b(?:sin|cos|tan|log|ln)\b|\^|\\infty|∞"
    r"|%|\bpercent\b|\d\s*:\s*\d|\.\s*\\(?:overline|bar|dot)|\d[eE][-+]?\d",
)
_GREEK = {"theta": "θ", "alpha": "α", "beta": "β", "gamma": "γ", "phi": "φ", "delta": "δ"}
# Words between parts: "x = 12 so AB = 20", "x = 2 \implies y = 3".
_SEPARATOR = re.compile(
    r"\\quad|\\qquad|\\\\|\n|;|,|\.(?=\s)|⇒|→|∴|\b(?:and|or|so|since|then|thus|hence)\b"
    r"|\\(?:implies|Rightarrow|rightarrow|Longrightarrow|iff|Leftrightarrow|to|therefore|because)\b",
)
_NUM = r"\d+(?:\.\d+)?"
# A numeric fraction (signed, optionally mixed): -\frac{7}{2}, 14\frac{5}{6}, 3\frac12, 14 5/6, -89/6.
_FRAC = re.compile(
    rf"(-\s*)?(?:(\d+)\s*)?\\[dt]?frac\s*(?:\{{\s*(-?{_NUM})\s*\}}\s*\{{\s*({_NUM})\s*\}}|(\d)(\d))"
    rf"|(?<![\w.])(-\s*)?(?:(\d+)\s+)?(-?{_NUM})\s*/\s*({_NUM})(?![\d.])",
)
# A whole value side: an optional $, a number or fraction token, an optional unit.
_VALUE = re.compile(
    rf"^(?P<dollar>\\\$)?\s*(?P<num>-?\s*{_NUM}|⟨F[^⟩]*⟩)\s*(?:(?P<deg>°)|\s*(?P<unit>[A-Za-z]+(?:\s[A-Za-z]+)?))?$",
)
# Units a value may carry; any other word after a number isn't a unit ("3 is correct").
_UNITS = {
    "mm", "cm", "m", "km", "in", "inch", "inches", "ft", "foot", "feet", "yd", "yard", "yards", "mi", "mile",
    "miles", "meter", "meters", "centimeters", "millimeters", "kilometers", "unit", "units", "square units",
    "sq units", "cubic units", "degrees", "s", "sec", "second", "seconds", "min", "minute", "minutes", "h", "hr",
    "hour", "hours", "day", "days", "week", "weeks", "year", "years", "g", "kg", "lb", "lbs", "pound", "pounds",
    "oz", "mph", "dollars", "cents", "people", "students", "cookies", "tickets", "items",
}
_NAME = re.compile(r"^(?:m?∠)?(?:[A-Za-z]{1,6}|[θαβγφδ])\d?'?$|^m?∠\d{1,2}$")


@dataclass(frozen=True)
class Number:
    value: float
    # Decimal places it stands for; None for an exact value (an integer or a fraction).
    places: int | None
    shown: str  # as the teacher should read it: "89/6", "107°", "$12", "12 cm"
    unit: str = ""


@dataclass
class Comparison:
    agree: bool | None
    # (name, claimed, solved) for each part that disagrees, as plain text.
    misses: list[tuple[str, str, str]] = field(default_factory=list)


def _normalize(answer: str) -> str | None:
    # A spaced en dash or "--" sets off what follows (like an em dash, which
    # ends a part); otherwise dashes are minus signs. ⟨⟩ are ours (fraction tokens).
    text = re.sub(r"\s–\s|--", " — ", re.sub(r"[⟨⟩]", " ", answer or ""))
    text = re.sub(r"[−–‐‑]", "-", text)
    # A degree sign is a unit, not an exponent.
    text = re.sub(r"\^?\s*(?:\{\s*)?\\circ\s*\}?|\\degree\b|°", "°", text)
    if _UNREADABLE.search(text):
        return None
    text = re.sub(r"(?<!\\)\$", " ", text)
    text = re.sub(r"\\(?:left|right|displaystyle)\b|\\[()\[\]]", " ", text)
    text = re.sub(r"-\s*\\[,;! ]\s*", "-", text)
    text = re.sub(r"(?<=\d)(?:\{,\}|\\,)(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<![\d,(.])\d{1,3}(?:,\d{3})+(?![\d]|,\d)", lambda m: m.group(0).replace(",", ""), text)
    text = re.sub(r"(?<!\\)\\[,;:! ]", " ", text)  # not the second \ of a \\ line break
    text = _FRAC.sub(_frac_token, text)
    previous = None
    while previous != text:  # innermost first, so nested wrappers unwrap too
        previous = text
        text = re.sub(r"\\(?:boxed|text\w*|math\w*|operatorname|overline)\s*\{([^{}]*)\}", r" \1 ", text)
    text = re.sub(r"\\angle\s*", "∠", text)
    text = re.sub(r"\\(" + "|".join(_GREEK) + r")\b", lambda m: _GREEK[m.group(1)], text)
    text = text.replace("\\{", "⦃").replace("\\}", "⦄")
    # A whole answer in literal braces is its parts: \left\{ x = 2, y = 3 \right\}.
    return re.sub(r"^\s*⦃(.*)⦄\s*$", r"\1", text, flags=re.S)


def _frac_token(m: re.Match[str]) -> str:
    """A numeric fraction as one token ⟨F value|shown⟩, so it is read whole."""
    g = m.groups()
    sign, whole, num, den = (g[0], g[1], g[2] or g[4], g[3] or g[5]) if (g[2] or g[4]) else g[6:10]
    if not float(den):
        return "⟨F nan|?⟩"
    v = abs(float(num)) / float(den) + (float(whole) if whole else 0.0)
    negative = bool(sign) != num.startswith("-")
    shown = f"{'-' if negative else ''}{whole + ' ' if whole else ''}{num.lstrip('-')}/{den}"
    return f" ⟨F {-v if negative else v}|{shown}⟩ "


def _split(text: str, at: re.Pattern[str]) -> list[str]:
    """Split at `at`, outside brackets."""
    out, depth, start, i = [], 0, 0, 0
    while i < len(text):
        c = text[i]
        if c in "([{⦃":
            depth += 1
        elif c in ")]}⦄":
            depth = max(depth - 1, 0)
        elif depth == 0 and (m := at.match(text, i)):
            out.append(text[start:i])
            start = i = max(m.end(), i + 1)
            continue
        i += 1
    return [*out, text[start:]]


def _number(side: str, approx: bool) -> Number | None:
    m = _VALUE.match(side.strip())
    if not m:
        return None
    raw = m.group("num")
    if raw.startswith("⟨F"):
        value_text, shown = raw[3:-1].split("|", 1)
        value, places = float(value_text), None
    else:
        shown = re.sub(r"\s", "", raw)
        value = float(shown)
        # An approximate whole number is rounded to its last nonzero digit
        # (≈ 1,500 to the hundred: places -2).
        zeros = len(shown) - len(shown.rstrip("0")) if shown.strip("-0") else 0
        places = len(shown.split(".")[1]) if "." in shown else (-zeros if approx else None)
    if not math.isfinite(value):
        return None
    unit = "$" if m.group("dollar") else ("°" if m.group("deg") else m.group("unit") or "")
    if unit not in ("", "$", "°") and unit.lower() not in _UNITS:
        return None
    if unit == "$":
        shown = f"${shown}"
    elif unit == "°":
        shown += "°"
    elif unit:
        shown += f" {unit}"
    return Number(value, places, shown, unit)


_EQUALS = re.compile(r"=|\\approx|≈")


def _parts(answer: str) -> dict[str, Number] | None:
    """{name: number} for each `name = number` part, and {"": number} for an
    answer that is one bare number. A name stated twice ("x = 2 or x = -7"),
    or followed by a part with no name ("x = 2, 3"), is left out."""
    text = _normalize(answer)
    if text is None:
        return None
    out: dict[str, Number] = {}
    dropped: set[str] = set()
    pieces = [p for p in _split(text, _SEPARATOR) if p.strip()]
    if len(pieces) == 1 and not _EQUALS.search(pieces[0]):
        bare = _number(pieces[0], approx=False)
        return {"": bare} if bare else {}
    name = ""
    for piece in pieces:
        tokens = re.split(r"(=|\\approx|≈)", piece)
        sides = tokens[0::2]
        if len(sides) < 2:
            if name:
                dropped.add(name)
            continue
        label = re.sub(r"^m(?=∠)", "", re.sub(r"[\s{}\\]", "", sides[0]))
        if not (_NAME.match(label) or (not label and len(pieces) == 1)):  # "≈ 107.7" alone is bare
            name = ""
            continue
        name = label
        # Along a chain ("x = 2(3) + 1 = 7"), a side is the part's value only
        # while every side before it is a number or arithmetic: a side with
        # words or letters means the chain ran into something else
        # ("x = 3 \n y = 5", "y = 9 when x = 3", "x = 5. Check: 2(5) - 3 = 7").
        # Once a side is a number, only more numbers follow it ("x = 89/6 ≈
        # 14.83"); before that, only arithmetic: two operands side by side
        # mean a check ran on after it ("x = 4 \\ 3(4) - 5 = 7").
        found = []
        for side, sep in zip(sides[1:], tokens[1::2], strict=True):
            if (n := _number(side, approx=sep != "=")) is not None:
                found.append(n)
                continue
            # Only what arithmetic is made of: digits, operators, brackets
            # (an arrow or a dash before a check isn't, so it ends the part).
            arithmetic = re.sub(r"\\(?:cdot|times|div|[dt]?frac)\b", " × ", side)
            if found or not re.fullmatch(r"[\d\s.+\-×÷*/·(){}\[\]]*", arithmetic) \
                    or re.search(r"[\d)]\s+[\d(]", arithmetic):
                break
        exact = [n for n in found if n.places is None]
        if not found or name in out:
            dropped.add(name)
        else:
            out[name] = (exact or found)[-1]
    return {k: v for k, v in out.items() if k not in dropped}


def _same(a: Number, b: Number) -> bool:
    """A value with decimals stands for anything within a unit of its last
    place (both with decimals: the coarser one); two exact values must be equal."""
    places = [n.places for n in (a, b) if n.places is not None]
    if not places:
        return abs(a.value - b.value) < 1e-9
    # A whole unit in the last place: two fair roundings (14.83, 14.84 for
    # 14.835) or a cut-off 0.666 aren't a miss; 14 vs 89/6 still is. And
    # 0.1% of the value: π as 3.14 on one side (113.04 vs 113.10).
    tolerance = max(10.0 ** -min(places), 1e-3 * max(abs(a.value), abs(b.value))) + 1e-9
    return abs(a.value - b.value) <= tolerance


# A real final answer is a line or two; anything longer isn't compared (and
# can't make the regexes above slow).
_MAX_LENGTH = 400


def compare(claimed: str, solved: str) -> Comparison:
    if max(len(claimed or ""), len(solved or "")) > _MAX_LENGTH:
        return Comparison(None)
    a, b = _parts(claimed), _parts(solved)
    if not a or not b:
        return Comparison(None)
    # "107°" agrees with "107", but a mismatch between a degree and a bare
    # value may be radians (30° vs 0.52): that pair can agree, never miss.
    sure = [k for k in a if k in b and a[k].unit == b[k].unit]
    loose = [k for k in a if k in b and {a[k].unit, b[k].unit} == {"°", ""}]
    misses = [(k, a[k].shown, b[k].shown) for k in sure if not _same(a[k], b[k])]
    if misses:
        return Comparison(False, misses)
    agreeing = [k for k in sure + loose if _same(a[k], b[k])]
    return Comparison(True) if agreeing and len(agreeing) == len(sure) + len(loose) else Comparison(None)


def safe_compare(claimed: str, solved: str) -> Comparison:
    """compare(), but anything unexpected is "can't tell": this check must
    never break the teacher's chat."""
    try:
        return compare(claimed, solved)
    except Exception:  # noqa: BLE001
        return Comparison(None)


def answers_agree(claimed: str, solved: str) -> bool | None:
    """True when every part both answers state agrees, False when one surely
    doesn't, None when nothing could be compared (see module doc)."""
    return safe_compare(claimed, solved).agree


def numbers(answer: str) -> list[Number] | None:
    """Every plain number in an answer (for evals reading a property such as
    'is x an integer'), or None when the answer can't be read."""
    if len(answer or "") > _MAX_LENGTH:
        return None
    text = _normalize(answer)
    if text is None:
        return None
    text = re.sub(r"(?:∠)\s*\d+|_\{?\w+\}?", " ", text)
    out = []
    for m in re.finditer(rf"⟨F[^⟩]*⟩|(?<![\w.])-?\s*{_NUM}", text):
        n = _number(m.group(0), approx=False)
        if n:
            out.append(n)
    return out
