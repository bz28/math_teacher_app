/**
 * Self-serve teacher signup and the free trial (api/routes/teacher_signup.py,
 * api/routes/teacher_trial.py). Kept out of api.ts, which is already far
 * past the file-size line.
 */
import { apiFetch, type TokenPair } from "./api";

export interface TrialStatus {
  is_trial: boolean;
  trial_ends_at: string | null;
  days_left: number | null;
  expired: boolean;
  sections_used: number;
  sections_limit: number | null;
  submissions_used: number;
  submissions_limit: number | null;
  upgrade_url: string;
}

export const teacherSignup = {
  /** Save the signup and email its confirmation link. No account yet. */
  start(data: { name: string; email: string; password: string; school_name?: string }) {
    return apiFetch<{ email: string; link_expires_in_hours: number }>("/auth/teacher-signup", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },

  /** A fresh link for a pending signup (answers the same either way). */
  resend(email: string) {
    return apiFetch<{ status: string }>("/auth/teacher-signup/resend", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
  },

  /** The link's token: creates the account and signs in. */
  verify(token: string) {
    return apiFetch<TokenPair>("/auth/teacher-signup/verify", {
      method: "POST",
      body: JSON.stringify({ token }),
    });
  },
};

export function trialStatus() {
  return apiFetch<TrialStatus>("/teacher/trial");
}
