"""MethodTagsProbe — the method-tags classifier call vs the keyword net vs truth.

A question's `method_requirements` are the keyword net's tags plus the AI
call's (api/core/method_requirements.py). This probe runs the real call
(`_llm_method_requirements`) over the labeled corpus the net's unit tests
use (method_tag_cases.py), gates the stored (combined) tags against the
labels, and reports the AI alone per case.

Its cassette (_cassettes/method_tags/) was WRITTEN BY HAND, not recorded:
each response is the case's label, so a $0 replay checks the wiring (the
call, its schema, the merge), not the model. Measuring the model is a paid
record: `HARNESS_LLM_MODE=record python -m tests.harness run --probe
method-tags` (Haiku, one call per labeled case, cents). Its entries carry
`"hand_written": true` until then.
"""

from __future__ import annotations

import os
from pathlib import Path

from api.core.method_requirements import _llm_method_requirements, combine_method_requirements, keyword_requirements
from tests.harness.probe import Probe
from tests.harness.probes.method_tag_cases import TAGGED, UNTAGGED
from tests.harness.types import CheckResult, GeneratedItem, HarnessContext

_CASSETTE_DIR = Path(__file__).resolve().parent.parent / "_cassettes" / "method_tags"


def _types(tags: list[dict[str, str]] | None) -> list[str]:
    return sorted(t["type"] for t in tags or [])


class MethodTagsProbe(Probe):
    name = "method-tags"
    needs_browser = False
    default_constraint = (
        "Labeled question phrasings: do the method-tags classification call and the "
        "keyword net agree with the labels?"
    )

    def relevant_paths(self) -> list[str]:
        return [
            "api/core/method_requirements.py",
            "api/core/prompts/method_requirements_classify.v1.txt",
            "tests/harness/probes/method_tags.py",
            "tests/harness/probes/method_tag_cases.py",
        ]

    def capability_spec(self) -> str:
        return (
            "Listing how a homework question restricts the way it must be answered, from "
            "four fixed tags (no_solving, required_method, exact_form, show_prove), each "
            "with the question's own wording."
        )

    async def generate(self, ctx: HarnessContext, constraint: str | None = None) -> list[GeneratedItem]:
        cases = list(TAGGED) + [(q, {}) for q in UNTAGGED]
        prev_dir = os.environ.get("HARNESS_CASSETTE_DIR")
        os.environ["HARNESS_CASSETTE_DIR"] = str(_CASSETTE_DIR)
        try:
            out = []
            for i, (q, truth) in enumerate(cases, 1):
                llm = await _llm_method_requirements(q)
                out.append(GeneratedItem(
                    id=f"tags-{i:03d}", label=f"[{','.join(sorted(truth)) or 'none'}] {q[:60]}",
                    problem_text=q, figure_svg=None, figure_spec=None,
                    raw={"question": q, "truth": sorted(truth), "llm": llm,
                         "keyword": keyword_requirements(q), "stored": combine_method_requirements(q, llm)},
                ))
            return out
        finally:
            if prev_dir is None:
                os.environ.pop("HARNESS_CASSETTE_DIR", None)
            else:
                os.environ["HARNESS_CASSETTE_DIR"] = prev_dir

    def deterministic_checks(self, item: GeneratedItem) -> list[CheckResult]:
        r = item.raw
        q = " ".join(r["question"].split()).lower()
        return [
            CheckResult(
                f"stored tags agree with the label ({_types(r['stored'])} vs {r['truth']})",
                _types(r["stored"]) == r["truth"],
                f"AI {_types(r['llm']) if r['llm'] is not None else None}, keyword {_types(r['keyword'])}",
            ),
            CheckResult(
                "AI alone agrees with the label",
                r["llm"] is not None and _types(r["llm"]) == r["truth"],
                f"AI {r['llm']}",
            ),
            CheckResult(
                "every AI phrase is the question's own wording",
                all(" ".join(t["phrase"].split()).lower() in q for t in r["llm"] or []),
                f"AI phrases {[t['phrase'] for t in r['llm'] or []]}",
            ),
        ]
