"""The keyword net on the held-out question sets, as a floor.

Both sets were written and labeled by an agent from the type definitions
alone (docs/method-tags-accuracy.md). Set A was used to tune the net, set B
never was, so B's numbers are the honest ones. The floors are the numbers
measured when the net shipped: a change that tags worse fails here.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from api.core.method_requirements import TAG_TYPES, keyword_requirements

_DATA = Path(__file__).parent / "data"


def _counts(name: str) -> tuple[int, int, int]:
    tp = fp = fn = 0
    for x in json.loads((_DATA / name).read_text()):
        gold = {t["type"] for t in x["tags"]}
        got = {t["type"] for t in keyword_requirements(x["q"])}
        for t in TAG_TYPES:
            tp += t in got and t in gold
            fp += t in got and t not in gold
            fn += t in gold and t not in got
    return tp, fp, fn


@pytest.mark.parametrize(("name", "precision", "recall"), [
    ("method_tags_heldout_a.json", 0.99, 0.93),  # tuned on
    ("method_tags_heldout_b.json", 0.99, 0.76),  # never tuned on
])
def test_keyword_net_holds_its_measured_floor(name: str, precision: float, recall: float) -> None:
    tp, fp, fn = _counts(name)
    assert tp / (tp + fp) >= precision
    assert tp / (tp + fn) >= recall


@pytest.mark.parametrize("name", ["method_tags_heldout_a.json", "method_tags_heldout_b.json"])
def test_held_out_labels_quote_their_question(name: str) -> None:
    for x in json.loads((_DATA / name).read_text()):
        for t in x["tags"]:
            assert t["type"] in TAG_TYPES and t["phrase"] in x["q"]
