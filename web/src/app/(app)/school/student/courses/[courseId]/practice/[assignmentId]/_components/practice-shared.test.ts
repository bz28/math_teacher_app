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
