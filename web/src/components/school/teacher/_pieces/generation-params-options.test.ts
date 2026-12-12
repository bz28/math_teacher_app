// Unit tests for the Customize closed-header summary.
// Runs on plain Node (>=22.6) via native TS type-stripping:
//   node --test src/components/school/teacher/_pieces/generation-params-options.test.ts
//
// Note: only TYPE imports may cross the "@/" alias here — plain node
// cannot resolve it, and type imports are erased before it tries. That
// is why `activeSummary` takes its defaults as an argument and why the
// defaults are restated below rather than imported.
import assert from "node:assert/strict";
import { test } from "node:test";
import type { GenerationParams } from "@/lib/api";
import {
  ANSWER_CHIPS_MORE,
  ANSWER_CHIPS_PRIMARY,
  CUSTOMIZE_OPTIONS,
  PARAM_OPTIONS,
  activeSummary,
  answerHint,
  answerMoreOpenInitially,
  customizedKeys,
} from "./generation-params-options.ts";

const DEFAULTS: GenerationParams = {
  problem_type: "mixed",
  answer_form: "auto",
  difficulty: "mixed",
  calculator: "either",
  format: "frq",
};

const withParams = (o: Partial<GenerationParams>): GenerationParams => ({
  ...DEFAULTS,
  ...o,
});

const summary = (o: Partial<GenerationParams>) =>
  activeSummary(withParams(o), DEFAULTS);

test("the restated defaults match the real ones", () => {
  // Guards the one hazard of not importing DEFAULT_GENERATION_PARAMS:
  // every key's default must be the first option of its dropdown, which
  // is the invariant the backend relies on to emit no instruction.
  for (const { key, options } of PARAM_OPTIONS) {
    assert.equal(
      DEFAULTS[key],
      options[0].value,
      `${key}: default should be the first option`,
    );
  }
});

test("nothing customized summarizes to an empty string", () => {
  // The component swaps in the explainer copy when this is empty, so it
  // has to be falsy rather than something like "none".
  assert.equal(summary({}), "");
});

test("one setting reads as its dropdown label", () => {
  assert.equal(summary({ difficulty: "hard" }), "All hard");
});

test("two settings join in PARAM_OPTIONS order, not selection order", () => {
  // format sits after difficulty in the dropdown list, so it reads
  // second regardless of which the teacher picked first.
  assert.equal(
    summary({ format: "mcq", difficulty: "hard" }),
    "All hard · Multiple choice",
  );
});

test("more than two collapse into +N more so the header stays one line", () => {
  assert.equal(
    summary({
      problem_type: "word",
      calculator: "no_calc",
      difficulty: "hard",
      format: "mcq",
    }),
    "Word problems only · All hard +2 more",
  );
});

test("summary words come from PARAM_OPTIONS, so they cannot drift", () => {
  // The guard that matters: rename a dropdown label and the closed
  // header renames with it, rather than keeping a stale copy.
  const label = PARAM_OPTIONS.find((p) => p.key === "difficulty")?.options.find(
    (o) => o.value === "hard",
  )?.label;
  assert.equal(summary({ difficulty: "hard" }), label);
});

// ── Answers row ────────────────────────────────────────────────────────

test("Customize no longer summarizes the answer form", () => {
  // It shows in its own row; repeating it in Customize's closed header
  // would describe a control that isn't inside Customize any more.
  assert.equal(summary({ answer_form: "integer" }), "");
  assert.equal(
    summary({ answer_form: "integer", difficulty: "hard" }),
    "All hard",
  );
});

test("Customize no longer counts or holds the answer form", () => {
  assert.deepEqual(customizedKeys(withParams({ answer_form: "integer" }), DEFAULTS), []);
  assert.deepEqual(
    customizedKeys(withParams({ answer_form: "integer", format: "mcq" }), DEFAULTS),
    ["format"],
  );
  assert.ok(!CUSTOMIZE_OPTIONS.some((p) => p.key === "answer_form"));
  assert.equal(CUSTOMIZE_OPTIONS.length, PARAM_OPTIONS.length - 1);
});

test("the chips offer every answer form exactly once", () => {
  const all = [...ANSWER_CHIPS_PRIMARY, ...ANSWER_CHIPS_MORE].map((c) => c.value);
  const forms = PARAM_OPTIONS.find((p) => p.key === "answer_form")!.options.map(
    (o) => o.value,
  );
  assert.deepEqual([...all].sort(), [...forms].sort());
  assert.equal(new Set(all).size, all.length);
});

test("Auto, Whole numbers, Exact and Decimals are always in sight", () => {
  assert.deepEqual(
    ANSWER_CHIPS_PRIMARY.map((c) => c.label),
    ["Auto", "Whole numbers", "Exact", "Decimals"],
  );
  // Auto first: it is the default the backend reads as "no instruction".
  assert.equal(ANSWER_CHIPS_PRIMARY[0].value, DEFAULTS.answer_form);
});

test("a remembered choice that lives behind More starts with More open", () => {
  assert.equal(answerMoreOpenInitially("radical"), true);
  assert.equal(answerMoreOpenInitially("decimal_3"), true);
  assert.equal(answerMoreOpenInitially("integer"), false);
  assert.equal(answerMoreOpenInitially("auto"), false);
});

test("every answer form has a one-line explanation", () => {
  for (const c of [...ANSWER_CHIPS_PRIMARY, ...ANSWER_CHIPS_MORE]) {
    assert.ok(answerHint(c.value).length > 0, `${c.value} has no hint`);
  }
  // Whole numbers says where it stops, so a fraction on a radicals unit
  // doesn't read as the setting being ignored.
  assert.match(answerHint("integer"), /can't/);
});

test("whole numbers is offered as an answer form", () => {
  assert.ok(ANSWER_CHIPS_PRIMARY.some((c) => c.value === "integer"));
});
