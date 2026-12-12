// Customize-section option data and the closed-header summary.
//
// Split out of generation-params-customize.tsx so the summary logic is
// importable by a plain `node --test` file — the component itself is
// JSX and this repo has no React test renderer. Same split as
// homework-buckets.ts / homework-buckets.test.ts.
import type { GenerationParams } from "@/lib/api";

// Labels + tooltip copy for the Customize dropdowns. Tied to the
// GenerationParams shape; defaults at index 0 of each list translate
// to "no prompt instruction" on the backend, so the 1-click flow is
// byte-identical when the teacher doesn't customize.
export const PARAM_OPTIONS: {
  key: keyof GenerationParams;
  label: string;
  help: string;
  options: { value: string; label: string }[];
}[] = [
  {
    key: "problem_type",
    label: "Problem type",
    help: "What shape the problems take.",
    options: [
      { value: "mixed", label: "Mixed" },
      { value: "word", label: "Word problems only" },
      { value: "computation", label: "Computation only" },
      { value: "multi_step", label: "Multi-step" },
      { value: "proof", label: "Proofs" },
    ],
  },
  {
    key: "answer_form",
    label: "Answer form",
    help:
      "How final answers come out. Whole numbers is the odd one — it " +
      "shapes the problem so answers land clean (negatives allowed; no " +
      "fractions, decimals or radicals) rather than reformatting an " +
      "answer that already exists. Staying on topic wins: a unit that " +
      "can't yield them (radicals, most trig) keeps its problems and " +
      "gives exact answers instead.",
    options: [
      { value: "auto", label: "Auto" },
      { value: "integer", label: "Whole numbers" },
      { value: "radical", label: "Radical form" },
      { value: "rational_exponent", label: "Rational exponent" },
      { value: "exact", label: "Exact (no decimals)" },
      { value: "decimal_2", label: "Decimal · 2 sig figs" },
      { value: "decimal_3", label: "Decimal · 3 sig figs" },
    ],
  },
  {
    key: "difficulty",
    label: "Difficulty",
    help:
      "Relative to this course's student level (not absolute math). " +
      "Ramp orders easy → hard across the set.",
    options: [
      { value: "mixed", label: "Mixed" },
      { value: "easy", label: "All easy" },
      { value: "medium", label: "All medium" },
      { value: "hard", label: "All hard" },
      { value: "ramp", label: "Easy → hard ramp" },
    ],
  },
  {
    key: "calculator",
    label: "Calculator",
    help:
      "No-calc keeps numerics clean (standard angles, integer evals). " +
      "Calculator-allowed lets the AI use messy decimals freely.",
    options: [
      { value: "either", label: "Either" },
      { value: "no_calc", label: "No calculator" },
      { value: "calc_allowed", label: "Calculator allowed" },
    ],
  },
  {
    key: "format",
    label: "Format",
    help:
      "MCQ poses the problem with 4 choices the student picks between. " +
      "FRQ is open-ended.",
    options: [
      { value: "frq", label: "Free response" },
      { value: "mcq", label: "Multiple choice" },
    ],
  },
];

// ── Answers row ──────────────────────────────────────────────────────
// Answer form lives in its own always-visible row, not in Customize:
// no teacher ever opened Customize (0 of 23 prod generation jobs set any
// param) while one typed "no fractions for answers" into Focus and asked
// the Workshop four times for whole numbers. The choice has to be in
// sight at the moment she picks how many.

const ANSWER_FORM = PARAM_OPTIONS.find((p) => p.key === "answer_form")!;

/** Short chip labels. Values must be answer_form options; the
 *  dropdown labels stay the source of truth for anything not listed. */
const CHIP_LABELS: Record<string, string> = {
  auto: "Auto",
  integer: "Whole numbers",
  exact: "Exact",
  decimal_2: "Decimals (2 sig figs)",
  radical: "Radical form",
  rational_exponent: "Rational exponent",
  decimal_3: "Decimals (3 sig figs)",
};

/** Always shown. The rest sit behind "More". */
const PRIMARY_ANSWER_FORMS = ["auto", "integer", "exact", "decimal_2"];

/** One plain line under the chips saying what the current choice does.
 *  Whole numbers names its limit because the topic wins when it can't
 *  yield them (see the dropdown's help). */
const ANSWER_HINTS: Record<string, string> = {
  auto: "The AI picks whatever fits the topic.",
  integer:
    "Problems are built so answers come out as whole numbers (negatives allowed). Topics that can't, like radicals, give exact answers instead.",
  exact: "Fractions and radicals, no decimals.",
  decimal_2: "Decimal answers to 2 significant figures.",
  radical: "Answers in simplified radical form.",
  rational_exponent: "Answers written with rational exponents.",
  decimal_3: "Decimal answers to 3 significant figures.",
};

