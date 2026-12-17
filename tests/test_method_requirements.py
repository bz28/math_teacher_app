"""The keyword net for question method tags, and the stored tag shape.

The corpus is shared with the AI classifier's probe
(tests/harness/probes/method_tag_cases.py) so both are judged on the same
labeled wording.
"""

from __future__ import annotations

import pytest

from api.core.method_requirements import keyword_requirements, normalize_tags
from tests.harness.probes.method_tag_cases import TAGGED, UNTAGGED


@pytest.mark.parametrize(("question", "expected"), TAGGED)
def test_tags_restrictions_with_their_own_wording(question: str, expected: dict[str, str]) -> None:
    tags = keyword_requirements(question)
    assert {t["type"] for t in tags} == set(expected)
    for t in tags:
        assert expected[t["type"]].lower() in t["phrase"].lower()
        # The phrase is the question's own wording, never a paraphrase.
        assert t["phrase"].lower() in " ".join(question.split()).lower()
        assert t["source"] == "keyword"


@pytest.mark.parametrize("question", UNTAGGED)
def test_leaves_non_restrictions_alone(question: str) -> None:
    assert keyword_requirements(question) == []


def test_empty_question_has_no_tags() -> None:
    assert keyword_requirements(None) == []
    assert keyword_requirements("") == []


def test_negation_only_drops_its_own_sentence() -> None:
    tags = keyword_requirements("You do not need to justify part (a). Prove that $AB = CD$.")
    assert [t["type"] for t in tags] == ["show_prove"]
    assert tags[0]["phrase"] == "Prove"


def test_a_waiver_stops_at_but() -> None:
    tags = keyword_requirements("You don't have to simplify, but prove that $AB = CD$.")
    assert [t["type"] for t in tags] == ["show_prove"]


def test_normalize_keeps_one_valid_tag_per_type_in_order() -> None:
    raw = [
        {"type": "show_prove", "phrase": "  prove ", "source": "ai"},
        {"type": "no_solving", "phrase": "without solving", "source": "keyword"},
        {"type": "show_prove", "phrase": "verify", "source": "ai"},  # second of a type
        {"type": "calculator", "phrase": "no calculator", "source": "ai"},  # unknown type
        {"type": "exact_form", "phrase": "exact", "source": "robot"},  # unknown source
        {"type": "required_method", "phrase": "", "source": "ai"},  # a method needs its phrase
        "junk",
    ]
    assert normalize_tags(raw) == [
        {"type": "no_solving", "phrase": "without solving", "source": "keyword"},
        {"type": "show_prove", "phrase": "prove", "source": "ai"},
    ]


def test_normalize_can_restamp_the_source_and_trims_long_phrases() -> None:
    out = normalize_tags([{"type": "required_method", "phrase": "x" * 500}], source="teacher")
    assert out == [{"type": "required_method", "phrase": "x" * 120, "source": "teacher"}]
    assert normalize_tags(None) == [] and normalize_tags({"type": "x"}) == []


@pytest.mark.parametrize("question", [
    "Explain why the two lines never meet.",  # (1) "explain" alone is not show_prove
    "Simplify: $\\dfrac{6x^2}{9x}$",  # (2) simplifying as the whole task is not exact_form
    "Write your answer as a fraction.",  # (3) an answer format is not exact_form
    "Round your answer to the nearest tenth.",
    "Find $QT$. Hint: use the Pythagorean theorem.",  # (4) a hint never requires a method
    "Find $QT$. (Hint: first prove the triangles congruent using SAS.)",
])
def test_the_four_confirmed_definitions(question: str) -> None:
    """Confirmed with Ben (Dec 2026); the classifier prompt says the same."""
    assert keyword_requirements(question) == []


def test_a_waiver_ends_with_its_clause() -> None:
    tags = keyword_requirements("You may use a calculator and justify your answer.")
    assert [t["type"] for t in tags] == ["show_prove"]


@pytest.mark.parametrize("question", [
    "You do not need to justify, prove, or verify your answer.",
    "You don't need to show that it works, or prove it.",
    "You do not need to simplify, or rationalize the denominator.",
])
def test_a_waiver_covers_every_verb_it_lists(question: str) -> None:
    assert keyword_requirements(question) == []


@pytest.mark.parametrize(("question", "types"), [
    # (b) checking an answer is show_prove, never a required method (Ben, Dec 17)
    ("Solve $2x + 3 = 11$. Check your answer by substituting it into the equation.", ["show_prove"]),
    ("Solve $x^2 = 9$, then verify your solutions by substitution.", ["show_prove"]),
    ("Confirm that the point $(2, 5)$ lies on the line $3x - y = 1$ by substitution.", ["show_prove"]),
    ("Solve $\\sqrt{x + 7} = x - 5$ by squaring both sides. Check for extraneous solutions.",
     ["required_method", "show_prove"]),
    # … while a method named for proving an identity stays one
    ("Verify the identity $\\sin^2 x + \\cos^2 x = 1$ by transforming the left side.",
     ["required_method", "show_prove"]),
    # (c) "the exact amount" of money is not a form (Ben, Dec 17)
    ("Find the exact amount in the account after 5 years at 4% interest.", []),
    # Only what the work can show: tools and unobservable conditions are never a method (Ben, Dec 17)
    ("Describe, step by step, how you would use a compass and straightedge to construct a parallel line.", []),
    ("Using a compass and straightedge, construct the perpendicular bisector of $\\overline{AB}$.", []),
    ("Use a protractor to measure each angle.", []),
    ("Use a graphing calculator to find the zeros.", []),
    ("Mentally compute $25 \\times 12$.", []),
    ("Work with a partner to estimate the answer in your head.", []),
    ("You have 10 minutes. Find all the solutions.", []),
])
def test_bens_decisions_of_dec_17(question: str, types: list[str]) -> None:
    assert [t["type"] for t in keyword_requirements(question)] == types
