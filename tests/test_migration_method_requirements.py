"""wt1000110: backfill `method_requirements` with a frozen keyword net.

The frozen copy must tag exactly as the live net did when it was written,
so a fresh database and prod backfill identically. Checked on the shared
labeled corpus; the full upgrade/downgrade was also run on a seeded local
DB (PR body).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from api.core.method_requirements import keyword_requirements
from tests.harness.probes.method_tag_cases import TAGGED, UNTAGGED

_PATH = (
    Path(__file__).resolve().parent.parent
    / "api/alembic/versions/wt1000110_method_requirements.py"
)
_spec = importlib.util.spec_from_file_location("wt1000110", _PATH)
assert _spec and _spec.loader
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


@pytest.mark.parametrize("question", [q for q, _ in TAGGED] + UNTAGGED)
def test_frozen_net_matches_the_live_one(question: str) -> None:
    assert mig.keyword_requirements(question) == keyword_requirements(question)


def test_frozen_net_backfills_the_reported_problem() -> None:
    tags = mig.keyword_requirements(
        "Without solving, determine whether the system has one solution, no solution, "
        "or infinitely many solutions."
    )
    assert tags == [{"type": "no_solving", "phrase": "Without solving", "source": "keyword"}]


def test_an_undo_slot_gets_the_tags_of_its_own_words() -> None:
    """An edit made before the migration: undo restores the old words, so
    the slot must hold the old words' tags, not the new ones'."""
    tags, previous = mig.backfill("Without solving, decide how many solutions.", "Solve $x + 1 = 2$.")
    assert [t["type"] for t in tags] == ["no_solving"]
    assert previous == []
    assert mig.backfill("Prove it.", None)[1] is None
