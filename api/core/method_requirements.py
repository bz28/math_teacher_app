"""What a question restricts about HOW it is answered: its method tags.

A question can rule out the obvious route ("without solving"), name the
route ("using the substitution method"), fix the answer's form ("exact
value", "in terms of π"), or ask for an argument ("prove", "justify").
Work that ignores one can still reach the right answer, which is how the
grader once gave full credit to every student who substituted their way
to `10 = 10` on a "without solving" question.

Each question carries `QuestionBankItem.method_requirements`: a list of
tags, `{type, phrase, source}`. Four types, fixed here:

- `no_solving`: decide without working it out ("without solving",
  "without graphing", "by inspection").
- `required_method`: a specific method, technique, theorem, or tool,
  named in the question ("by elimination", "using slopes", "using a
  reference angle", "algebraically"). Its `phrase` is the question's own
  wording: no list of method names lives anywhere in the code.
- `exact_form`: the answer must be in a stated form ("exact value",
  "simplest radical form", "in terms of π", "simplified").
- `show_prove`: establish a result or support the answer with reasoning
  ("prove", "show that", "verify", "justify").

Drawing a graph is NOT a tag: it is `requires_drawing`
(api/core/drawing_requirement.py), the single source of truth for it.
There is no calculator tag.

`source` says who found it: `keyword` (the net below), `ai` (the
classifier), or `teacher`. The stored tags are the union of the keyword
net and the AI (`combine_method_requirements`). The net leans toward
precision: a false tag costs a student points until the teacher removes
it, so it only fires on wording that is a restriction whatever the
context, and leaves the rest to the AI.

The migration that backfilled the column carries a frozen copy of the
keyword net (wt1000110) so a fresh database backfills identically.
"""

from __future__ import annotations

import asyncio
import bisect
import functools
import logging
import re
from collections.abc import Callable
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field, model_validator

from api.core.prompts import load_prompt

TagType = Literal["no_solving", "required_method", "exact_form", "show_prove"]
TAG_TYPES: tuple[TagType, ...] = ("no_solving", "required_method", "exact_form", "show_prove")
TagSource = Literal["ai", "keyword", "teacher"]
SOURCES: tuple[TagSource, ...] = ("ai", "keyword", "teacher")
MAX_PHRASE_CHARS = 120


class MethodTag(TypedDict):
    type: TagType
    phrase: str
    source: TagSource


# ── The keyword net ──

# "You do not need to justify", "you may use": a waived or optional
# restriction is not one. ("Do not solve" IS one: a prohibition.)
_WAIVABLE = r"(?:prove|proof|justify|verify|show|solve|simplify|use|using|round|rationalize|factor)\w*\b"
_NEGATED = re.compile(
    r"\b(?:(?:do\s+not|don'?t)\s+(?:need|have)\s+to|no\s+need\s+to|need\s+not|"
    r"not\s+required\s+to|you\s+may)\s+(?:\w+\s+){0,2}?" + _WAIVABLE +
    # … and every verb listed with it ("justify, prove, or verify"), each
    # with its own words ("show that it works, or prove it") …
    r"(?:[^.;:!?,]{0,40}?,\s*(?:(?:or|and)\s+)?" + _WAIVABLE + r")*"
    # … to the end of its clause: "you may use a calculator and justify
    # your answer" still asks for the justification.
    r"(?:(?!\b(?:but|and|then)\b)[^.;:!?,])*",
    re.IGNORECASE,
)
_OPTIONAL = re.compile(r"\(\s*optional\s*\)", re.IGNORECASE)
# A hint suggests a route; it doesn't require one.
_HINT = re.compile(
    r"\(\s*\W{0,2}hint\b[^)]{0,300}\)|\bhints?\W{0,3}:[^.;!?]{0,300}",
    re.IGNORECASE,
)
_SENTENCE_END = ".;:!?"

# Working it out, forbidden: "without solving", "without actually
# dividing", "do not solve", "rather than solving", "by inspection". The
# verbs of working a problem out; the everyday ones ("without working
# overtime") only with a math object ("without doing any algebra"). Never
# a calculator, "without replacement", or "without overlapping".
_NO_SOLVING = re.compile(
    r"\bwithout\s+(?:actually\s+|first\s+|explicitly\s+|really\s+)?"
    r"(?:(?:solv|graph|comput|calculat|evaluat|multiply|divid|expand|factor|simplify)ing\b"
    r"|(?:work|do|perform|find)ing\s+(?:it\s+out|(?:the|any|an?|each)\s+(?:algebra|math|computation|"
    r"calculation|division|multiplication|arithmetic|roots?|solutions?|zeros?)\b))"
    r"|\b(?:do\s+not|don'?t)\s+(?:actually\s+)?(?:solve|compute|calculate|evaluate|divide|multiply|expand)\b"
    r"|\brather\s+than\s+(?:solving|computing|calculating|evaluating)\b|\binstead\s+of\s+solving\b"
    r"|\bby\s+inspection\b|\b(?:just\s+)?by\s+looking\s+at\b",
    re.IGNORECASE,
)

