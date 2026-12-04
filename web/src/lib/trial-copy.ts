/**
 * What the teacher portal says about a self-serve teacher's plan: the
 * banner (from GET /teacher/trial) and the plan-limit dialog (from a
 * `plan_limit` refusal). Pure, so every state's wording is pinned by
 * trial-copy.test.ts.
 */

export interface TrialCopyInput {
  is_trial: boolean;
  plan: "trial" | "teacher" | null;
  trial_ends_at: string | null;
  days_left: number | null;
  expired: boolean;
  sections_used: number;
  sections_limit: number | null;
  students_used: number;
  students_limit: number | null;
  submissions_used: number;
  submissions_limit: number | null;
  submissions_monthly: boolean;
}

export type TrialTone = "calm" | "soon" | "ended";

export interface TrialCopy {
  tone: TrialTone;
  headline: string;
  detail: string;
  /** Offer the paid Teacher plan's checkout next to the school path. */
  offerTeacherPlan: boolean;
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

export function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

function usage(t: TrialCopyInput): string[] {
  const parts: string[] = [];
  if (t.sections_limit !== null)
    parts.push(`${t.sections_used} of ${plural(t.sections_limit, "class", "classes")}`);
  if (t.students_limit !== null)
    parts.push(`${t.students_used} of ${plural(t.students_limit, "student", "students")}`);
  return parts;
}

export function trialCopy(t: TrialCopyInput): TrialCopy | null {
  if (t.plan === "teacher") {
    const capHit = t.submissions_limit !== null && t.submissions_used >= t.submissions_limit;
    return capHit
      ? {
          tone: "soon",
          headline: "Your classes have used this month's graded homework on the Teacher plan.",
          detail: "Students can turn in again on the 1st. For more, bring Veradic to your school or district.",
          offerTeacherPlan: false,
        }
      : {
          tone: "calm",
          headline: "Teacher plan",
          detail: [
            ...usage(t),
            t.submissions_limit !== null
              ? `${t.submissions_used} of ${t.submissions_limit} graded homework this month`
              : null,
          ]
            .filter(Boolean)
            .join(" · "),
          offerTeacherPlan: false,
        };
  }

  if (!t.is_trial || !t.trial_ends_at) return null;

  if (t.expired) {
    return {
      tone: "ended",
      headline: `Your free trial ended on ${day(t.trial_ends_at)}.`,
      detail:
        "Your classes are read-only: you and your students can still see every grade, and you can export them. " +
        "Keep going on your own with the Teacher plan, or bring Veradic to your whole school or district.",
      offerTeacherPlan: true,
    };
  }

  const left = t.days_left ?? 0;
  const capHit = t.submissions_limit !== null && t.submissions_used >= t.submissions_limit;
  if (capHit) {
    return {
      tone: "soon",
      headline: "Your classes have used every graded homework in the free trial.",
      detail: `Students can't turn in new homework until you're on a plan. Your trial runs until ${day(t.trial_ends_at)}.`,
      offerTeacherPlan: true,
    };
  }

  const headline =
    left <= TRIAL_SOON_DAYS
      ? `${plural(left, "day", "days")} left in your free trial.`
      : `Free trial: ${plural(left, "day", "days")} left.`;
  return {
    tone: left <= TRIAL_SOON_DAYS ? "soon" : "calm",
    headline,
    detail: [...usage(t), `Ends ${day(t.trial_ends_at)}.`].join(" · "),
    offerTeacherPlan: left <= TRIAL_SOON_DAYS,
  };
}

/** The body of a `plan_limit` refusal (api/main.py plan_limit_handler). */
export interface PlanLimitBody {
  plan: "trial" | "teacher";
  limit: "sections" | "students";
  maximum: number;
}

export interface PlanLimitCopy {
  title: string;
  body: string;
}

export function planLimitCopy(b: PlanLimitBody): PlanLimitCopy {
  const what = b.limit === "sections" ? plural(b.maximum, "class", "classes") : plural(b.maximum, "student", "students");
  const plan = b.plan === "teacher" ? "Teacher plan" : "free trial";
  const more = b.limit === "sections" ? "more classes" : "more students";
  return {
    title: `You've reached your ${plan}'s limit.`,
    body:
      `The ${plan} includes ${what}. For ${more}, bring Veradic to your whole school or district: ` +
      "school and district licenses cover every teacher and student, with onboarding and support included.",
  };
}
