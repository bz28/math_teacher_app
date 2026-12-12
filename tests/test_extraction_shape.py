"""The reader's final answers reach storage in the schema's shape.

Prod, Nov–Dec 2026: the reader wrote some final answers with the step
fields (`latex`, `plain_english`) instead of `answer_latex` /
`answer_plain`. The student's own submission endpoint validates the
reading against `ExtractionOut`, so it answered 500 for those five
submissions and the homework page came up blank: students looking back
at graded work before a midterm couldn't open it. The shapes below are
the ones found in prod.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path
from typing import Any

import pytest

from api.core import integrity_ai, photo_store
from api.core.extraction_shape import normalize_extraction, normalize_final_answer
from api.schemas.extraction import ExtractionOut
from tests.conftest import PAGE_PNG

pytestmark = pytest.mark.anyio

# The shapes prod stored.
STEP_FIELDS_ONLY = {"problem_position": 1, "page_index": 1, "latex": "x=17", "plain_english": "x = 17"}
LATEX_FOR_ANSWER_LATEX = {"problem_position": 2, "page_index": 1, "latex": "\\text{ASA}", "answer_plain": "ASA"}
WELL_FORMED = {"problem_position": 3, "answer_latex": "119^\\circ", "answer_plain": "119°", "page_index": None}


def _reading(*answers: dict[str, Any]) -> dict[str, Any]:
    return {"steps": [], "final_answers": list(answers), "visual_work": [], "confidence": 0.9}


def test_step_field_names_become_the_answer_fields() -> None:
    assert normalize_final_answer(STEP_FIELDS_ONLY) == {
        "problem_position": 1, "page_index": 1, "answer_latex": "x=17", "answer_plain": "x = 17",
    }
    assert normalize_final_answer(LATEX_FOR_ANSWER_LATEX) == {
        "problem_position": 2, "page_index": 1, "answer_latex": "\\text{ASA}", "answer_plain": "ASA",
    }


def test_a_well_formed_answer_is_left_as_it_is() -> None:
    assert normalize_final_answer(WELL_FORMED) == WELL_FORMED


def test_a_missing_field_with_no_stand_in_is_empty() -> None:
    assert normalize_final_answer({"problem_position": 1, "answer_plain": "7"}) == {
        "problem_position": 1, "answer_plain": "7", "answer_latex": "",
    }


def test_every_prod_shape_validates_once_normalized() -> None:
    raw = _reading(STEP_FIELDS_ONLY, LATEX_FOR_ANSWER_LATEX, WELL_FORMED)
    with pytest.raises(ValueError):
        ExtractionOut.model_validate(raw)
    ExtractionOut.model_validate(normalize_extraction(raw))


async def test_the_reader_normalizes_what_the_model_returns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every caller (turn-in, retake, teacher regrade) stores what
    `extract_student_work_from_pages` returns — so the shape is fixed there."""
    photo_store.set_backend(photo_store.LocalBackend(root=tmp_path, base_url="http://test", secret="s"))
    try:
        stored = await photo_store.store_pages(uuid.uuid4(), [{"data": PAGE_PNG, "media_type": "image/png"}])

        async def fake_vision(*_: Any, **__: Any) -> dict[str, Any]:
            return _reading(STEP_FIELDS_ONLY, WELL_FORMED)

        monkeypatch.setattr(integrity_ai, "call_claude_vision", fake_vision)
        result = await integrity_ai.extract_student_work_from_pages(stored)
    finally:
        photo_store.set_backend(None)
    ExtractionOut.model_validate(result)
    assert result["final_answers"][0]["answer_latex"] == "x=17"


def test_the_backfill_applies_the_same_rule() -> None:
    """Migration fx1000108 inlines the rule; it must not drift from it."""
    path = Path(__file__).parents[1] / "api/alembic/versions/fx1000108_final_answer_shape.py"
    spec = importlib.util.spec_from_file_location("fx1000108", path)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    for fa in (STEP_FIELDS_ONLY, LATEX_FOR_ANSWER_LATEX, WELL_FORMED, {"problem_position": 4}):
        assert migration._fixed(fa) == normalize_final_answer(fa)