# The answer must take an exact or simplified form: "exact value",
# "evaluate exactly", "leave your answer in simplest radical form", "in
# terms of π". Not the everyday "exactly" ("costs exactly $5", "exactly one
# line"); not simplifying as the task itself ("Simplify: …", "Write the
# expression in simplest form"): a form phrase needs the answer it shapes
# in its sentence; and not an answer-format instruction ("write it as a
# fraction", "round to the nearest tenth"), which asks for a format, not
# an exact form (Ben, Dec 2026).
_ANSWER = r"(?:answers?|results?|values?|solutions?|lengths?|each|all|it|them)"
_EXACT_FORM = re.compile(
    r"\bexact\s+(?:values?|answers?|forms?|solutions?|expressions?|lengths?|distances?|areas?|"
    r"perimeters?|volumes?|coordinates?|probabilit(?:y|ies)|zeros?|roots?|measures?|"
    r"arc\s+lengths?|circumferences?|times?|(?:\$?[a-z]\$?-)?coordinates?)\b"
    r"|\b(?:evaluate|express|give|find|write|compute|solve|determine|state|calculate)\b"
    r"[^.;:!?]{0,60}?\bexactly\b(?!\s+(?:when|what|how|where|who|which|one|two|three|four|five|six|"
    r"seven|eight|nine|ten|half|twice|once|the\s+same|as\s+many|[$\d]|[nkr]\b))"
    r"|\b(?:leave|give|express|write|keep)\b[^.;:!?]{0,30}?\b" + _ANSWER + r"\b[^.;:!?]{0,20}?\bin\s+"
    r"(?:simplest\s+(?:radical\s+)?form|simplest\s+terms|lowest\s+terms|radical\s+form|"
    r"simplified\s+form)\b"
    r"|\b" + _ANSWER + r"\s+(?:\w+\s+){0,2}in\s+(?:simplest\s+(?:radical\s+)?form|lowest\s+terms|radical\s+form)\b"
    r"|\b(?:in|leave|express|give|write)\b[^.;:!?]{0,40}?\bterms\s+of\s+(?:\$?\\pi\$?|pi|π)"
    r"|\b(?:and|then|,)\s+(?:fully\s+|completely\s+)?simplify\b"
    r"|\bsimplify\s+(?:your|each|the)\s+answers?\b"
    r"|\brationalize\s+the\s+denominator\b"
    r"|\b(?:keep|leave)\s+\$?\\?(?:pi|π)\b"
    r"|\b(?:do\s+not|don'?t)\s+round\b|\bwithout\s+rounding\b",
    re.IGNORECASE,
)

_SHOW_PROVE = re.compile(
    r"\b(?:prove|show\s+that|verify|justify|demonstrate\s+that|confirm\s+that)\b"
    r"|\bestablish\s+(?:that|the\s+identity)\b"
    r"|\b(?:support|back\s+up)\s+your\s+(?:answer|claim|conclusion|reasoning)\b"
    r"|\b(?:give|write|make|provide|present)\s+(?:a|an)\s+(?:[\w-]+\s+){0,2}argument\b"
    r"|\bgive\s+(?:\w+\s+)?reasons\b"
    r"|\bcheck\s+(?:(?:for|your|the|each|all|both|any)\s+){1,2}(?:[\w-]+\s+)?(?:answers?|solutions?|results?|roots?)\b"
    r"|\b(?:write|complete|give|provide)\s+(?:a|an|the)\s+(?:[\w-]+\s+){0,2}proof\b",
    re.IGNORECASE,
)
# "can be proved congruent by SSS, SAS, or neither": asking WHICH, not
# asking for a proof.
_PROVE_IS_A_QUESTION = re.compile(
    r"\b(?:can|could|be|been|is|are|was|were|used\s+to)\s+(?:be\s+)?(?:proved|proven|prove)\b",
    re.IGNORECASE,
)

