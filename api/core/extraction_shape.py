"""Hold the reader's final answers to the shape everything downstream reads.

The extraction tool schema (`INTEGRITY_EXTRACT_SCHEMA`) asks for
`answer_latex` + `answer_plain` on every final answer, but the call isn't
strict, and the reader sometimes writes a final answer with the STEP
fields instead — `latex` / `plain_english` — or leaves one of the pair
out. Five prod submissions (Nov–Dec 2026) were stored that way, and the
student's own submission endpoint, which validates against
`ExtractionOut`, answered 500 for every one of them: the homework page
showed nothing, so a student looking back at graded work found it blank,
and the grader read "(no answer)" for an answer the reader had found.

So the reader's output is normalized once, where it's produced, before
anything stores or reads it; migration fx1000108 put the stored rows into
the same shape.
"""

from __future__ import annotations

from typing import Any

# A final answer's field ← the step field the reader sometimes uses instead.
_RENAMES = (("answer_latex", "latex"), ("answer_plain", "plain_english"))


def normalize_final_answer(fa: dict[str, Any]) -> dict[str, Any]:
    """One final answer with both `answer_latex` and `answer_plain` set
    (empty string when the reader gave neither name for it)."""
    out = dict(fa)
    for field, stray in _RENAMES:
        stray_value = out.pop(stray, None)
        if not isinstance(out.get(field), str):
            out[field] = stray_value if isinstance(stray_value, str) else ""
    return out


def normalize_extraction(extraction: dict[str, Any]) -> dict[str, Any]:
    """The extraction with every final answer in the schema's shape."""
    answers = extraction.get("final_answers")
    if not isinstance(answers, list):
        return extraction
    return {
        **extraction,
        "final_answers": [
            normalize_final_answer(fa) if isinstance(fa, dict) else fa for fa in answers
        ],
    }
