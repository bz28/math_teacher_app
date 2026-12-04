// Self-serve teacher trials (api/routes/admin_trials.py). Its own module
// because api.ts is already past the file-size line.
import { mutate, request } from "./api";

export type TrialState = "active" | "expired" | "paying";

export interface TrialRow {
  school_id: string;
  teacher_id: string;
  teacher_name: string;
  teacher_email: string;
  /** "Where do you teach?" from signup; null when they skipped it. */
  teaches_at: string | null;
  /** Signed up with a consumer address (Gmail and the like): allowed, flagged. */
  personal_email: boolean;
  is_active: boolean;
  started_at: string;
  trial_ends_at: string;
  state: TrialState;
  sections: number;
  students: number;
  submissions: number;
  last_submission_at: string | null;
  cost_usd: number;
}

export interface TrialLimits {
  days: number;
  sections: number;
  students: number;
  submissions: number;
  /** Limits of a paying (Teacher plan) row; its turn-ins are per month. */
  teacher_plan?: { sections: number; students: number; submissions_per_month: number };
}

export const trialsApi = {
  list: () => request<{ trials: TrialRow[]; limits: TrialLimits }>("/admin/trials"),
  move: (schoolId: string, targetSchoolId: string) =>
    mutate<{
      school_id: string;
      school_name: string;
      teachers: number;
      students: number;
      courses: number;
      teacher_plan_still_billing: boolean;
    }>(`/admin/trials/${schoolId}/move`, "POST", { school_id: targetSchoolId }),
  extend: (schoolId: string, days: number) =>
    mutate<{ trial_ends_at: string }>(`/admin/trials/${schoolId}/extend`, "POST", { days }),
};