# ── Required methods ──
# A method the STUDENT is told to use, in the question's own words. Two
# shapes, each only in an instruction:
#   - "by" + a gerund or a -tion noun, hanging off a task verb ("Solve the
#     system by elimination", "Evaluate … by first finding the reference
#     angle"), never off a story ("Sam earns money by mowing lawns", "Find
#     how much she earns by working 5 hours");
#   - "use / using / apply / employ / via …" whose object is a method:
#     its head noun is the KIND of thing a method is (a theorem, formula,
#     rule, identity, property, law, postulate, definition, …) or a short
#     acronym (SAS, HL). Never a method's name: that is the question's own
#     wording, captured as the phrase.
_BY_METHOD = re.compile(
    r"\bby\s+(?:first\s+)?(?:(?!(?:a|an|the|each|every|its|their)\b)[a-z]+\s+)?([a-z]+ing|[a-z]+tion)\b",
    re.IGNORECASE,
)
_USE_METHOD = re.compile(
    r"\b(?:using|use|apply|employ|via|by\s+means\s+of|with\s+the\s+help\s+of)\s+(?!to\b)", re.IGNORECASE,
)
# "by" + these is a drawing (requires_drawing owns it), a format, or a
# time or grouping, not a method.
_BY_NOT_A_METHOD = re.compile(
    r"^(?:graph|sketch|plott|draw|shad|fill|count|look)ing$"
    r"|^(?:inspection|graduation|section|location|station|population|position|direction|generation|"
    r"nation|addition|subtraction|multiplication|division|ration|portion|fraction|duration|"
    r"proportion|transformation|rotation|reflection|translation|dilation)$",
    re.IGNORECASE,
)
_TASK_VERB = re.compile(
    r"(?:^|[,:]\s*|\b(?:then|and)\s+)(?:[^\w\s]\s*)*(?:\(?[a-z0-9]\)\s*)?(?:[^\w\s]\s*)*(?:solve|find|evaluate|simplify|verify|prove|"
    r"show|write|determine|factor|compute|calculate|express|rewrite|justify|divide|multiply|check|"
    r"decide|complete|answer|convert|confirm|establish|demonstrate|begin|start)\b",
    re.IGNORECASE,
)
# Between the task verb and "by", a clause of the story's own ("how much
# Sam earns", "the money she saves") means the "by" is the story's.
_STORY_CLAUSE = re.compile(r"\b(?:how|what|when|where|who|whom|which|whether|if|that|she|he|they|it)\b",
                           re.IGNORECASE)
# The verbs a "by" in a figure's description hangs off: "cut by a
# transversal", "formed by two lines", "divided by 3".
_FIGURE_VERB_BEFORE = re.compile(
    r"\b(?:cut|formed|determined|divided|multiplied|bisected|intersected|shared|"
    r"followed|increased|decreased|replaced|made|created|connected|joined|bounded|"
    r"classify\s+\w+|classified|named|modell?ed|given|represented|defined|described|expressed|"
    r"generated|approximated|written|shown|labell?ed|marked|denoted)\s*$",
    re.IGNORECASE,
)
# The head nouns of a method: the kind of thing it is.
_METHOD_KIND = re.compile(
    r"^(?:theorems?|formulas?|formulae|methods?|rules?|identit(?:y|ies)|propert(?:y|ies)|laws?|"
    r"postulates?|corollar(?:y|ies)|definitions?|principles?|ratios?|relationships?|"
    r"inequalit(?:y|ies)|tests?|algorithms?|process|techniques?|converse|criteri(?:on|a)|congruence|"
    r"similarity|substitution|elimination|conjugates?|trigonometry|factoring|reasoning|analysis|"
    r"induction|slopes?|addition|division|angles?|counterexamples?)$",
    re.IGNORECASE,
)
_ACRONYM = re.compile(r"^[A-Z]{2,6}$")
# Where a method's object ends: its clause, a purpose ("to find"), or a
# preposition after the head ("the definition OF a midpoint").
_OBJECT_END = re.compile(r"\.(?!\d)|[;:!?,()]|\s(?:to|for|from|of|on|in|with|that|which|so|then)\s|$")
# What makes a "use …" the student's instruction: it opens the sentence or
# a clause, after an optional part label.
_CLAUSE_START = re.compile(r"(?:^|[,:]\s*|\b(?:then|and|also|first)\s+)[^\w\s]*\s*(?:\(?[a-z]\)\s*)?[^\w\s]*\s*$",
                           re.IGNORECASE)
# Checking a result by substituting it back is the check itself (show_prove),
# never a required method: "Check your answer by substituting", "solve,
# then verify by substitution", "confirm that (2, 5) lies on it by
# substitution" (Ben, Dec 17 2026).
_CHECKING = re.compile(r"\b(?:check|verify|confirm|test)\w*\b", re.IGNORECASE)
_SUBSTITUTING = re.compile(r"^(?:substitut\w*|plugg?ing|replac\w*)$", re.IGNORECASE)
# A participle right before "by": the story's ("earned by selling").
_PARTICIPLE_BEFORE = re.compile(
    r"\b(?:\w+ed|\w+en|lost|spent|sold|paid|bought|kept|won|left|made|burnt|built|caught|"
    r"brought|held|met|sent|set|cut|put|run)\s*$",
    re.IGNORECASE,
)
# After the object: the problem's own data, earlier work, or a free choice.
_OWN_DATA_AFTER = re.compile(
    r"\s*(?:from\s+(?:part|problem|example|exercise|question|step)|in\s+(?:the\s+)?(?:table|figure|"
    r"graph|diagram|chart|problem|part)|of\s+(?:your|their)\s+choice|you\s+(?:chose|choose|like|prefer)|"
    r"\d)",
    re.IGNORECASE,
)
# Heads that name the problem's own data when nothing else names them.
_DATA_KIND = re.compile(r"^(?:ratios?|inequalit(?:y|ies)|rules?|angles?|slopes?|tests?|process)$",
                        re.IGNORECASE)