export type AnswerChip = { value: string; label: string };

function chip(value: string): AnswerChip {
  const fallback = ANSWER_FORM.options.find((o) => o.value === value)?.label;
  return { value, label: CHIP_LABELS[value] ?? fallback ?? value };
}

export const ANSWER_CHIPS_PRIMARY: AnswerChip[] = ANSWER_FORM.options
  .filter((o) => PRIMARY_ANSWER_FORMS.includes(o.value))
  .map((o) => chip(o.value));

export const ANSWER_CHIPS_MORE: AnswerChip[] = ANSWER_FORM.options
  .filter((o) => !PRIMARY_ANSWER_FORMS.includes(o.value))
  .map((o) => chip(o.value));

export function answerHint(value: string): string {
  return ANSWER_HINTS[value] ?? "";
}

/** "More" starts open when the saved choice lives behind it, so a
 *  remembered Radical form is never hidden. */
export function answerMoreOpenInitially(value: string): boolean {
  return ANSWER_CHIPS_MORE.some((c) => c.value === value);
}

/** Where a radio's arrow keys land: the next/previous chip, wrapping
 *  (Right/Down forward, Left/Up back, Home/End to the ends). Null for
 *  any other key, which the radio group leaves alone. Standard
 *  radiogroup behavior: moving also selects. */
export function radioKeyTarget(
  key: string,
  index: number,
  count: number,
): number | null {
  if (count <= 0) return null;
  switch (key) {
    case "ArrowRight":
    case "ArrowDown":
      return (index + 1) % count;
    case "ArrowLeft":
    case "ArrowUp":
      return (index - 1 + count) % count;
    case "Home":
      return 0;
    case "End":
      return count - 1;
    default:
      return null;
  }
}

/** The chips on screen: the primary four, plus the More forms set when
 *  it's open or when the current choice lives there. */
export function visibleAnswerChips(value: string, moreOpen: boolean): AnswerChip[] {
  return moreOpen || answerMoreOpenInitially(value)
    ? [...ANSWER_CHIPS_PRIMARY, ...ANSWER_CHIPS_MORE]
    : ANSWER_CHIPS_PRIMARY;
}

/** The generation settings saved in this browser, laid over the
 *  defaults. Only known keys with a value their dropdown offers are
 *  taken, so stale or hand-edited storage can neither break the form
 *  nor send an unknown setting. Corrupt JSON reads as nothing saved. */
export function mergeSavedParams(
  raw: string | null,
  defaults: GenerationParams,
): GenerationParams {
  if (!raw) return defaults;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return defaults;
  }
  if (!parsed || typeof parsed !== "object") return defaults;
  const saved = parsed as Record<string, unknown>;
  const out: Record<string, string> = { ...defaults };
  for (const { key, options } of PARAM_OPTIONS) {
    const v = saved[key];
    if (typeof v === "string" && options.some((o) => o.value === v)) out[key] = v;
  }
  return out as unknown as GenerationParams;
}

/** What Customize still holds: everything except answer form. */
export const CUSTOMIZE_OPTIONS = PARAM_OPTIONS.filter(
  (p) => p.key !== "answer_form",
);

/** Keys Customize counts and resets. Answer form is the Answers row's. */
export function customizedKeys(
  params: GenerationParams,
  defaults: GenerationParams,
): (keyof GenerationParams)[] {
  return CUSTOMIZE_OPTIONS.filter(({ key }) => params[key] !== defaults[key]).map(
    ({ key }) => key,
  );
}

// How many applied settings to name before collapsing the rest into
// "+N more". Two keeps the closed header to one line at the narrowest
// width we support; the badge still carries the true count.
const SUMMARY_LIMIT = 2;

/** Human summary of what Customize currently applies, e.g. "All hard · Multiple
 *  choice +1 more". Reads its words straight out of PARAM_OPTIONS so the
 *  closed header can never disagree with the dropdowns it summarizes.
 *
 *  `defaults` is passed in rather than imported so this module holds no
 *  runtime import of "@/lib/api" — the "@/" alias is unresolvable under
 *  plain `node --test`, which is how this repo runs its frontend unit
 *  tests. Keeping the function pure is what makes it testable at all. */
export function activeSummary(
  params: GenerationParams,
  defaults: GenerationParams,
): string {
  // Customize's own settings only: answer form shows in its own row.
  const applied = CUSTOMIZE_OPTIONS.filter(
    ({ key }) => params[key] !== defaults[key],
  ).map(
    ({ key, options }) =>
      options.find((o) => o.value === params[key])?.label ?? String(params[key]),
  );
  const shown = applied.slice(0, SUMMARY_LIMIT).join(" · ");
  const rest = applied.length - SUMMARY_LIMIT;
  return rest > 0 ? `${shown} +${rest} more` : shown;
}
