"""GradingProbe — tests AI grading QUALITY against a hand-labeled golden set.

The grader (`api/core/grading_ai.grade_submission_with_ai`) is deliberately NOT
given the worked solution. It sees only the question, the teacher's final answer
+ rubric, and the student's extracted work — then judges that work on its own
merits. That design avoids biasing the grade toward one canonical method, but it
makes a quality question unavoidable: does an evaluate-on-merits grader (a)
accept a *valid alternative method* without penalty, and (b) still catch
*broken/fabricated work* that happens to land on the right answer?

This probe answers both with a small set of UNAMBIGUOUS, hand-labeled cases. Each
case is a (problem, synthetic extraction, expected score_status) triple spanning
a five-way matrix:

  (a) clean correct, standard method          → "full"
  (b) correct via a DIFFERENT valid method    → "full"   (the bias test)
  (c) right answer but broken/circular work   → partial/zero (catch-wrong-work)
  (d) right method, one arithmetic slip        → "partial"
  (e) plainly wrong / blank                    → "zero"
  (f) required method / drawing / restriction (by graphing, using elimination,
      without solving, exact form)
                                               → partial when skipped, full when done
  (h) a valid theorem other than the answer key's → "full"; an invalid one, or
      skipping a theorem the question names     → "partial"

The probe runs `grade_submission_with_ai` on each case and passes the case when
the returned `score_status` lands in that case's accepted set (a near-match
policy: (c) accepts {partial, zero} because either is a correct rejection of
bad work). Every call is cassette-cached, so the regression replay is $0.

No browser, no app endpoint: grading is a pure function of (extraction, problems,
rubric), so `generate()` calls the grader directly. `GOLDEN_CASES` + `grade_case`
are module-level so an out-of-band A/B + determinism measurement can reuse the
exact same labeled set (see the docstring on grade_case).
"""

from __future__ import annotations

from typing import Any

from api.core.grading_ai import (
    _bucket_steps_by_position,
    _build_breakdown,
    grade_submission_with_ai,
)
from tests.harness.probe import Probe
from tests.harness.probes.grading_cases import CORE_CASES, PROBLEM_POINTS, GradingCase
from tests.harness.probes.grading_cases_methods import METHOD_CASES
from tests.harness.types import CheckResult, GeneratedItem, HarnessContext

GOLDEN_CASES: list[GradingCase] = CORE_CASES + METHOD_CASES


async def grade_case(case: GradingCase) -> tuple[str | None, dict[str, Any]]:
    """Grade one golden case and return (score_status, raw_result).

    Thin wrapper over `grade_submission_with_ai`, so anything that measures
    the grader grades the identical labeled set the probe does.
    """
    result = await grade_submission_with_ai(
        case.extraction, [{**p, "points": PROBLEM_POINTS} for p in case.problems],
        case.extra.get("rubric"),
    )
    grades = result.get("grades", [])
    status = grades[0].get("score_status") if grades else None
    return status, result