# A free choice or the student's own earlier work is not a required method.
_CHOICE = re.compile(r"^\s*(?:any|either|whichever|one\s+of|your|their|his|her|its|it|them)\b", re.IGNORECASE)
# Trailing words after the head: "the rule discussed in class", "the
# relationships formed". "shown", "given", "below", "above" mark the
# question's own object instead.
_TRAILING = re.compile(r"\s+\w+ed$", re.IGNORECASE)
_OWN_OBJECT = re.compile(r"\b(?:shown|given|below|above|provided|listed)$", re.IGNORECASE)
# A restriction negated just before it: "without using the quadratic
# formula", "do not use …", "instead of using …".
_NEGATION_BEFORE = re.compile(
    r"\b(?:without|not|don'?t|never|instead\s+of|rather\s+than)\s+(?:\w+\s+){0,2}$", re.IGNORECASE,
)
_ADVERB_METHOD = re.compile(r"\b(algebraically|analytically)\b", re.IGNORECASE)
# A question to the student ("Which method would you use?", "Is it
# possible to prove …?") asks about a method or a proof; it doesn't
# require one.
_ASKED = re.compile(
    r"^\W*(?:\(?[a-z]\)\s*)?(?:is|are|can|could|does|do|did|would|will|should|which|what|how|why|when|who)\b",
    re.IGNORECASE,
)

# Who comes before "show that" / "verify" when it is an instruction:
# nothing, a clause break, or a word that hands the student the task.
_INSTRUCTION_BEFORE = re.compile(
    r"(?:^|[^\w\s$]\s*|\b(?:and|but|then|also|please|must|should|will|can|or|first|finally|next|now|"
    r"carefully|clearly|formally|algebraically|to)\s+)$",
    re.IGNORECASE,
)
# "needs to verify", "To verify a password, …": a story's purpose.
_STORY_TO = re.compile(
    r"(?:^|[.;:!?]\s*|\b(?:needs?|wants?|has|have|had|needed|tries|tried|plans?|able|used|going|"
    r"given|enough|use|would\s+use|could\s+use|sufficient))\s*to\s+$",
    re.IGNORECASE,
)
_MAX_PHRASE_WORDS = 10


@functools.lru_cache(maxsize=8)
def _breaks(text: str) -> list[int]:
    """Where the text's sentences end (each break's index), once per text."""
    return [
        j for j, c in enumerate(text)
        if c in _SENTENCE_END and not (c == "." and text[j + 1:j + 2].isdigit())  # not "1.5"
    ]


def _sentence(text: str, i: int) -> tuple[int, int]:
    """The bounds of i's sentence: its first index and one past its end."""
    breaks = _breaks(text)
    k = bisect.bisect_left(breaks, i)
    start = breaks[k - 1] + 1 if k else 0
    return start, breaks[k] + 1 if k < len(breaks) else len(text)


# How far a phrase's context reaches: a task verb or an object further
# away than this isn't the phrase's (and the scan stays linear).
_REACH = 200


def _sentence_before(text: str, i: int) -> str:
    """The text of i's sentence before i, within _REACH."""
    return text[max(_sentence(text, i)[0], i - _REACH):i].lstrip()


def _asked(text: str, i: int) -> bool:
    """i's sentence is a question put to the student."""
    start, end = _sentence(text, i)
    return text[end - 1:end] == "?" and bool(_ASKED.match(text, start, end))


def _is_instruction(text: str, m: re.Match[str]) -> bool:
    """A show/prove verb the student is told to do."""
    if _asked(text, m.start()):
        return False
    before = _sentence_before(text, m.start())
    if _STORY_TO.search(before):
        return False
    return bool(_INSTRUCTION_BEFORE.search(before))


# "Do not round intermediate values … round to the nearest tenth": a
# rounded answer is asked for, so "do not round" is about the working.
_ROUNDED_ANSWER = re.compile(r"\bround\w*\b[^.;!?]{0,60}?\bto\s+(?:the\s+nearest|\d|two|three|one)\b",
                             re.IGNORECASE)
_ROUND_ONLY_WORKING = re.compile(r"\s*(?:any\s+|the\s+)?(?:until|intermediate|before|between|during|in\s+between)\b",
                                 re.IGNORECASE)


