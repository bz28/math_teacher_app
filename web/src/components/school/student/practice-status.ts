import type { StudentPracticeStatus } from "@/lib/api";

/** What a practice set's status chip and line say, for one student.
 *  Practice is ungraded, so a finished set reports how the last run
 *  went in plain words, not a score. Pure, so it's unit-tested. */
export function practiceStatusCopy(p: {
  status: StudentPracticeStatus;
  last_run_first_try: number | null;
  last_run_total: number | null;
}): { chip: string; tone: "new" | "learned" | "done"; line: string | null } {
  if (p.status === "practiced") {
    const total = p.last_run_total ?? 0;
    const first = p.last_run_first_try ?? 0;
    return {
      chip: "Done",
      tone: "done",
      line: total > 0 ? `Last time: ${first} of ${total} right on the first try` : null,
    };
  }
  if (p.status === "learned") {
    return {
      chip: "Try the problems",
      tone: "learned",
      line: "You read the walkthroughs. Now try them yourself.",
    };
  }
  return { chip: "New", tone: "new", line: null };
}

/** Sets the student hasn't practiced and could: what the Practice tab
 *  counts. Same rule as the dashboard's Practice card (a set with no
 *  approved problems has nothing to do), so the two never disagree. */
export function waitingCount(
  sets: { status: StudentPracticeStatus; problem_count: number }[],
): number {
  return sets.filter((s) => s.status !== "practiced" && s.problem_count > 0).length;
}

export const PRACTICE_CHIP_CLASS: Record<"new" | "learned" | "done", string> = {
  new: "bg-primary-bg text-primary",
  learned: "bg-warning-bg text-warning-dark",
  done: "bg-success-light text-success",
};

/** A class's practice list as loaded: its sets, or why it failed. Each
 *  class keeps its own slot, because replies can land out of order when
 *  the student switches classes quickly: a late reply for the class
 *  just left fills that class's slot and can't replace (or blank) the
 *  one on screen. */
export type PracticeLoads<S> = Record<string, { sets: S[] } | { error: string }>;

export function settlePracticeLoad<S>(
  prev: PracticeLoads<S>,
  courseId: string,
  outcome: { sets: S[] } | { error: string },
): PracticeLoads<S> {
  return { ...prev, [courseId]: outcome };
}

/** What a class's Practice tab shows: its sets, its error, or neither
 *  while it loads (the skeleton). */
export function practiceLoadFor<S>(
  loads: PracticeLoads<S>,
  courseId: string,
): { sets: S[] | null; error: string | null } {
  const slot = loads[courseId];
  if (!slot) return { sets: null, error: null };
  return "sets" in slot
    ? { sets: slot.sets, error: null }
    : { sets: null, error: slot.error };
}