class GradingProbe(Probe):
    name = "grading"
    needs_browser = False
    default_constraint = (
        "Grading-quality golden set: 42 hand-labeled submissions spanning "
        "clean-correct, valid-alternative-method, broken-work-right-answer, "
        "arithmetic-slip, plainly-wrong, required-method/drawing/restriction, class rules, and "
        "valid-alternative-theorem. Asserts the AI grader's "
        "score_status matches the label."
    )

    def relevant_paths(self) -> list[str]:
        return [
            "api/core/grading_ai.py",
            "api/core/llm_schemas.py",
            "api/services/bank.py",
        ]

    def capability_spec(self) -> str:
        return (
            "AI grading takes a student's extracted work (steps + final "
            "answers) plus the teacher's answer key and rubric, and assigns "
            "each problem a score_status of full / partial / zero (with a "
            "percent and confidence). The grader never sees a worked solution "
            "— it evaluates the student's work on its own merits, so it must "
            "(1) accept any valid method that reaches the right answer, (2) "
            "withhold full credit when the work is broken/circular even if the "
            "final answer is right, (3) give partial credit for a correct "
            "approach with an execution slip, and (4) give zero for incoherent "
            "or blank work. The surface spans algebra, arithmetic, systems, and "
            "physics across grade levels."
        )

    # ── generation = run the grader on each golden case ──────────────────

    async def generate(
        self, ctx: HarnessContext, constraint: str | None = None,
    ) -> list[GeneratedItem]:
        """Grade every golden case and return one GeneratedItem per case,
        tagged with the expected label + the grader's
        actual score_status so deterministic_checks can compare them. Ignores
        ctx: grading is a pure function, no app endpoint or browser needed."""
        out: list[GeneratedItem] = []
        for case in GOLDEN_CASES:
            status, result = await grade_case(case)
            # Run the model grades through the real persistence path
            # (_build_breakdown) so the deterministic checks see the
            # PERSISTED breakdown — including the step_ref range clamp —
            # exactly as the review UI would consume it, not the raw model
            # output. Step counts mirror what the grader saw per problem.
            valid_positions = {p["position"] for p in case.problems}
            steps_by_pos, _ = _bucket_steps_by_position(
                case.extraction.get("steps", []) or [], valid_positions
            )
            pos_to_step_count = {
                p["position"]: len(steps_by_pos.get(p["position"], []))
                for p in case.problems
            }
            pos_to_bid = {p["position"]: f"bank-{p['position']}" for p in case.problems}
            bid_to_count: dict[Any, int] = {
                pos_to_bid[p["position"]]: pos_to_step_count[p["position"]]
                for p in case.problems
            }
            breakdown, _ = _build_breakdown(
                result.get("grades") or [],
                pos_to_bid,
                pos_to_step_count=pos_to_step_count,
                rules={
                    r["id"]: r.get("points") for r in (case.extra.get("rubric") or {}).get("rules", [])
                },
                points={bid: PROBLEM_POINTS for bid in pos_to_bid.values()},
            )
            persisted_deductions = [
                {
                    "step_count": bid_to_count.get(entry.get("problem_id"), 0),
                    "deductions": entry.get("deductions") or [],
                }
                for entry in breakdown
            ]
            out.append(
                GeneratedItem(
                    id=case.name,
                    label=f"[{case.category}] {case.name}",
                    problem_text=case.problems[0]["question"],
                    figure_svg=None,
                    figure_spec=None,
                    raw={
                        "category": case.category,
                        "expected": case.expected,
                        "accepts": sorted(case.accepts),
                        "actual_status": status,
                        "rationale": case.rationale,
                        "grade": (result.get("grades") or [{}])[0],
                        "persisted_deductions": persisted_deductions,
                        "percent_band": case.extra.get("percent_band"),
                        "requires_deduction_mentioning": case.extra.get("requires_deduction_mentioning"),
                        "forbids_deduction_mentioning": case.extra.get("forbids_deduction_mentioning"),
                        "requires_reasoning_mentioning": case.extra.get("requires_reasoning_mentioning"),
                        "forbids_reasoning_mentioning": case.extra.get("forbids_reasoning_mentioning"),
                        "max_confidence": case.extra.get("max_confidence"),
                        "requires_rule_id": case.extra.get("requires_rule_id"),
                    },
                )
            )
        return out

    # ── deterministic check = does the grade match the label? ────────────

    # Tolerance (in percentage points) for the deduction-ledger reconcile
    # check. `points_off` is integer; `percent` can be fractional, so a
    # sub-point gap is rounding, not a real disagreement. Matches
    # grading_ai._LEDGER_TOLERANCE.
    _LEDGER_TOLERANCE = 1.0

    def deterministic_checks(self, item: GeneratedItem) -> list[CheckResult]:
        actual = item.raw.get("actual_status")
        accepts = set(item.raw.get("accepts") or [])
        expected = item.raw.get("expected")
        ok = actual in accepts
        checks = [
            CheckResult(
                f"score_status matches label (expected {expected}, got {actual})",
                ok,
                "" if ok else f"got {actual!r}, accept {sorted(accepts)}",
            )
        ]

        # Teacher-calibrated percent band, where the label alone is too
        # loose. "Partial" at 95 for a skipped required method is the
        # wrong answer even though the status is right — the prod
        # teacher gave 50. Only cases that declare a band are checked.
        band = item.raw.get("percent_band")
        grade_pct = (item.raw.get("grade") or {}).get("percent")
        if band and isinstance(grade_pct, (int, float)):
            lo, hi = band
            in_band = lo <= float(grade_pct) <= hi
            checks.append(
                CheckResult(
                    f"percent within teacher band [{lo}, {hi}] (got {grade_pct})",
                    in_band,
                    "" if in_band else f"{grade_pct} outside [{lo}, {hi}]",
                )
            )

        # The miss must be itemized, not just priced in — the teacher
        # reads the ledger to see WHY, and "required method" has to be
        # there for the deduction to be actionable.
        needle = item.raw.get("requires_deduction_mentioning")
        if needle:
            ded = (item.raw.get("grade") or {}).get("deductions") or []
            found = any(
                needle in str(d.get("reason", "")).lower() for d in ded if isinstance(d, dict)
            )
            checks.append(
                CheckResult(
                    f"a deduction names the {needle!r} miss",
                    found,
                    "" if found else f"no deduction reason mentions {needle!r}: {ded}",
                )
            )

        # Unknown must not be priced as absent: none of these words may
        # appear in a deduction reason (the unconfirmed-drawing case).
        forbidden = item.raw.get("forbids_deduction_mentioning") or []
        if forbidden:
            ded = (item.raw.get("grade") or {}).get("deductions") or []
            hits = [
                str(d.get("reason", "")) for d in ded
                if isinstance(d, dict)
                and any(w in str(d.get("reason", "")).lower() for w in forbidden)
            ]
            checks.append(
                CheckResult(
                    f"no deduction mentions {forbidden}",
                    not hits,
                    "" if not hits else f"deductions: {hits}",
                )
            )

        # A class rule the grader applied is cited by id on the persisted
        # ledger — that id is what the review page shows the teacher.
        rule_id = item.raw.get("requires_rule_id")
        if rule_id:
            cited = any(
                d.get("rule_id") == rule_id
                for p in item.raw.get("persisted_deductions") or []
                for d in p.get("deductions") or []
            )
            checks.append(
                CheckResult(
                    f"a deduction cites class rule {rule_id!r}",
                    cited,
                    "" if cited else f"ledger: {item.raw.get('persisted_deductions')}",
                )
            )
            # The id is plumbing; the teacher reads words.
            grade = item.raw.get("grade") or {}
            shown = " ".join(
                [str(grade.get("reasoning", ""))]
                + [str(d.get("reason", "")) for d in grade.get("deductions") or []]
            )
            hidden = rule_id not in shown
            checks.append(
                CheckResult(
                    "the rule id never shows in teacher-facing text",
                    hidden,
                    "" if hidden else f"text: {shown!r}",
                )
            )

        # The teacher is told what to check, and the row is surfaced.
        note = item.raw.get("requires_reasoning_mentioning")
        if note:
            reasoning = str((item.raw.get("grade") or {}).get("reasoning", ""))
            ok_note = note in reasoning.lower()
            checks.append(
                CheckResult(
                    f"reasoning mentions {note!r}",
                    ok_note,
                    "" if ok_note else f"reasoning: {reasoning!r}",
                )
            )
        banned = item.raw.get("forbids_reasoning_mentioning")
        if banned:
            reasoning = str((item.raw.get("grade") or {}).get("reasoning", ""))
            clean = banned not in reasoning.lower()
            checks.append(
                CheckResult(
                    f"reasoning does not mention {banned!r}",
                    clean,
                    "" if clean else f"reasoning: {reasoning!r}",
                )
            )
        cap = item.raw.get("max_confidence")
        if cap is not None:
            conf = (item.raw.get("grade") or {}).get("confidence")
            ok_conf = isinstance(conf, (int, float)) and float(conf) <= cap
            checks.append(
                CheckResult(
                    f"confidence <= {cap} (got {conf})",
                    ok_conf,
                    "" if ok_conf else f"confidence {conf!r} above {cap}",
                )
            )

        # Ledger reconciles to the score: 100 − sum(points_off) ≈ percent.
        # The deduction ledger must be a faithful receipt for the grade, not
        # a free-floating annotation — a partial grade of 60 must itemize 40
        # points of deductions. Empty ledger ⇒ full credit (percent 100).
        grade = item.raw.get("grade") or {}
        percent = grade.get("percent")
        deductions = grade.get("deductions")
        if isinstance(percent, (int, float)) and isinstance(deductions, list):
            total_off = sum(
                int(d.get("points_off", 0))
                for d in deductions
                if isinstance(d, dict)
                and isinstance(d.get("points_off"), (int, float))
                and not isinstance(d.get("points_off"), bool)
            )
            reconciled = 100.0 - total_off
            recon_ok = abs(reconciled - float(percent)) <= self._LEDGER_TOLERANCE
            checks.append(
                CheckResult(
                    "deduction ledger reconciles to percent "
                    f"(100 − {total_off} = {reconciled}, percent={percent})",
                    recon_ok,
                    "" if recon_ok
                    else f"ledger sums to {total_off} off, "
                    f"expected {round(100.0 - float(percent), 2)}",
                )
            )
        else:
            checks.append(
                CheckResult(
                    "deduction ledger present and reconcilable",
                    False,
                    f"missing/invalid: percent={percent!r}, "
                    f"deductions={type(deductions).__name__}",
                )
            )

        # Every persisted deduction's step_ref is null or within
        # 1..len(steps) for its problem. The review UI keys a step-highlight
        # off step_ref (1-based over the student's written steps), so an
        # out-of-range ref would anchor to a step that doesn't exist. The
        # backend clamp (_reconcile_deductions) must have nulled any such ref.
        offenders: list[str] = []
        for pd in item.raw.get("persisted_deductions") or []:
            count = pd.get("step_count", 0)
            for d in pd.get("deductions") or []:
                if not isinstance(d, dict):
                    continue
                sr = d.get("step_ref")
                if sr is None:
                    continue
                if not isinstance(sr, int) or isinstance(sr, bool) or not (1 <= sr <= count):
                    offenders.append(f"step_ref={sr!r} (valid 1..{count})")
        step_ref_ok = not offenders
        checks.append(
            CheckResult(
                "persisted deduction step_refs are null or in-range",
                step_ref_ok,
                "" if step_ref_ok else "; ".join(offenders),
            )
        )
        return checks
