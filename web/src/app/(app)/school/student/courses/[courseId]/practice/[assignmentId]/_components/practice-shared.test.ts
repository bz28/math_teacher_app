import assert from "node:assert/strict";
import { test } from "node:test";
import { firstStepHint } from "./practice-shared.ts";

const step = (description: string, title?: string) => ({ description, title });

test("offers step 1 of a multi-step solution", () => {
  const h = firstStepHint({
    solution_steps: [step("Vertical angles are equal, so set 7x - 3 = 5x + 9.", "Set up"), step("x = 6")],
    final_answer: "x = 6",
  });
  assert.deepEqual(h, { title: "Set up", description: "Vertical angles are equal, so set 7x - 3 = 5x + 9." });
});

test("no hint when the solution is one step: that step is the answer", () => {
  assert.equal(firstStepHint({ solution_steps: [step("Factor: x = 2 or x = 3")], final_answer: "x = 2 or x = 3" }), null);
});

test("no hint when step 1 already states the answer, spacing aside", () => {
  assert.equal(
    firstStepHint({ solution_steps: [step("So $x=6$ right away."), step("Check.")], final_answer: "x = 6" }),
    null,
  );
});

test("a one-character answer only counts as a whole number in the step", () => {
  const steps = [step("Multiply both sides by 14 to clear the fraction."), step("Then divide.")];
  assert.notEqual(firstStepHint({ solution_steps: steps, final_answer: "4" }), null);
  const giving = [step("The missing side is 4 units."), step("Check.")];
  assert.equal(firstStepHint({ solution_steps: giving, final_answer: "4" }), null);
});

test("no steps, no hint", () => {
  assert.equal(firstStepHint({ solution_steps: null, final_answer: "1" }), null);
});

// ── Real stored shapes ──
// 178 of 206 approved prod answers are $-wrapped; step 1 is plain prose
// with inline math. These pairs (question content only) were pulled
// read-only from prod in Dec 2026; hint_shown is the reviewed verdict.

import { readFileSync } from "node:fs";
import { answerPieces, normalizeMath } from "./practice-shared.ts";

const fixtures: { final_answer: string; step1_title: string; step1: string; hint_shown: boolean }[] =
  JSON.parse(readFileSync(new URL("./first-step-hint.fixtures.json", import.meta.url), "utf8"));

test("real answer/step pairs: the hint shows only when step 1 keeps the answer back", () => {
  assert.ok(fixtures.length >= 20);
  for (const f of fixtures) {
    const h = firstStepHint({
      solution_steps: [step(f.step1, f.step1_title), step("next")],
      final_answer: f.final_answer,
    });
    assert.equal(h !== null, f.hint_shown, f.final_answer);
  }
});

test("a $-wrapped answer is caught however the step writes it", () => {
  for (const said of ["So x = 6.", "so \\(x=6\\)", "we get $x=6$", "$$x = 6$$", "the answer is 6"]) {
    assert.equal(
      firstStepHint({ solution_steps: [step(said), step("Check.")], final_answer: "$x = 6$" }),
      null,
      said,
    );
  }
});

test("a fraction is caught in any of its spellings", () => {
  for (const said of ["It's $\\dfrac{1}{2}$ here.", "equals \\left(\\tfrac{1}{2}\\right)", "that's 1/2"]) {
    assert.equal(
      firstStepHint({ solution_steps: [step(said), step("Check.")], final_answer: "$\\frac{1}{2}$" }),
      null,
      said,
    );
  }
});

test("a worded answer gives away its number", () => {
  const steps = [step("There are 12 apples left over."), step("Check.")];
  assert.equal(firstStepHint({ solution_steps: steps, final_answer: "$12$ apples" }), null);
  assert.deepEqual(answerPieces("Amplitude $3$, period $\\pi$").includes("3"), true);
});

test("each part of a list counts, but a point stays whole", () => {
  assert.equal(
    firstStepHint({ solution_steps: [step("First, y = 3x - 4 gives y = 5 later."), step("…")], final_answer: "$x = 3, \\quad y = 5$" }),
    null,
  );
  assert.ok(answerPieces("$M = (2,\\ 2)$").includes("(2,2)"));
  assert.ok(!answerPieces("$M = (2,\\ 2)$").includes("2)"));
});

test("the correct choice's text is checked too", () => {
  const steps = [step("The slope works out to 2."), step("…")];
  assert.notEqual(firstStepHint({ solution_steps: steps, final_answer: null }), null);
  assert.equal(firstStepHint({ solution_steps: steps, final_answer: null }, "$m = 2$"), null);
});

test("normalizing strips delimiters, spacing and \\left/\\right", () => {
  assert.equal(normalizeMath("$\\left( x = \\dfrac{3}{4} \\right)$"), "(x=3/4)");
  assert.equal(normalizeMath("\\(x\\,=\\;6\\)"), "x=6");
});
