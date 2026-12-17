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
  mergeSavedParams,
  radioKeyTarget,
  visibleAnswerChips,
} from "./generation-params-options.ts";
import { readFileSync } from "node:fs";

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
    ["Auto", "Whole numbers", "Exact", "Decimals (2 sig figs)"],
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

test("the two Decimals chips say their precision", () => {
  const labels = [...ANSWER_CHIPS_PRIMARY, ...ANSWER_CHIPS_MORE].map((c) => c.label);
  assert.ok(labels.includes("Decimals (2 sig figs)"));
  assert.ok(labels.includes("Decimals (3 sig figs)"));
  assert.ok(!labels.includes("Decimals"));
});

// ── Radio group keys ───────────────────────────────────────────────────

test("arrow keys move through the chips and wrap", () => {
  assert.equal(radioKeyTarget("ArrowRight", 0, 4), 1);
  assert.equal(radioKeyTarget("ArrowDown", 3, 4), 0);
  assert.equal(radioKeyTarget("ArrowLeft", 0, 4), 3);
  assert.equal(radioKeyTarget("ArrowUp", 2, 4), 1);
  assert.equal(radioKeyTarget("Home", 2, 4), 0);
  assert.equal(radioKeyTarget("End", 0, 7), 6);
});

test("other keys are left to the browser", () => {
  // Tab must leave the group (one Tab stop); Enter/Space are the
  // button's own click.
  for (const k of ["Tab", "Enter", " ", "a", "Escape"]) {
    assert.equal(radioKeyTarget(k, 1, 4), null, k);
  }
  assert.equal(radioKeyTarget("ArrowRight", 0, 0), null);
});

test("the chips on screen: four, all seven with More open, all seven for a saved extra form", () => {
  assert.equal(visibleAnswerChips("integer", false).length, 4);
  assert.equal(visibleAnswerChips("integer", true).length, 7);
  assert.equal(visibleAnswerChips("radical", false).length, 7);
  // Primary first, so the revealed chips start right after them.
  assert.deepEqual(
    visibleAnswerChips("auto", true).slice(0, 4).map((c) => c.value),
    ANSWER_CHIPS_PRIMARY.map((c) => c.value),
  );
});

// ── Saved settings ─────────────────────────────────────────────────────

test("nothing saved, corrupt or non-object storage reads as the defaults", () => {
  for (const raw of [null, "", "{not json", "42", "null", '"auto"']) {
    assert.deepEqual(mergeSavedParams(raw, DEFAULTS), DEFAULTS, String(raw));
  }
});

test("every saved setting is restored, each one on its own", () => {
  for (const { key, options } of PARAM_OPTIONS) {
    const pick = options[options.length - 1].value;
    const raw = JSON.stringify({ [key]: pick });
    assert.deepEqual(
      mergeSavedParams(raw, DEFAULTS),
      withParams({ [key]: pick } as Partial<GenerationParams>),
      key,
    );
  }
});

test("all saved settings together are restored", () => {
  const saved = withParams({
    problem_type: "word",
    answer_form: "integer",
    difficulty: "hard",
    calculator: "no_calc",
    format: "mcq",
  });
  assert.deepEqual(mergeSavedParams(JSON.stringify(saved), DEFAULTS), saved);
});

test("unknown keys and values no dropdown offers are dropped", () => {
  const raw = JSON.stringify({
    answer_form: "integer",
    difficulty: "impossible",
    format: 3,
    legacy_setting: "x",
  });
  const got = mergeSavedParams(raw, DEFAULTS);
  assert.deepEqual(got, withParams({ answer_form: "integer" }));
  assert.ok(!("legacy_setting" in got));
});

test("Customize doesn't load saved settings itself", () => {
  // Pins the remount bug: the New-homework wizard remounts Customize on
  // every step and tab change, and when Customize loaded from storage on
  // mount it put the saved values back over the teacher's current
  // choice (Whole numbers → Back → Continue sent the old one). Loading
  // belongs to useGenerationParams, once per modal open.
  const src = readFileSync(
    new URL("./generation-params-customize.tsx", import.meta.url),
    "utf8",
  );
  const component = src.slice(src.indexOf("export function GenerationParamsCustomize"));
  const body = component.slice(0, component.indexOf("\n}\n"));
  assert.ok(!/localStorage|useEffect/.test(body), "Customize reads storage on mount again");
  // And both modals take their settings from the hook.
  for (const f of [
    "./new-homework-modal.tsx",
    "../question-bank/generate-questions-modal.tsx",
  ]) {
    const modal = readFileSync(new URL(f, import.meta.url), "utf8");
    assert.match(modal, /useGenerationParams\(\)/, f);
  }
});
