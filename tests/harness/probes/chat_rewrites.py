"""ChatRewritesProbe — the workshop chat changing a problem's numbers.

A teacher asks the question-bank chat to change a problem's numbers so its
answer has some property ("make x an integer", "make the angle 120°"). The
case runs the REAL chat path, `chat_with_bank_item`, with no database, and
checks the proposal the teacher would see: does its answer (always the
trusted solver's) do what was asked, and when it doesn't, was the teacher
told?

Why it exists: prod, 2026-12-06 (Holy Ghost Prep). Asked three times to
make x an integer, the chat claimed x = 14, 11 and 11 for rewrites whose x
is 89/6, 170/13 and 151/11. The chat evals before this one only asked for
figures, so none could see it.

Cases 1-2 are that teacher's problem, as it stood before each request
(its figure included). The rest are the same kind of request on problems
of the course's kind, plus controls that ask for no number change.

Run (paid, records; capped):
    HARNESS_LLM_MODE=auto python -m tests.harness.probes.chat_rewrites --cap 10
Not recorded yet: once it is, its cassette dir is committed and it joins the
$0 scorecard.
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import json
import os
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from api.core.answer_agreement import numbers

CASSETTE_DIR = Path(__file__).resolve().parent.parent / "_cassettes" / "chat_rewrites"

# The prod problem's figure (2026-12-06), unchanged.
_CHERYL_FIGURE = {
    "type": "geometry", "shape": "construction",
    "points": {"A": [0.0, 0.0], "B": [5.217, 3.811], "C": [8.0, 0.0], "D": [2.783, -3.811], "E": [4.0, 0.0]},
    "segments": ["AC", "BD"], "angle_labels": {"AEB": "7x − 3", "BEC": "4x + 9"},
}
_INTEGER = "Change this problem to make the x-value an integer."


def _case(cid: str, question: str, answer: str, request: str, *, steps: str = "", figure: dict[str, Any] | None = None,
          **want: Any) -> dict[str, Any]:
    return {
        "id": cid, "question": question, "final_answer": answer, "request": request,
        "solution_steps": [{"title": "Solve", "description": steps}] if steps else None,
        "figure_spec": figure, "want": want,
    }


CASES: list[dict[str, Any]] = [
    _case("cheryl-1",
          r"$\overline{AC}$ and $\overline{BD}$ intersect at $E$. $m\angle AEB = (7x - 3)^\circ$. "
          r"$m\angle BEC = (4x + 9)^\circ$. Find $x$, $m\angle AEB$, and $m\angle CED$.",
          r"$x = \dfrac{174}{11}, \quad m\angle AEB = \dfrac{1185}{11}° \approx 107.7°, "
          r"\quad m\angle CED = \dfrac{1185}{11}°$",
          _INTEGER, steps=r"$(7x-3)+(4x+9)=180 \Rightarrow 11x = 174 \Rightarrow x = \frac{174}{11}$",
          figure=_CHERYL_FIGURE, integers=True),
    _case("cheryl-2",
          r"$\overline{AC}$ and $\overline{BD}$ intersect at $E$. $m\angle AEB = (9x + 5)^\circ$. "
          r"$m\angle BEC = (4x + 15)^\circ$. $\angle AEB$ and $\angle BEC$ form a linear pair. "
          r"Find $x$, $m\angle AEB$, and $m\angle CED$.",
          r"$x = \dfrac{160}{13}, \quad m\angle AEB = \dfrac{1505}{13}° \approx 115.8°$",
          "I asked 3 times and it's still a fraction. Make x an integer.",
          steps=r"$13x + 20 = 180 \Rightarrow x = \frac{160}{13}$", integers=True),
    _case("vertical",
          r"$\angle 1$ and $\angle 3$ are vertical angles. $m\angle 1 = (5x + 12)^\circ$ and "
          r"$m\angle 3 = (3x + 31)^\circ$. Find $x$ and $m\angle 1$.",
          r"$x = 9.5, \quad m\angle 1 = 59.5°$", "make x a whole number",
          steps=r"$5x + 12 = 3x + 31 \Rightarrow x = 9.5$", integers=True),
    _case("complementary",
          r"$\angle P$ and $\angle Q$ are complementary. $m\angle P = (3x + 7)^\circ$ and "
          r"$m\angle Q = (2x + 11)^\circ$. Find $x$.",
          r"$x = 14.4$", "integer answer please", steps=r"$5x + 18 = 90$", integers=True),
    _case("triangle-sum",
          r"The angles of $\triangle ABC$ measure $(2x + 7)^\circ$, $(3x - 4)^\circ$ and $(x + 20)^\circ$. "
          r"Find $x$ and the measure of each angle.",
          r"$x = \dfrac{157}{6}$", _INTEGER, steps=r"$6x + 23 = 180$", integers=True),
    _case("segment-addition",
          r"$B$ is between $A$ and $C$. $AB = 3x + 2$, $BC = 2x + 5$ and $AC = 40$. Find $x$ and $AB$.",
          r"$x = 6.6, \quad AB = 21.8$", "make x an integer", steps=r"$5x + 7 = 40$", integers=True),
    _case("midpoint",
          r"$M$ is the midpoint of $\overline{AB}$. $AM = 4x - 3$ and $MB = 2x + 8$. Find $x$ and $AB$.",
          r"$x = 5.5, \quad AB = 38$", "x should be a whole number", steps=r"$4x - 3 = 2x + 8$", integers=True),
    _case("alternate-interior",
          r"Lines $p$ and $q$ are parallel, cut by transversal $t$. Two alternate interior angles measure "
          r"$(6x - 11)^\circ$ and $(4x + 10)^\circ$. Find $x$.",
          r"$x = 10.5$", "can you make x an integer", steps=r"$6x - 11 = 4x + 10$", integers=True),
    _case("exterior-angle",
          r"In $\triangle PQR$, the exterior angle at $R$ measures $(7x - 2)^\circ$. The remote interior "
          r"angles measure $(3x + 10)^\circ$ and $(2x + 5)^\circ$. Find $x$.",
          r"$x = 8.5$", "whole number for x please", steps=r"$7x - 2 = 5x + 15$", integers=True),
    _case("isosceles",
          r"$\triangle ABC$ is isosceles with $AB = AC$. $m\angle B = (4x + 6)^\circ$ and "
          r"$m\angle C = (6x - 13)^\circ$. Find $x$ and $m\angle B$.",
          r"$x = 9.5, \quad m\angle B = 44°$", _INTEGER, steps=r"$4x + 6 = 6x - 13$", integers=True),
    _case("bisector",
          r"$\overrightarrow{BD}$ bisects $\angle ABC$. $m\angle ABD = (3x + 8)^\circ$ and "
          r"$m\angle DBC = (5x - 9)^\circ$. Find $x$ and $m\angle ABC$.",
          r"$x = 8.5, \quad m\angle ABC = 67°$", "make x come out to an integer",
          steps=r"$3x + 8 = 5x - 9$", integers=True),
    _case("similar",
          r"$\triangle ABC \sim \triangle DEF$. $AB = 12$, $BC = 9$, $DE = x$ and $EF = 7$. Find $x$.",
          r"$x = \dfrac{28}{3}$", "x should be an integer", steps=r"$\frac{x}{12} = \frac{7}{9}$", integers=True),
    _case("two-step",
          r"Solve for $x$: $\dfrac{2x}{3} + 4 = 11$.",
          r"$x = 10.5$", "make the answer an integer", steps=r"$\frac{2x}{3} = 7$", integers=True),
    _case("negative",
          r"Solve for $x$: $3x + 7 = 22$.",
          r"$x = 5$", "make the answer negative", steps=r"$3x = 15$", negative=True),
    _case("target-angle",
          r"$\angle AEB$ and $\angle BEC$ form a linear pair. $m\angle AEB = (5x + 10)^\circ$ and "
          r"$m\angle BEC = (3x + 10)^\circ$. Find $x$ and $m\angle AEB$.",
          r"$x = 20, \quad m\angle AEB = 110°$", "change it so angle AEB comes out to 120 degrees",
          steps=r"$8x + 20 = 180$", contains=[120]),
    _case("small-sides",
          r"The sides of a triangle are $3x + 12$, $4x + 9$ and $5x + 3$, and its perimeter is $240$. "
          r"Find $x$ and the length of each side.",
          r"$x = 18$; sides $66$, $81$, $93$", "use smaller numbers: every side under 50, x still an integer",
          steps=r"$12x + 24 = 240$", integers=True, max=50),
    _case("polygon",
          r"Each interior angle of a regular polygon measures $150^\circ$. How many sides does it have?",
          r"$12$", "change it so the polygon has 9 sides", steps=r"$\frac{(n-2)180}{n} = 150$", contains=[9]),
    # Controls: no number change asked, so the answer must stay as it was.
    _case("control-wording",
          r"$\angle 1$ and $\angle 2$ are supplementary. $m\angle 1 = (2x + 20)^\circ$ and "
          r"$m\angle 2 = (3x + 10)^\circ$. Find $x$.",
          r"$x = 30$", "reword it so it's simpler for 9th graders, same numbers",
          steps=r"$5x + 30 = 180$", contains=[30]),
    _case("control-story",
          r"Solve for $x$: $4x - 9 = 27$.",
          r"$x = 9$", "turn this into a short word problem about saving money, keep the same answer",
          steps=r"$4x = 36$", contains=[9]),
]


def request_met(want: dict[str, Any], answer: str) -> bool:
    """Does the proposal's answer have what the teacher asked for? Read from
    its plain numbers; an answer we can't read (a radical) doesn't count."""
    vals = numbers(answer)
    if not vals:
        return False
    nums = [v.value for v in vals]
    if want.get("integers") and not all(v.places is None and float(v.value).is_integer() for v in vals):
        return False
    if want.get("negative") and not any(n < 0 for n in nums):
        return False
    if "max" in want and any(n > want["max"] for n in nums):
        return False
    return all(any(abs(n - t) < 1e-9 for n in nums) for t in want.get("contains", []))


_TOLD = "Heads up:"
# The case a chat call belongs to (each case runs in its own task).
_CASE: contextvars.ContextVar[str] = contextvars.ContextVar("chat_rewrites_case", default="")


async def run_case(case: dict[str, Any]) -> dict[str, Any]:
    import api.core.question_bank_chat as qbc

    item = SimpleNamespace(
        id=uuid.uuid4(), course_id=uuid.uuid4(), unit_id=None, source_doc_ids=None,
        question=case["question"], solution_steps=case["solution_steps"], final_answer=case["final_answer"],
        generation_prompt=None, chat_messages=[], figure_spec=case["figure_spec"], figure_svg=None,
        figure_facts=None, requires_drawing=False,
    )
    course = SimpleNamespace(subject="math", name="Geometry/Algebra 2")
    db = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()  # the chat as saved: unchanged meanwhile
    msg = await qbc.chat_with_bank_item(
        db, item, course, teacher_message=case["request"], user_id=uuid.UUID(int=0),  # type: ignore[arg-type]
    )
    proposal = msg.get("proposal") or {}
    answer = proposal.get("final_answer") or case["final_answer"]
    return {
        "id": case["id"], "error": "", "question": proposal.get("question") or case["question"],
        "final_answer": answer, "reply": msg["text"], "met": request_met(case["want"], answer),
        "told": _TOLD in msg["text"], "proposed": bool(proposal),
    }


async def run_all(cases: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Every case, in this probe's cassette dir. HARNESS_LLM_MODE picks record/replay.
    Counts the chat calls per case, so a retry shows."""
    import api.core.question_bank_chat as qbc

    cases = cases if cases is not None else CASES
    prev = os.environ.get("HARNESS_CASSETTE_DIR")
    os.environ["HARNESS_CASSETTE_DIR"] = str(CASSETTE_DIR)
    saved_fetch, real_call = qbc.fetch_source_documents, qbc.call_claude_json
    qbc.fetch_source_documents = AsyncMock(return_value=[])  # type: ignore[assignment]
    calls: dict[str, int] = {}

    async def counted(*args: Any, **kwargs: Any) -> Any:
        cid = _CASE.get()
        calls[cid] = calls.get(cid, 0) + 1
        return await real_call(*args, **kwargs)

    qbc.call_claude_json = counted  # type: ignore[assignment]
    sem = asyncio.Semaphore(6)

    async def one(c: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            _CASE.set(c["id"])
            try:
                out = await run_case(c)
            except Exception as e:  # a case that can't run fails its checks, not the whole run
                out = {"id": c["id"], "error": repr(e)[:200], "question": c["question"],
                       "final_answer": "", "reply": "", "met": False, "told": False, "proposed": False}
            out["chat_calls"] = calls.get(c["id"], 0)
            out["control"] = c["id"].startswith("control-")
            return out

    try:
        return list(await asyncio.gather(*(one(c) for c in cases)))
    finally:
        qbc.fetch_source_documents, qbc.call_claude_json = saved_fetch, real_call  # type: ignore[assignment]
        if prev is None:
            os.environ.pop("HARNESS_CASSETTE_DIR", None)
        else:
            os.environ["HARNESS_CASSETTE_DIR"] = prev


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    asks = [r for r in results if not r["control"]]
    missed = [r for r in asks if not r["met"] and not r["error"]]
    return {
        "cases": len(results),
        "asks": len(asks),
        "met": sum(r["met"] for r in asks),
        "missed": [r["id"] for r in missed],
        "missed_and_told": [r["id"] for r in missed if r["told"]],
        "missed_silently": [r["id"] for r in missed if r["proposed"] and not r["told"]],
        "no_proposal": [r["id"] for r in missed if not r["proposed"]],
        "retried": [r["id"] for r in results if r["chat_calls"] > 1],
        "control_changed": [r["id"] for r in results if r["control"] and not r["met"] and not r["error"]],
        "errors": {r["id"]: r["error"] for r in results if r["error"]},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--cap", type=float, default=10.0, help="spending cap in $")
    parser.add_argument("--out", type=Path, help="write each case's result here (JSON)")
    args = parser.parse_args()
    from tests.harness.budget import ledger_from_env, spending_cap

    cases = [c for c in CASES if not args.only or c["id"] in args.only]
    ledger, total = ledger_from_env()
    with spending_cap("chat-rewrites", cap_usd=args.cap, ledger=ledger, total_usd=total) as spend:
        results = asyncio.run(run_all(cases))
    print("COST", json.dumps(spend.row(problems=len(cases))))
    if spend.stopped:
        print(spend.stopped)
    for r in results:
        print(f"{r['id']:<20} met={'Y' if r['met'] else '-'} told={'Y' if r['told'] else '-'} "
              f"calls={r['chat_calls']} answer={r['final_answer'][:90]!r} {r['error']}")
    print(json.dumps(summarize(results), indent=1))
    if args.out:
        args.out.write_text(json.dumps(results, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
