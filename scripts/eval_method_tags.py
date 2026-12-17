"""Score the question method taggers against labeled questions.

Two kinds of labeled set:
  * a question export plus two independent label files: gold is where the
    labelers agree, and each disagreement is listed for a person to settle
    (the prod bank is labeled this way; its questions and labels stay out
    of the repo);
  * a self-labeled set, each item {id, q, tags} (the held-out sets in
    tests/data/method_tags_heldout_*.json, written by an agent from the
    type definitions alone, never tuned on).

Scores the keyword net alone at $0. With --ai-passes N it also runs the
AI call (Haiku, PAID: about $0.0015 a question per pass) N times and
scores the AI alone, the stored union, run-to-run tag flips, and phrase
capture (the AI's phrase is the question's own wording).

USAGE
  python -m scripts.eval_method_tags --set tests/data/method_tags_heldout_b.json
  python -m scripts.eval_method_tags --questions q.json --labels a.json b.json
  python -m scripts.eval_method_tags --set … --ai-passes 3          # PAID
Labels: [{id, tags: [{type, phrase}]}]; questions: [{id, q}].
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Iterable, Mapping
from typing import Any

from api.core.method_requirements import TAG_TYPES, combine_method_requirements, keyword_requirements

Tags = dict[str, str]  # type -> phrase


def _tags(raw: Iterable[Mapping[str, Any]] | None) -> Tags:
    return {t["type"]: t.get("phrase") or "" for t in raw or []}


def load(args: argparse.Namespace) -> tuple[dict[str, str], dict[str, Tags], list[tuple[str, str, str, str]]]:
    """Questions by id, gold tags by id, and labeler disagreements."""
    questions: dict[str, str] = {}
    gold: dict[str, Tags] = {}
    disagreements: list[tuple[str, str, str, str]] = []
    for path in args.set or []:
        for x in json.load(open(path)):
            questions[x["id"]], gold[x["id"]] = x["q"], _tags(x["tags"])
    if args.questions:
        a, b = ({x["id"]: _tags(x["tags"]) for x in json.load(open(p))} for p in args.labels)
        for x in json.load(open(args.questions)):
            i = x["id"]
            questions[i] = x["q"]
            gold[i] = {t: a[i][t] for t in TAG_TYPES if t in a[i] and t in b[i]}
            for t in TAG_TYPES:
                if (t in a[i]) != (t in b[i]):
                    disagreements.append((i, t, a[i].get(t, "-"), b[i].get(t, "-")))
    return questions, gold, disagreements


def score(name: str, predicted: dict[str, Tags], gold: dict[str, Tags],
          skip: set[tuple[str, str]]) -> list[str]:
    """Markdown rows: precision and recall per type and overall."""
    rows = []
    for t in (*TAG_TYPES, "all"):
        tp = fp = fn = 0
        for i, g in gold.items():
            for tt in TAG_TYPES if t == "all" else (t,):
                if (i, tt) in skip:
                    continue
                hit, want = tt in predicted[i], tt in g
                tp += hit and want
                fp += hit and not want
                fn += want and not hit
        p = f"{100 * tp / (tp + fp):.1f}%" if tp + fp else "-"
        r = f"{100 * tp / (tp + fn):.1f}%" if tp + fn else "-"
        rows.append(f"| {name} | {t} | {tp + fn} | {tp} | {fp} | {fn} | {p} | {r} |")
    return rows


def phrase_capture(predicted: dict[str, Tags], questions: dict[str, str], gold: dict[str, Tags]) -> str:
    """required_method phrases that are the question's own wording and
    overlap the gold phrase."""
    n = ok = 0
    for i, g in gold.items():
        if "required_method" in g and "required_method" in predicted[i]:
            n += 1
            p = " ".join(predicted[i]["required_method"].split()).lower()
            q = " ".join(questions[i].split()).lower()
            want = g["required_method"].lower()
            ok += bool(p) and p in q and (p in want or want in p)
    return f"{ok}/{n}"


async def ai_passes(questions: dict[str, str], passes: int) -> list[dict[str, Tags | None]]:
    from api.core.method_requirements import _llm_method_requirements

    sem = asyncio.Semaphore(8)

    async def one(q: str) -> Tags | None:
        async with sem:
            got = await _llm_method_requirements(q)
            return None if got is None else _tags(got)

    out = []
    for _ in range(passes):
        ids = list(questions)
        got = await asyncio.gather(*(one(questions[i]) for i in ids))
        out.append(dict(zip(ids, got, strict=True)))  # None = the call failed
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", nargs="*", help="self-labeled sets [{id, q, tags}]")
    ap.add_argument("--questions", help="question export [{id, q}]")
    ap.add_argument("--labels", nargs=2, metavar=("A", "B"), help="two independent label files")
    ap.add_argument("--ai-passes", type=int, default=0, help="PAID: run the AI call this many times")
    args = ap.parse_args()
    questions, gold, disagreements = load(args)
    skip = {(i, t) for i, t, _, _ in disagreements}
    keyword = {i: _tags(keyword_requirements(q)) for i, q in questions.items()}
    lines = ["| tagger | type | gold+ | tp | fp | fn | precision | recall |", "|---|---|---|---|---|---|---|---|"]
    lines += score("keyword net", keyword, gold, skip)
    if args.ai_passes:
        runs = asyncio.run(ai_passes(questions, args.ai_passes))
        # A failed call is not "no tags": its question leaves the AI scores.
        answered = [i for i in questions if all(r[i] is not None for r in runs)]
        failed = len(questions) - len(answered)
        ai = {i: runs[0][i] or {} for i in answered}
        sub = {i: gold[i] for i in answered}
        lines += score("AI (pass 1)", ai, sub, skip)
        stored = {i: _tags(combine_method_requirements(questions[i], [
            {"type": t, "phrase": p} for t, p in ai[i].items()])) for i in answered}
        lines += score("stored (union)", stored, sub, skip)
        flips = sum(
            1 for i in answered for t in TAG_TYPES
            if len({t in (r[i] or {}) for r in runs}) > 1
        )
        decisions = max(1, len(answered) * len(TAG_TYPES))
        lines.append(f"\nAI calls failed (left out of the AI rows): {failed} questions")
        lines.append(f"AI tag flips across {args.ai_passes} passes: {flips}/{decisions} "
                     f"type decisions ({100 * flips / decisions:.2f}%)")
        lines.append(f"AI required_method phrase capture: {phrase_capture(ai, questions, sub)}")
    lines.append(f"Keyword required_method phrase capture: {phrase_capture(keyword, questions, gold)}")
    if disagreements:
        lines.append(f"\nLabeler disagreements ({len(disagreements)}), left out of the scores:")
        lines += [f"- {i} {t}: A={a!r} B={b!r}" for i, t, a, b in disagreements]
    print("\n".join(lines))


if __name__ == "__main__":
    main()