def _is_form(text: str, m: re.Match[str]) -> bool:
    """A form the ANSWER must take."""
    if "round" in m.group(0).lower():
        return not (_ROUND_ONLY_WORKING.match(text, m.end()) or _ROUNDED_ANSWER.search(text))
    return True


def _clean(question: str) -> str:
    text = _HINT.sub(" ", _NEGATED.sub(" ", " ".join(question.split())))
    # An optional instruction drops its whole sentence. Found with a
    # plain search, then widened: no scan from every position.
    spans = sorted({_sentence(text, m.start()) for m in _OPTIONAL.finditer(text)})
    if not spans:
        return text
    kept, at = [], 0
    for start, end in spans:
        kept.append(text[at:max(at, start)])
        at = max(at, end)
    return " ".join([*kept, text[at:]])


def _phrase(text: str, start: int, end: int) -> str:
    words = text[start:end].strip().split()
    return " ".join(words[:_MAX_PHRASE_WORDS]).rstrip(" ,")[:MAX_PHRASE_CHARS]


def _by_method(text: str, m: re.Match[str]) -> bool:
    before = _sentence_before(text, m.start())
    if _BY_NOT_A_METHOD.match(m.group(1)) or _FIGURE_VERB_BEFORE.search(before.rstrip()):
        return False
    if _PARTICIPLE_BEFORE.search(before):  # "the profit earned by selling 40 shirts"
        return False
    if _CHECKING.search(before) and _SUBSTITUTING.match(m.group(1)):
        return False  # "Check your answer by substituting": show_prove, not a method (Ben, Dec 17)
    return _told(before)


def _told(before: str) -> bool:
    """The student is told to do what follows: a task verb hands it to
    them, with no clause of the story's own in between."""
    task = None
    for task in _TASK_VERB.finditer(before):
        pass
    # "Prove that AM = MD using …", "Determine whether 85 is an outlier
    # using …": the that/whether-clause is the task's own object.
    after = re.sub(r"^\s*(?:that|whether|if)\b", "", before[task.end():]) if task is not None else ""
    return task is not None and not _STORY_CLAUSE.search(after)


def _use_object(text: str, m: re.Match[str]) -> int | None:
    """Where the method a "use …" names ends, when the student is told to
    use it and its head is a method."""
    before = _sentence_before(text, m.start())
    # An imperative "Use …" opens its sentence or clause ("…, then use");
    # a "using …" hangs off a task verb. A narrated one ("Maya solved it
    # using the quadratic formula") is the story's.
    if not (_CLAUSE_START.search(before) or _told(before)):
        return None
    # A parenthetical never ends the object: "the Hypotenuse-Leg (HL) theorem".
    window = text[m.end():min(_sentence(text, m.end())[1], m.end() + _REACH)]
    rest = re.sub(r"\([^()]*\)", lambda p: " " * len(p.group()), window)
    if _CHOICE.match(rest):
        return None
    stop = _OBJECT_END.search(rest)
    obj = rest[: stop.start() if stop else len(rest)]
    after = rest[len(obj):]
    # The problem's own data or earlier work, or a free choice: "the given
    # ratio", "the formula from part (b)", "a method of your choice",
    # "substitution or elimination".
    if re.search(r"\bgiven\b", obj, re.IGNORECASE) or _OWN_DATA_AFTER.match(after):
        return None
    # Its words, not the math it quotes ("the identity $\sin^2 + …$").
    head_part = re.sub(r"\$[^$]*\$?", " ", obj).strip()
    if _OWN_OBJECT.search(head_part):
        return None
    head_part = _TRAILING.sub("", head_part)
    words = re.findall(r"[A-Za-z][\w'-]*", head_part)
    head = words[-1].split("-")[-1] if words else ""
    unit_circle = len(words) > 1 and words[-2].lower() == "unit" and head.lower() == "circle"
    if not (_METHOD_KIND.match(head) or _ACRONYM.match(head) or unit_circle):
        return None
    if _DATA_KIND.match(head) and len(words) == 2 and words[0].lower() in ("the", "a", "an", "this"):
        return None  # "the ratio", "the inequality": the problem's own, unnamed
    alternatives = re.split(r"\s+or\s+", head_part)
    if len(alternatives) > 1 and all(
        (w := re.findall(r"[A-Za-z][\w'-]*", a)) and _METHOD_KIND.match(w[-1]) for a in alternatives
    ):
        return None  # a choice between methods
    end = m.end() + len(obj.rstrip())
    # The phrase names the method in full: "the Law of Sines", "the
    # properties of exponents".
    if (more := re.match(r"\s+of\s+[^.;:!?,()]{1,60}?(?=\s+(?:to|for|in|on|and|then)\s|[.;:!?,()]|$)",
                         text[end:end + _REACH])):
        end += more.end()
    return end


