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
 *  a step that already states the final answer. Tutoring guides; it
 *  never gives the answer. */
export function firstStepHint(
  problem: Pick<StudentPracticeProblem, "solution_steps" | "final_answer">,
): { title: string | null; description: string } | null {
  const steps = problem.solution_steps ?? [];
  if (steps.length < 2) return null;
  const step = steps[0];
  const description = (step.description ?? "").trim();
  if (!description) return null;
  const answer = (problem.final_answer ?? "").trim();
  if (answer && mentionsAnswer(`${step.title ?? ""} ${description}`, answer)) return null;
  return { title: step.title?.trim() || null, description };
}

/** Whether text states the answer. Compares with spaces removed so
 *  "x = 4" and "x=4" match; an answer of one character ("4") is only
 *  matched as a standalone number, not as any digit 4 in the text. */
function mentionsAnswer(text: string, answer: string): boolean {
  const squash = (t: string) => t.replace(/\s+/g, "");
  const a = squash(answer);
  if (a.length <= 1) {
    return new RegExp(`(^|[^0-9.])${a.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}($|[^0-9.])`).test(text);
  }
  return squash(text).includes(a);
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
