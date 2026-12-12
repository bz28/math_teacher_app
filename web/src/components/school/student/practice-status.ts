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
