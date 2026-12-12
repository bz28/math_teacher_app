import type { StudentPracticeProblem } from "@/lib/api";

/** Per-problem result of the practice runner.
 *  - `first`    → correct on the first pick
 *  - `retry`    → wrong once, then correct on the second pick
 *  - `revealed` → wrong twice, the answer was shown
 *
 * `first` and `retry` both count as solved; `revealed` does not. */
export type Outcome = "first" | "retry" | "revealed";

export function isSolved(o: Outcome): boolean {
  return o !== "revealed";
}

/** Map a runner Outcome onto the activity-log wire value. The runner's
 *  "first" is the API's "first_try"; "retry"/"revealed" pass through. */
export function toActivityOutcome(
  o: Outcome,
): "first_try" | "retry" | "revealed" {
  return o === "first" ? "first_try" : o;
}

/** A problem is learnable when it carries a worked solution. */
export function isLearnable(problem: StudentPracticeProblem): boolean {
  return (problem.solution_steps?.length ?? 0) > 0;
}

/** The first step of a problem's worked solution, offered after a first
 *  miss as a nudge toward the method. Null whenever showing it could
 *  hand over the answer: a one-step solution (step 1 IS the answer), or
 *  a step that states any piece of the answer (see answerPieces). When
 *  unsure, it withholds: tutoring guides; it never gives the answer.
 *  `correctChoice` is the right MCQ choice's text, checked as well. */
export function firstStepHint(
  problem: Pick<StudentPracticeProblem, "solution_steps" | "final_answer">,
  correctChoice?: string,
): { title: string | null; description: string } | null {
  const steps = problem.solution_steps ?? [];
  if (steps.length < 2) return null;
  const step = steps[0];
  const description = (step.description ?? "").trim();
  if (!description) return null;
  const stepText = `${step.title ?? ""} ${description}`;
  for (const answer of [problem.final_answer, correctChoice]) {
    if (answer && givesAway(stepText, answer)) return null;
  }
  return { title: step.title?.trim() || null, description };
}

/** Math markup reduced to what a reader sees, so "$x = 6$", "\(x=6\)"
 *  and "x = 6" compare equal: delimiters, spacing commands, \left/
 *  \right, bold, and \text{} wrappers go; \dfrac/\tfrac become \frac
 *  and \frac{a}{b} becomes a/b; whitespace goes; case folds. */
export function normalizeMath(text: string): string {
  let t = text
    .replace(/\\[()[\]]/g, " ")
    .replace(/\$/g, " ")
    .replace(/\\(left|right|displaystyle|bigl?|bigr?|Bigl?|Bigr?)\b/g, "")
    .replace(/\\(quad|qquad|,|;|:|!|\s)/g, " ")
    .replace(/\\(?:text|textbf|mathrm|mathbf|operatorname)\{([^{}]*)\}/g, "$1")
    .replace(/\\[dt]frac/g, "\\frac")
    .replace(/\*\*/g, "")
    .replace(/°|\^\{?\\circ\}?/g, "");
  // Innermost first, so nested fractions flatten too. Brackets around a
  // single term go ("(3)/(4)" → "3/4"); a point "(2,2)" keeps its own.
  for (let i = 0; i < 4; i++) {
    t = t.replace(/\\frac\{([^{}]*)\}\{([^{}]*)\}/g, "($1)/($2)").replace(/\(([^()+\-*/,]*)\)/g, "$1");
  }
  return t.replace(/\s+/g, "").replace(/[.]+$/, "").toLowerCase();
}

/** The pieces of an answer a step could give away, normalized: the
 *  whole answer; each part of a list ("x = 2, y = 3", "\quad",
 *  "and"/"or", ";", new lines); and each part's value after its last
 *  "=" or "≈" ("x = 6" → "6"). A value in words ("12 apples",
 *  "Amplitude 3") also yields its number. */
export function answerPieces(answer: string): string[] {
  const pieces = new Set<string>();
  const add = (raw: string) => {
    const n = normalizeMath(raw).replace(/^[,;:]+|[,;:.]+$/g, "");
    if (n) pieces.add(n);
  };
  add(answer);
  const spaced = answer.replace(/\\quad|\\qquad|\\[,;]/g, ",").replace(/\$/g, " ");
  const parts = splitTopLevel(spaced).flatMap((p) => p.split(/\band\b|\bor\b|\\text\{\s*(?:and|or)\s*\}/));
  for (const part of parts) {
    if (!part.trim()) continue;
    add(part);
    const sides = part.split(/=|≈|\\approx|\\equiv|\\cong/);
    if (sides.length > 1) add(sides[sides.length - 1]);
    const worded = normalizeMath(sides[sides.length - 1]).match(/^[a-z]*(-?[\d.]+(?:\/[\d.]+)?)[a-z]*$/);
    if (worded) pieces.add(worded[1]);
  }
  return [...pieces];
}

/** Split on commas, semicolons and new lines outside brackets, so a
 *  point "(2, 2)" or an interval "[0, 2\pi)" stays one piece. */
function splitTopLevel(text: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let cur = "";
  for (const ch of text) {
    if ("([{".includes(ch)) depth++;
    else if (")]}".includes(ch)) depth = Math.max(0, depth - 1);
    if (depth === 0 && (ch === "," || ch === ";" || ch === "\n")) {
      out.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  out.push(cur);
  return out;
}

/** Whether `text` states a piece of `answer`. A piece of one character
 *  ("6") counts only as a whole number, not as any 6 in the text; a
 *  lone letter is skipped (every step has variables in it). */
function givesAway(text: string, answer: string): boolean {
  const hay = normalizeMath(text);
  return answerPieces(answer).some((piece) => {
    if (piece.length >= 2) return hay.includes(piece);
    if (/[0-9]/.test(piece)) return new RegExp(`(^|[^0-9.])${piece}($|[^0-9.])`).test(hay);
    return false;
  });
}

/** Celebration copy that scales with the practice score. */
export function encouragementFor(pct: number): { headline: string; sub: string } {
  if (pct >= 100)
    return {
      headline: "Flawless.",
      sub: "Every problem, clean. That is what mastery looks like.",
    };
  if (pct >= 80)
    return {
      headline: "Beautifully done.",
      sub: "You clearly have this. A little polish and it's perfect.",
    };
  if (pct >= 50)
    return {
      headline: "Solid work.",
      sub: "The shape is there — one more pass will lock it in.",
    };
  return {
    headline: "Good start.",
    sub: "Walk the worked steps, then run the set back. It clicks fast.",
  };
}
