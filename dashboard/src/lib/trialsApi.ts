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
  submissions: number;
}

export const trialsApi = {
  list: () => request<{ trials: TrialRow[]; limits: TrialLimits }>("/admin/trials"),
  extend: (schoolId: string, days: number) =>
    mutate<{ trial_ends_at: string }>(`/admin/trials/${schoolId}/extend`, "POST", { days }),
};