def _required_method(text: str) -> str | None:
    found: list[tuple[int, int]] = []
    for m in _BY_METHOD.finditer(text):
        if _by_method(text, m):
            stop = _OBJECT_END.search(text, m.end(), min(_sentence(text, m.end())[1], m.end() + _REACH))
            found.append((m.start(), stop.start() if stop else m.end()))
    for m in _USE_METHOD.finditer(text):
        if (end := _use_object(text, m)) is not None:
            found.append((m.start(), end))
    for start, end in sorted(found):
        if _asked(text, start) or _NEGATION_BEFORE.search(_sentence_before(text, start)):
            continue
        return _phrase(text, start, end)
    for m in _ADVERB_METHOD.finditer(text):
        if not _asked(text, m.start()):
            return m.group(1)
    return None


def _first(
    pattern: re.Pattern[str], text: str, *, skip: re.Pattern[str] | None = None,
    keep: Callable[[str, re.Match[str]], bool] | None = None,
) -> str | None:
    for m in pattern.finditer(text):
        if skip is not None and skip.search(text[max(0, m.start() - 20): m.end()]):
            continue
        if keep is not None and not keep(text, m):
            continue
        return _phrase(text, m.start(), m.end())
    return None


def keyword_requirements(question: str | None) -> list[MethodTag]:
    """The tags the keyword net finds in a question, in TAG_TYPES order."""
    if not question:
        return []
    text = _clean(question)
    found: dict[TagType, str | None] = {
        "no_solving": _first(_NO_SOLVING, text),
        "required_method": _required_method(text),
        "exact_form": _first(_EXACT_FORM, text, keep=_is_form),
        "show_prove": _first(_SHOW_PROVE, text, skip=_PROVE_IS_A_QUESTION, keep=_is_instruction),
    }
    return [
        MethodTag(type=t, phrase=p, source="keyword")
        for t in TAG_TYPES if (p := found[t])
    ]


# ── Stored shape ──


def normalize_tags(raw: Any, *, source: TagSource | None = None) -> list[MethodTag]:
    """Valid tags from anything (a model's output, a request, a stored
    value): known types only, a phrase trimmed to MAX_PHRASE_CHARS, one per
    type (the first wins), in TAG_TYPES order. `source` overrides each
    tag's own; otherwise an unknown source is dropped with its tag."""
    by_type: dict[TagType, MethodTag] = {}
    for t in raw if isinstance(raw, list) else []:
        if not isinstance(t, dict):
            continue
        kind, phrase = t.get("type"), t.get("phrase")
        src = source or t.get("source")
        if kind not in TAG_TYPES or src not in SOURCES or kind in by_type:
            continue
        phrase = " ".join(phrase.split())[:MAX_PHRASE_CHARS] if isinstance(phrase, str) else ""
        if kind == "required_method" and not phrase:
            continue  # the phrase IS the requirement
        by_type[kind] = MethodTag(type=kind, phrase=phrase, source=src)
    return [by_type[t] for t in TAG_TYPES if t in by_type]


class MethodTagIn(BaseModel):
    """A tag as the teacher sends it from the chips under the question."""

    type: TagType
    phrase: str = Field(default="", max_length=MAX_PHRASE_CHARS)

    @model_validator(mode="after")
    def _method_needs_its_phrase(self) -> MethodTagIn:
        self.phrase = " ".join(self.phrase.split())
        if self.type == "required_method" and not self.phrase:
            raise ValueError("A required method needs its wording")
        return self


def teacher_tags(requested: list[MethodTagIn], current: list[Any] | None) -> list[MethodTag]:
    """The tags a teacher's edit stores. A tag they kept as it was keeps
    who found it; a new or reworded one is theirs."""
    found_by = {
        (t.get("type"), t.get("phrase")): t.get("source")
        for t in current or [] if isinstance(t, dict)
    }
    return normalize_tags([
        {"type": t.type, "phrase": t.phrase, "source": found_by.get((t.type, t.phrase), "teacher")}
        for t in requested
    ])


