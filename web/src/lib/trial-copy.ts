/**
 * What the teacher portal's trial banner says, from GET /teacher/trial.
 * Pure, so the wording for every state is pinned by trial-copy.test.ts.
 */

export interface TrialCopyInput {
  is_trial: boolean;
  trial_ends_at: string | null;
  days_left: number | null;
  expired: boolean;
  sections_used: number;
  sections_limit: number | null;
  submissions_used: number;
  submissions_limit: number | null;
}

export type TrialTone = "calm" | "soon" | "ended";

export interface TrialCopy {
  tone: TrialTone;
  headline: string;
  detail: string;
}

/** Banner turns to a warning this many days before the end. */
export const TRIAL_SOON_DAYS = 7;

function day(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
    timeZone: "UTC",
  });
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

export function trialCopy(t: TrialCopyInput): TrialCopy | null {
  if (!t.is_trial || !t.trial_ends_at) return null;

  if (t.expired) {
    return {
      tone: "ended",
      headline: `Your free trial ended on ${day(t.trial_ends_at)}.`,
      detail:
        "Your classes are read-only: you and your students can still see every grade, and you can export them. " +
        "To keep grading with Veradic, bring it to your school.",
    };
  }

  const left = t.days_left ?? 0;
  const capHit =
    t.submissions_limit !== null && t.submissions_used >= t.submissions_limit;
  if (capHit) {
    return {
      tone: "soon",
      headline: "Your classes have used every graded homework in the free trial.",
      detail: `Students can't turn in new homework until your school is on Veradic. Your trial runs until ${day(t.trial_ends_at)}.`,
    };
  }

  const classes =
    t.sections_limit !== null
      ? `${t.sections_used} of ${plural(t.sections_limit, "class", "classes")} used`
      : null;
  const headline =
    left <= TRIAL_SOON_DAYS
      ? `${plural(left, "day", "days")} left in your free trial.`
      : `Free trial: ${plural(left, "day", "days")} left.`;
  return {
    tone: left <= TRIAL_SOON_DAYS ? "soon" : "calm",
    headline,
    detail: [classes, `Ends ${day(t.trial_ends_at)}.`].filter(Boolean).join(" · "),
  };
}
