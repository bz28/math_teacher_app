"use client";

import { create } from "zustand";
import {
  auth as authApi,
  startSession,
  clearTokens,
  hasStoredTokens,
  isMfaChallenge,
  onSchoolAccessEnded,
  onSessionEnded,
  ApiError,
  type User,
} from "@/lib/api";

/** Login outcome surfaced to the caller. `mfa_required` means the
 *  user must complete an MFA challenge via `verifyMfa()` before being
 *  considered logged in. */
export type LoginOutcome = { mfa_required: false } | { mfa_required: true };

interface AuthState {
  user: User | null;
  loading: boolean;
  error: string | null;

  /** The session ended while the user was signed in, without them
   *  signing out here (see onSessionEnded). AuthGuard uses it to send
   *  them to sign in and back to the page they were on. */
  sessionEnded: boolean;

  /** Pending MFA challenge — set after a login() call that returned an
   *  MFA-required response. Cleared by verifyMfa() success, cancelMfa(),
   *  or any other login(). */
  pendingMfa: { mfaPendingToken: string; email: string } | null;

  /** Try to restore session from stored tokens. */
  loadUser: () => Promise<void>;

  /** Submit password. If the account has MFA enabled, returns
   *  {mfa_required: true} and the caller must follow up with
   *  verifyMfa(code). Otherwise the user is fully logged in. */
  login: (email: string, password: string) => Promise<LoginOutcome>;

  /** Submit the 6-digit MFA code to complete login. Uses the pending
   *  challenge stashed by the prior login() call. */
  verifyMfa: (code: string) => Promise<void>;

  /** Discard the pending MFA challenge — e.g. user clicks "back" from
   *  the code entry screen. */
  cancelMfa: () => void;

  register: (data: {
    email: string;
    password: string;
    name: string;
    grade_level: number;
    role?: "student" | "teacher";
    invite_token?: string;
    section_invite_token?: string;
    join_code?: string;
    accept_terms: boolean;
  }) => Promise<void>;

  logout: () => void;

  deleteAccount: (password: string) => Promise<void>;

  /** Record that the current user has seen a persona's onboarding tour.
   *  Optimistically updates the in-memory user so the tour won't
   *  auto-remount this session, then persists via the API. A failed
   *  POST is swallowed — onboarding state is non-critical and the next
   *  /auth/me reconciles it. */
  markTourSeen: (persona: string) => Promise<void>;

  /** Agree to the current Terms and Privacy Policy (one-time screen). */
  acceptTerms: () => Promise<void>;
  requestDeletion: () => Promise<void>;

  clearError: () => void;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  user: null,
  loading: true,
  error: null,
  sessionEnded: false,
  pendingMfa: null,

  async loadUser() {
    if (!hasStoredTokens()) {
      set({ loading: false });
      return;
    }
    try {
      const user = await authApi.me();
      set({ user, loading: false, sessionEnded: false });
    } catch (err) {
      // Only clear tokens on definitive auth rejection (401).
      // Network errors and server errors leave tokens intact so the
      // user isn't logged out by a transient failure.
      const isAuthError = err instanceof ApiError && err.status === 401;
      if (isAuthError) {
        clearTokens();
      }
      set({ user: null, loading: false });
    }
  },

  async login(email, password) {
    set({ loading: true, error: null, pendingMfa: null });
    try {
      const result = await authApi.login(email, password);
      if (isMfaChallenge(result)) {
        set({
          loading: false,
          pendingMfa: { mfaPendingToken: result.mfa_pending_token, email },
        });
        return { mfa_required: true };
      }
      startSession(result);
      const user = await authApi.me();
      set({ user, loading: false, sessionEnded: false });
      return { mfa_required: false };
    } catch (err) {
      // A 401 here is a wrong email or password. The API says "Invalid
      // credentials" (the mobile app and API tests rely on that wording);
      // the web form says it in words a student or teacher would use.
      const message =
        (err as ApiError)?.status === 401
          ? "That email and password don't match. Try again, or reset your password."
          : ((err as ApiError)?.message ?? "Login failed. Please try again.");
      set({ loading: false, error: message });
      throw err;
    }
  },

  async verifyMfa(code) {
    const pending = get().pendingMfa;
    if (!pending) {
      throw new Error("No pending MFA challenge");
    }
    set({ loading: true, error: null });
    try {
      const tokens = await authApi.loginVerifyMfa(pending.mfaPendingToken, code);
      startSession(tokens);
      const user = await authApi.me();
      set({ user, loading: false, sessionEnded: false, pendingMfa: null });
    } catch (err) {
      const message =
        (err as ApiError)?.message ?? "Code verification failed.";
      // Some errors (expired, too many attempts, invalid challenge)
      // mean the pending token is no longer usable — clear it so the
      // UI drops back to the password step. "Incorrect code" leaves
      // the challenge intact so the user can try again.
      const fatal =
        err instanceof ApiError &&
        err.status === 401 &&
        !/incorrect code/i.test(err.message);
      set({
        loading: false,
        error: message,
        pendingMfa: fatal ? null : get().pendingMfa,
      });
      throw err;
    }
  },

  cancelMfa() {
    set({ pendingMfa: null, error: null });
  },

  async register(data) {
    set({ loading: true, error: null });
    try {
      const tokens = await authApi.register(data);
      startSession(tokens);
      const user = await authApi.me();
      set({ user, loading: false, sessionEnded: false });
    } catch (err) {
      const message =
        (err as ApiError)?.message ?? "Registration failed. Please try again.";
      set({ loading: false, error: message });
      throw err;
    }
  },

  logout() {
    clearTokens();
    set({ user: null, loading: false, error: null, sessionEnded: false, pendingMfa: null });
  },

  async deleteAccount(password: string) {
    await authApi.deleteAccount(password);
    clearTokens();
    set({ user: null, loading: false, error: null });
  },

  async requestDeletion() {
    await authApi.requestDeletion();
    const current = get().user;
    if (current) set({ user: { ...current, deletion_requested_at: new Date().toISOString() } });
  },

  async acceptTerms() {
    await authApi.acceptTerms();
    const current = get().user;
    if (current) set({ user: { ...current, needs_terms_acceptance: false } });
  },

  async markTourSeen(persona: string) {
    const current = get().user;
    if (current && !current.tours_seen.includes(persona)) {
      set({ user: { ...current, tours_seen: [...current.tours_seen, persona] } });
    }
    try {
      await authApi.markTourSeen(persona);
    } catch {
      // Non-critical — the optimistic update already prevents a
      // re-mount this session, and the next /auth/me reconciles state.
    }
  },

  clearError() {
    set({ error: null });
  },
}));

onSessionEnded(() => {
  // Only a session someone was using can be "ended" — a stale token
  // rejected on the sign-in page is just a fresh visit.
  if (useAuthStore.getState().user) {
    useAuthStore.setState({ user: null, loading: false, sessionEnded: true });
  }
});

onSchoolAccessEnded(() => {
  const user = useAuthStore.getState().user;
  if (user && !user.school_access_ended) {
    useAuthStore.setState({ user: { ...user, school_access_ended: true } });
  }
});