# The definitions, applied to the AI's own words. Measured (Dec 2026, 3
# Haiku passes over 591 labeled questions): the model tags what the prompt
# excludes often enough to sink precision ("Explain your reasoning" as
# show_prove, "Write a two-column proof" or "by graphing" as a method,
# "using interval notation" as exact form). Its phrase is the question's
# own wording, so the same definitions the keyword net uses are checked on
# it, deterministically, before the tag is stored.
_AI_SHOW_PROVE = re.compile(
    r"\b(?:prove|proof|disprove|justify|justification|verify|show\s+(?!all\b|your\b)(?!(?:\w+\s+){0,1}(?:work|steps?|calculations?)\b)(?:\w+\s+){0,2}that|"
    r"demonstrate|confirm|establish|"
    r"support\s+your|argument|argue|reasons|back\s+up)\b"
    # checking a result is show_prove (Ben, Dec 17): "check your answer"
    r"|\bcheck\s+(?:[\w-]+\s+){0,3}(?:answers?|solutions?|results?|roots?)\b",
    re.IGNORECASE,
)
# Only what the photographed work can show is ever a method (Ben, Dec 17):
# never a physical tool or an unobservable condition.
_AI_UNOBSERVABLE = re.compile(
    r"\b(?:compass\w*|straightedge\w*|calculators?|rulers?|protractors?|mental\w*|partners?|"
    r"minutes?|seconds?|timer|technology|software|spreadsheets?|graphing\s+utilit\w*|manipulatives?|"
    r"tiles?)\b|\bin\s+your\s+head\b",
    re.IGNORECASE,
)
_AI_NOT_A_METHOD = re.compile(
    r"\b(?:graph\w*|sketch\w*|plot\w*|draw\w*|shad\w*|any|either|whichever|choice|cho(?:o)?se|neither|"
    r"data|table|information|given|notation)\b|\bwhich\s+method\b"
    # a writing format ("in slope-intercept form"), not a form used to work it
    r"|^\W*in\s+[\w\s-]*\bform\b"
    r"|\b(?:your|their)\s+(?:answer|value|result)s?\b",
    re.IGNORECASE,
)
# A proof's format ("Write a two-column proof") is not a method; one named
# inside it ("… using the definition of a midpoint") is.
_AI_PROOF_FORMAT = re.compile(r"^\W*(?:write|complete|give|provide)\b.*\bproof\b", re.IGNORECASE)
# … and "using a two-column proof" names only the format.
_AI_PROOF_FORMAT_ONLY = re.compile(
    r"^\W*(?:using|in|as|with)\s+(?:a|an|the)\s+(?:complete\s+)?[\w-]*\s*proof\W*$", re.IGNORECASE,
)
_AI_NOT_A_FORM = re.compile(
    r"\b(?:notation|fractions?|decimals?|round\w*|nearest|percent\w*|scientific)\b|\bin\s+the\s+form\b",
    re.IGNORECASE,
)
# … unless the format words say the answer must stay exact: "do not round",
# "not a decimal approximation", "in radical form".
_AI_EXACT = re.compile(
    r"\bexact\w*\b|\bradical\b|\bsimplest\b|\blowest\s+terms\b|\bterms\s+of\b"
    r"|\b(?:do\s+not|don'?t|not|no|without)\s+(?:\w+\s+){0,2}(?:round\w*|decimals?)\b",
    re.IGNORECASE,
)


def _flat(text: str) -> str:
    return " ".join(text.split()).lower()


def ai_tag_holds(tag: MethodTag, question: str) -> bool:
    """Whether an AI tag meets the definitions, judged on its own phrase:
    an instruction the student must follow (never one inside a hint, a
    waiver, or an optional sentence), of the kind its type names."""
    phrase = _flat(tag["phrase"])
    if not phrase:
        return False  # a restriction is quoted from the question
    cleaned = _flat(_clean(question))
    if phrase in _flat(question) and phrase not in cleaned:
        return False  # it sits in a hint, a waiver, or an optional sentence
    kind = tag["type"]
    spots = [m.start() for m in re.finditer(re.escape(phrase), cleaned)]
    at = spots[0] if spots else -1
    if spots and kind in ("show_prove", "required_method") and all(_asked(cleaned, i) for i in spots):
        return False  # "Is it possible to prove …?" asks; it doesn't require
    if kind == "show_prove":
        # Its own words must ask for a proof or a justification: "Explain
        # your reasoning" alone doesn't; "explain and justify" does, and
        # "explain why … is not a proof" doesn't (the proof is a noun).
        if phrase.startswith("explain"):
            return bool(re.search(r"\b(?:justify|reasons|and\s+(?:prove|verify|show\s+that))\b", phrase))
        return bool(_AI_SHOW_PROVE.search(phrase))
    if kind == "required_method":
        if _AI_PROOF_FORMAT.match(phrase) and not re.search(r"\b(?:using|by|with)\b", phrase):
            return False
        if _AI_PROOF_FORMAT_ONLY.match(phrase):
            return False
        if _AI_UNOBSERVABLE.search(phrase):
            return False  # a tool or a condition the work can't show
        if re.search(r"\b(?:substitut\w*|plugg?ing)\b", phrase) and at >= 0:
            start, end = _sentence(cleaned, at)
            if _CHECKING.search(cleaned[start:end]):
                return False  # checking by substituting is show_prove
        return not _AI_NOT_A_METHOD.search(phrase)
    if kind == "no_solving":
        # "mentally" / "in your head" alone is a condition, not a rule the
        # work shows; "without doing any algebra" is.
        return not (_AI_UNOBSERVABLE.search(phrase) and not re.search(
            r"\b(?:without|do\s+not|don'?t|rather\s+than|instead\s+of|inspection|looking)\b", phrase))
    if kind == "exact_form":
        # Simplifying as the whole task of its sentence or part ("Simplify
        # completely: …", "(a) Simplify: …", "Directions: Simplify …") is
        # not a form.
        # A sentence that is only "Simplify completely." after another task
        # ("Add 1/3 + 1/6. Simplify completely.") is the answer's form.
        start, end = _sentence(cleaned, at) if at >= 0 else (0, len(cleaned))
        lead = cleaned[start:at] if at >= 0 else cleaned
        rest = cleaned[at + len(phrase):end] if at >= 0 else ""
        on_its_object = rest.endswith(":") or bool(rest.rstrip(".!?;").strip())
        task = (
            bool(re.fullmatch(r"\W*(?:\(?[a-z0-9]{1,2}[).]\s*)?\W*", lead))
            and bool(re.match(r"(?:completely\s+|fully\s+)?simplify\b", phrase))
            and on_its_object
        )
        if re.search(r"\bexact\s+amount\b|\\?\$\s?\d|\b(?:dollars?|cents?|balance|interest)\b", phrase):
            return False  # money's "exact amount" is a value, not a form (Ben, Dec 17)
        return not task and (not _AI_NOT_A_FORM.search(phrase) or bool(_AI_EXACT.search(phrase)))
    return True


def combine_method_requirements(question: str | None, ai_tags: object) -> list[MethodTag]:
    """The stored tags: the keyword net's, plus each type only the AI found.

    A union, as `combine_requires_drawing` is an OR: a missed tag is
    invisible (work that ignores the restriction keeps full credit), a
    wrong one is a visible line the teacher removes in one click. Where
    both found a type, the net's phrase is kept: it is the question's
    own wording by construction. An AI tag must meet the definitions on
    its own phrase (`ai_tag_holds`); one whose phrase isn't in the question
    still counts (it may quote across a line break or LaTeX), but a
    required_method needs its phrase, which `normalize_tags` enforces.
    """
    keyword = keyword_requirements(question)
    have = {t["type"] for t in keyword}
    ai = [
        t for t in normalize_tags(ai_tags, source="ai")
        if t["type"] not in have and ai_tag_holds(t, question or "")
    ]
    return normalize_tags([*keyword, *ai])


# ── The AI call (its tags are added to the keyword net's) ──
#
# Like requires_drawing (api/core/drawing_requirement.py): set by AI when a
# problem is created, and again only when its question TEXT changes and no
# teacher has edited the tags. Generated and uploaded items get the tags
# free from the call that wrote or read the question
# (GENERATE_QUESTIONS_SCHEMA); regeneration from REGENERATE_QA_SCHEMA. Text
# nobody's AI call produced — a teacher's edit, an accepted Workshop
# rewrite — goes through this one small call, awaited inside the save and
# time-boxed; past the box the save keeps the keyword net's tags. Never
# called while grading: grading only reads the stored column.

logger = logging.getLogger(__name__)

# The drawing classifier's measured p95 was 0.66 s on the same model; this
# call returns a short list, so the same box applies.
_CLASSIFY_TIMEOUT_S = 3.0

_CLASSIFY_SYSTEM = load_prompt("method_requirements_classify")


async def _llm_method_requirements(question: str, *, user_id: str | None = None) -> list[MethodTag] | None:
    """One cheap classification call; None when it fails, answers oddly, or
    runs past the time box (it sits on a teacher's save)."""
    from api.core.llm_client import MODEL_CLASSIFY, LLMMode, call_claude_json
    from api.core.llm_schemas import METHOD_REQUIREMENTS_SCHEMA

    try:
        result = await asyncio.wait_for(call_claude_json(
            _CLASSIFY_SYSTEM,
            question,
            LLMMode.CLASSIFY_METHOD_REQUIREMENTS,
            tool_schema=METHOD_REQUIREMENTS_SCHEMA,
            model=MODEL_CLASSIFY,
            max_tokens=256,
            temperature=0.0,
            max_retries=1,
            user_id=user_id,
            prompt_ids=("method_requirements_classify",),
        ), timeout=_CLASSIFY_TIMEOUT_S)
    except Exception:  # noqa: BLE001 — the keyword net is the fallback
        logger.warning("method-requirements classification failed; using the keyword net", exc_info=True)
        return None
    tags = result.get("tags") if isinstance(result, dict) else None
    return normalize_tags(tags, source="ai") if isinstance(tags, list) else None


async def classify_method_requirements(question: str, *, user_id: str | None = None) -> list[MethodTag]:
    """The tags for question text no generation call wrote: one
    time-boxed AI call added to the keyword net, awaited inside the save
    so the response carries the final tags."""
    return combine_method_requirements(question, await _llm_method_requirements(question, user_id=user_id))
