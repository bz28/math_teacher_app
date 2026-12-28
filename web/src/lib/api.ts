/**
 * API client for the FastAPI backend.
 * Mirrors mobile/src/services/api.ts — same endpoints, same auth flow.
 */

// Types generated from the backend OpenAPI spec (`pnpm gen:api` →
// api-schema.gen.ts). A CI drift gate keeps the generated file in sync
// with the backend Pydantic schemas. This file is being incrementally
// migrated onto these names batch by batch; the extraction/submission
// contract types below are the first batch, the rest stay hand-written
// for follow-up batches.
import type { components } from "./api-schema.gen";
import { stablePhotoUrls } from "./submission-photos.ts";
import type { DraftState } from "./student-history.ts";

type Schemas = components["schemas"];
export type StudentContext = Schemas["StudentContext"];
export type DraftHomework = Schemas["DraftHomework"];
export type Drafts = Schemas["Drafts"];

const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/v1";
const DEFAULT_TIMEOUT = 15_000;
const LLM_TIMEOUT = 30_000;
const SESSION_CREATE_TIMEOUT = 90_000;
// A Learn tutor reply (the practice Learn chat and a Learn session's
// respond): the tutor thinks first (median ~5 s, slowest
// replayed ~20 s); the server's worst case is 2 attempts of 45 s plus a
// 1 s backoff (api/core/tutor.py TUTOR_WORST_CASE_S = 91 s). This sits
// above it with margin, so the student hears how the reply ended instead
// of a client-side timeout while the server is still answering.
const TUTOR_TIMEOUT = 120_000;
// An inline AI grade: the server allows the grader 300s (a long homework's
// reasoning streams at ~70 tokens/s), plus margin for the round trip.
const AI_GRADE_TIMEOUT = 330_000;
// A streamed integrity turn fails on SILENCE, not duration: the server
// sends a heartbeat comment every ~5s while its agent loop works, so only
// a server (or connection) that has really gone quiet trips this. A long
// but healthy turn — six model calls run past 15s in prod — never does.
// The overall cap stays above the loop's worst case so a server that
// keeps the connection open but never finishes still surfaces.
const TURN_STREAM_IDLE_TIMEOUT = 15_000;
const TURN_STREAM_MAX_TIMEOUT = 90_000;

// A homework submit carries every page inline as base64, so its wall-
// clock is the student's upload speed, not our server. A fixed timeout
// punishes slow links: at 30s, four phone photos (~24MB on the wire)
// aborted every time on a ~5 Mbps home upload — the browser cancelled
// mid-body, the API never saw the POST, and the student got the
// "trouble reaching our servers" banner (prod, 2026-09-14). Budget by
// size instead: a floor for the round-trip plus the bytes at a
// pessimistic 100 KB/s, capped so a genuinely dead link still fails.
const UPLOAD_TIMEOUT_FLOOR_MS = 30_000;
const UPLOAD_TIMEOUT_CEILING_MS = 10 * 60_000;
const UPLOAD_SLOW_LINK_BYTES_PER_SEC = 100 * 1024;

export function uploadTimeoutFor(bodyBytes: number): number {
  const transferMs = (bodyBytes / UPLOAD_SLOW_LINK_BYTES_PER_SEC) * 1000;
  return Math.min(UPLOAD_TIMEOUT_CEILING_MS, UPLOAD_TIMEOUT_FLOOR_MS + transferMs);
}

// ── Types ──

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

/** Returned from /auth/login when the account has MFA enabled. The
 *  client must collect a 6-digit code from the user and POST to
 *  /auth/login/verify-mfa with this pending_token to receive real
 *  tokens. See api/core/mfa.py for the server-side contract. */
export interface MfaChallenge {
  mfa_required: true;
  mfa_pending_token: string;
}

/** Discriminated union of the two /auth/login response shapes. Callers
 *  must check `mfa_required` before treating the value as a TokenPair. */
export type LoginResult = TokenPair | MfaChallenge;

export function isMfaChallenge(r: LoginResult): r is MfaChallenge {
  return (r as MfaChallenge).mfa_required === true;
}

export interface User {
  id: string;
  email: string;
  name: string;
  grade_level: number;
  role: string;
  school_id: string | null;
  school_name: string | null;
  subscription_tier: string;
  subscription_status: string;
  subscription_provider: string | null;
  subscription_expires_at: string | null;
  is_pro: boolean;
  /** A teacher whose school was deactivated: the API refuses every teacher
   *  route, and the app shows why in place of the portal. */
  school_access_ended: boolean;
  is_preview: boolean;
  mfa_enabled: boolean;
  /** First-run onboarding tours already seen, keyed by persona
   *  ("teacher" | "student" | "personal"). A persona's tour
   *  auto-mounts only while its key is absent. */
  tours_seen: string[];
  /** True until the user agrees to the current Terms and Privacy Policy;
   *  the app shows the one-time agreement screen (TermsUpdateGate). */
  needs_terms_acceptance: boolean;
  /** When this school student asked for their account to be deleted,
   *  while their teacher hasn't decided. Null = no open request. */
  deletion_requested_at: string | null;
  /** When this teacher confirmed their school authorized Veradic; a class
   *  needs it before its first student joins. */
  school_authorized_at: string | null;
}

export interface DeletionRequest {
  student_id: string;
  name: string;
  email: string;
  requested_at: string;
}

export interface InviteData {
  email: string;
  school_name: string;
  school_id: string;
}

export interface SectionInviteData {
  email: string;
  section_id: string;
  section_name: string;
  course_id: string;
  course_name: string;
  school_name: string;
}

export interface EnrolledCourse {
  id: string;
  name: string;
  subject: string;
  grade_level: number | null;
  section_id: string;
  section_name: string;
  teacher_name: string;
}

export interface StepDetail {
  title?: string;
  description: string;
  final_answer: string | null;
  choices: string[] | null;
}

export interface SessionResponse {
  id: string;
  problem: string;
  problem_type: string;
  current_step: number;
  total_steps: number;
  status: "active" | "completed" | "abandoned";
  mode: string;
  subject: string;
  steps: StepDetail[];
}

export interface StepResponse {
  action: "completed" | "evaluate_response" | "show_step";
  feedback: string;
  current_step: number;
  total_steps: number;
  is_correct: boolean;
}

export interface PracticeProblem {
  question: string;
  answer: string;
  distractors?: string[];
}

export interface PracticeGenerateResponse {
  problems: PracticeProblem[];
}

export interface PracticeCheckResponse {
  is_correct: boolean;
}

export interface ImageExtractResponse {
  problems: string[];
  confidence: "high" | "medium" | "low";
}

export interface DiagnosisStep {
  step_description: string;
  status: "correct" | "error" | "skipped" | "suboptimal" | "unclear";
  student_work: string | null;
  feedback: string | null;
}

export interface DiagnosisResult {
  steps: DiagnosisStep[];
  summary: string;
  has_issues: boolean;
  overall_feedback: string;
}

export interface WorkSubmitResponse {
  id: string;
  diagnosis: DiagnosisResult | null;
}

export interface SessionHistoryItem {
  id: string;
  problem: string;
  status: string;
  current_step: number;
  total_steps: number;
  created_at: string;
}

export interface SessionHistoryResponse {
  items: SessionHistoryItem[];
  has_more: boolean;
}

/** One flagged problem on the Review (weak-spots) page — work the
 *  diagnosis pipeline flagged, deduped by problem text. */
export interface WeakSpotItem {
  problem_text: string;
  summary: string;
  submitted_at: string;
  session_id: string | null;
  issue_count: number;
}

export interface WeakSpotsResponse {
  items: WeakSpotItem[];
}

export interface EntitlementLimits {
  daily_sessions_used: number;
  daily_sessions_limit: number | null;
  daily_scans_used: number;
  daily_scans_limit: number | null;
  daily_chats_used: number;
  daily_chats_limit: number | null;
}

export interface EntitlementsResponse {
  is_pro: boolean;
  subscription_tier: string;
  subscription_status: string;
  subscription_expires_at: string | null;
  limits: EntitlementLimits;
  gated_features: string[];
}

// ── Error ──

/**
 * Shape of FastAPI error response bodies. `detail` is the standard
 * field; the other fields are populated by specific error paths
 * (e.g. entitlement gating).
 */
export interface ApiErrorBody {
  /** A plain string on the app's own `HTTPException(detail=...)` errors.
   *  FastAPI's own 422s put an ARRAY of `{loc, msg, type}` here instead
   *  — see `apiErrorMessage`. */
  detail?: string | ValidationIssue[];
  entitlement?: string;
  is_limit?: boolean;
  message?: string;
  [key: string]: unknown;
}

/** One entry in FastAPI's 422 `detail` array. */
interface ValidationIssue {
  loc?: (string | number)[];
  msg?: string;
  type?: string;
}

/**
 * A human-readable message for an error body.
 *
 * `detail` is a string for every `HTTPException` the app raises, but
 * FastAPI's request-validation failures put an ARRAY of issue objects
 * there. Passing that array to `new Error()` stringifies it to
 * "[object Object]", which is what a teacher was shown when a field
 * failed validation — a dead end with no indication of what to change.
 * Render the field name and reason instead.
 */
export function apiErrorMessage(status: number, body: ApiErrorBody): string {
  const detail = body.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((issue) => {
        // `loc` is like ["body", "rubric", "notes"]; the last segment is
        // the field the teacher can actually act on. Drop the framing.
        const field = issue.loc?.[issue.loc.length - 1];
        const msg = issue.msg ?? "is not valid";
        return typeof field === "string" && field !== "body"
          ? `${field}: ${msg}`
          : msg;
      })
      .join("; ");
  }
  if (typeof body.message === "string" && body.message) return body.message;
  return `API error ${status}`;
}

export class ApiError extends Error {
  // Written as fields + assignment rather than constructor parameter
  // properties: those are the one TypeScript feature Node's
  // type-stripping can't execute, and they made this whole module
  // unimportable from a `node --test` file. EntitlementError below
  // already does it this way.
  public status: number;
  public body: ApiErrorBody;

  constructor(status: number, body: ApiErrorBody) {
    super(apiErrorMessage(status, body));
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

/**
 * Thrown when the network request never reached a server response —
 * `fetch` itself rejected (DNS failure, TCP refused, CORS preflight
 * blocked, container down) or the request was aborted via timeout.
 * Distinct from `ApiError`, which represents an HTTP response the
 * server actually returned. UI surfaces use this distinction to show
 * a "service unavailable" banner vs. an inline error message.
 *
 * Default messages are user-facing — anywhere this `.message` ends
 * up rendered (toast, inline error) reads as plain English rather
 * than the literal browser error.
 */
export class NetworkError extends Error {
  public cause: "fetch_failed" | "timeout";

  constructor(cause: "fetch_failed" | "timeout", message?: string) {
    super(
      message ??
        (cause === "timeout"
          ? "The request took too long. Please try again."
          : "Can't reach our servers right now. Please try again in a moment."),
    );
    this.name = "NetworkError";
    this.cause = cause;
  }
}

// ── API health pub/sub ──
//
// Tracks whether requests are currently failing with NetworkError so
// any subscribed component can render a "service unavailable" UI.
// One consecutive failure flips the state — outages are rare enough
// that we don't bother debouncing, and a flicker is preferable to
// users staring at a frozen form for 30 seconds. Any successful
// request flips it back.
type ApiHealthListener = (down: boolean) => void;
const apiHealthListeners = new Set<ApiHealthListener>();
let apiHealthDown = false;

function setApiHealth(down: boolean) {
  if (apiHealthDown === down) return;
  apiHealthDown = down;
  apiHealthListeners.forEach((fn) => fn(down));
}

export const apiHealth = {
  isDown(): boolean {
    return apiHealthDown;
  },
  subscribe(fn: ApiHealthListener): () => void {
    apiHealthListeners.add(fn);
    return () => apiHealthListeners.delete(fn);
  },
};

export class EntitlementError extends ApiError {
  public entitlement: string;
  public isLimit: boolean;

  constructor(status: number, body: ApiErrorBody) {
    super(status, body);
    this.name = "EntitlementError";
    this.entitlement = body.entitlement ?? "";
    this.isLimit = body.is_limit ?? false;
    this.message = body.message ?? "Feature requires Pro subscription";
  }
}

// ── Token storage ──

const TOKEN_KEY = "veradic_access_token";
const REFRESH_KEY = "veradic_refresh_token";

function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

function getRefreshToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(REFRESH_KEY);
}

/** Write the tokens for the CURRENT session. Says nothing about whose
 *  session it is — a silent refresh mid-preview goes through here too,
 *  so it must not touch the preview stash. To begin a new session, use
 *  {@link startSession}. */
export function saveTokens(tokens: TokenPair) {
  localStorage.setItem(TOKEN_KEY, tokens.access_token);
  localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
}

/** Begin a session for a newly authenticated person: any preview the
 *  last one left behind is over.
 *
 *  This exists so the decision can't be forgotten. Clearing the stash
 *  used to live inside saveTokens, which was wrong (refreshes go
 *  through it); moving it to the call sites made it a rule three of
 *  them had to remember, and the next sign-in path added — SSO, magic
 *  link, admin impersonation — would silently reintroduce the bug.
 *  Sign-in paths call this; nothing else should. */
export function startSession(tokens: TokenPair) {
  clearPreviewStash();
  saveTokens(tokens);
}

export function clearTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  clearPreviewStash();
}

export function hasStoredTokens(): boolean {
  return !!getAccessToken() && !!getRefreshToken();
}

// ── Session ended ──

/** Called when this tab's session ends without the user asking: the
 *  server rejected the refresh token, or another tab signed out. The
 *  page is still open and still looks signed in, so without this every
 *  click after it fails with "Not authenticated" — in prod a teacher
 *  lost 6 grade saves, 6 reports and an approve that way before
 *  realising (2026-10-18). A deliberate sign-out in THIS tab does not
 *  call it; that tab already knows. */
const sessionEndedListeners = new Set<() => void>();
let watchingOtherTabs = false;

export function onSessionEnded(listener: () => void): () => void {
  sessionEndedListeners.add(listener);
  if (!watchingOtherTabs && typeof window !== "undefined") {
    watchingOtherTabs = true;
    // Tabs share one localStorage, so a sign-out anywhere signs out
    // everywhere. `storage` fires only in the OTHER tabs; key is null
    // when the whole store was cleared.
    window.addEventListener("storage", (e) => {
      if ((e.key === TOKEN_KEY || e.key === null) && !getAccessToken()) {
        notifySessionEnded();
      }
    });
  }
  return () => {
    sessionEndedListeners.delete(listener);
  };
}

function notifySessionEnded() {
  for (const listener of sessionEndedListeners) listener();
}

/** The API's refusal for a teacher whose school was deactivated
 *  (`TEACHER_ACCESS_ENDED_DETAIL` in api/middleware/auth.py). /auth/me
 *  flags it on load; this catches a school deactivated while the tab was
 *  open, so the next teacher request swaps in the access-ended screen
 *  instead of an error inside whatever dialog made it. */
const SCHOOL_ACCESS_ENDED_DETAIL =
  "Your school's Veradic access has ended. Contact your school administrator.";
const schoolAccessEndedListeners = new Set<() => void>();

function noticeSchoolAccessEnded(status: number, body: { detail?: unknown }) {
  if (status === 403 && body.detail === SCHOOL_ACCESS_ENDED_DETAIL) {
    for (const listener of schoolAccessEndedListeners) listener();
  }
}

export function onSchoolAccessEnded(listener: () => void): () => void {
  schoolAccessEndedListeners.add(listener);
  return () => {
    schoolAccessEndedListeners.delete(listener);
  };
}

// ── Preview mode token stash ──

const TEACHER_TOKEN_KEY = "veradic_teacher_access_token";
const TEACHER_REFRESH_KEY = "veradic_teacher_refresh_token";

/** Drop a stashed teacher session. A preview ends when its owner signs
 *  out or a different session signs in — NOT when tokens are merely
 *  rewritten, which happens on every silent refresh mid-preview. */
export function clearPreviewStash() {
  localStorage.removeItem(TEACHER_TOKEN_KEY);
  localStorage.removeItem(TEACHER_REFRESH_KEY);
}

/** Stash teacher tokens and swap to the preview student tokens. */
export function enterPreviewMode(studentTokens: TokenPair) {
  // Drop anything stale first. Otherwise a leftover stash could survive
  // a preview entered with no current tokens, and "Back to teacher
  // view" would install someone else's session.
  clearPreviewStash();
  const teacherAccess = getAccessToken();
  const teacherRefresh = getRefreshToken();
  if (teacherAccess) localStorage.setItem(TEACHER_TOKEN_KEY, teacherAccess);
  if (teacherRefresh) localStorage.setItem(TEACHER_REFRESH_KEY, teacherRefresh);
  saveTokens(studentTokens);
}

/** Restore teacher tokens and clear the stash. Returns true if stash existed. */
export function exitPreviewMode(): boolean {
  const teacherAccess = localStorage.getItem(TEACHER_TOKEN_KEY);
  const teacherRefresh = localStorage.getItem(TEACHER_REFRESH_KEY);
  if (!teacherAccess || !teacherRefresh) return false;
  // Restore directly rather than via startSession: this is the same
  // person resuming their own session, not a new one signing in.
  localStorage.setItem(TOKEN_KEY, teacherAccess);
  localStorage.setItem(REFRESH_KEY, teacherRefresh);
  clearPreviewStash();
  return true;
}

/** Check if we're currently in preview mode (teacher tokens stashed). */
export function isInPreviewMode(): boolean {
  return !!localStorage.getItem(TEACHER_TOKEN_KEY);
}

// ── Refresh deduplication ──

/**
 * Structured outcome of a refresh attempt. The previous design used a
 * boolean return plus a module-level `lastRefreshWasAuthRejection`
 * flag to communicate the second bit of information. That flag was
 * racy: it lived outside any single request's lifecycle, so when
 * multiple in-flight 401s converged on a shared refresh promise, a
 * later refresh could mutate the flag between an earlier caller's
 * "did it succeed?" check and its "should I clear tokens?" check —
 * occasionally clearing tokens after a transient failure (silent
 * logout) or leaving stale tokens after a real auth rejection.
 *
 * Returning the outcome through the promise eliminates the shared
 * state: each caller awaits and reads its own answer.
 */
type RefreshResult = "success" | "auth_rejected" | "transient_error";

let refreshPromise: Promise<RefreshResult> | null = null;

async function refreshAccessToken(): Promise<RefreshResult> {
  if (refreshPromise) return refreshPromise;
  // Checked before a promise is shared, not inside it: an early return
  // there skipped the `finally` that resets `refreshPromise`, so the
  // rejection was cached for the life of the tab. Every later refresh —
  // even after signing in again — then "failed" without reaching the
  // server, and the tab signed its user out every 15 minutes until a
  // full reload (prod, 2026-10-18: no /auth/refresh request in the
  // whole session, 16 actions failed "Not authenticated").
  const rt = getRefreshToken();
  if (!rt) return "auth_rejected";

  refreshPromise = (async () => {
    try {
      const res = await fetch(`${BASE_URL}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: rt }),
      });
      if (res.status === 401) {
        // Another tab may have signed in, or rotated the token, while
        // this request was in flight. The session in storage is then
        // newer than the one the server just rejected — use it rather
        // than wipe it.
        const current = getRefreshToken();
        if (current && current !== rt) return "success" as const;
        return "auth_rejected" as const;
      }
      if (!res.ok) return "transient_error" as const;
      const data: TokenPair = await res.json();
      saveTokens(data);
      return "success" as const;
    } catch {
      return "transient_error" as const;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

// ── Core fetch ──

/** Endpoints where a 401 means "these credentials are wrong", not "this
 *  session expired" — refreshing would be pointless, and on the sign-in
 *  paths there is no session to refresh yet.
 *
 *  This used to be `path.startsWith("/auth/")`, which was too broad by
 *  half. `/auth/me` is an ordinary session-authenticated endpoint that
 *  merely lives under the same prefix, and AuthProvider calls it on
 *  every mount AND every tab focus. So fifteen minutes after signing
 *  in — the moment the access token lapsed — the next focus event got a
 *  401 that skipped refresh entirely, and the caller cleared BOTH
 *  tokens. The week-long refresh token was thrown away unused, and the
 *  student was bounced to the login screen mid-homework. In production
 *  this showed up as 87 of 90 sessions in a day never rotating once,
 *  and students signing in 6-12 times daily.
 *
 *  Prefix-matched, so `/auth/login` also covers `/auth/login/verify-mfa`.
 *  Everything else under `/auth/` — `/auth/me`, `/auth/entitlements`,
 *  `/auth/enrolled-courses`, `/auth/invite/section/claim` — is
 *  session-authenticated and MUST go through the normal refresh path. */
const CREDENTIAL_PATHS = [
  "/auth/login",
  "/auth/register",
  "/auth/refresh",
  "/auth/check-email",
  "/auth/forgot-password",
  "/auth/set-password",
] as const;

export function isCredentialPath(path: string): boolean {
  return CREDENTIAL_PATHS.some((p) => path.startsWith(p));
}

async function apiFetch<T>(
  path: string,
  options: RequestInit & {
    timeout?: number;
    /** Reads a successful response's body in place of `res.json()`, with
     *  the timeout still running — for a streamed body, which can take as
     *  long as the request itself. */
    read?: (res: Response) => Promise<T>;
  } = {},
  // Set only by the post-refresh retry below. Bounds the retry at one
  // attempt: without it, an endpoint that keeps 401ing after a
  // SUCCESSFUL refresh (token revoked mid-flight, user deactivated,
  // role changed) recurses forever, re-refreshing and burning a
  // refresh-token row every lap. Dormant while /auth/me skipped the
  // refresh branch entirely; widening that branch is exactly what would
  // have woken it, on the most-called endpoint in the app.
  retried = false,
): Promise<T> {
  const { timeout = DEFAULT_TIMEOUT, read, ...fetchOpts } = options;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);

  const token = getAccessToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(fetchOpts.headers as Record<string, string> | undefined),
  };

  let res: Response;
  try {
    res = await fetch(`${BASE_URL}${path}`, {
      ...fetchOpts,
      headers,
      signal: controller.signal,
    });
  } catch (e) {
    // `fetch` only rejects when the request never received a response
    // (DNS failure, TCP refused, CORS preflight blocked by a dead
    // backend, abort from our own timeout). We flip the global health
    // state so the ServiceStatusBanner can render, then re-throw a
    // typed error so individual callers can still react if they want.
    clearTimeout(timer);
    const isTimeout = (e as { name?: string }).name === "AbortError";
    setApiHealth(true);
    throw new NetworkError(isTimeout ? "timeout" : "fetch_failed");
  }

  try {
    // Any response from the server — even a 5xx — means the backend
    // is reachable. Clear the down flag so the banner hides.
    if (apiHealthDown) setApiHealth(false);

    if (res.status === 401) {
      // A 401 on a credential endpoint means bad credentials, so there
      // is nothing to refresh. Everywhere else it means the access
      // token lapsed — swap in a fresh one and replay the request once.
      if (!isCredentialPath(path) && !retried) {
        const result = await refreshAccessToken();
        if (result === "success") {
          clearTimeout(timer);
          return apiFetch(path, options, true);
        }
        // Only clear tokens on a definitive auth rejection. Transient
        // errors (network blip, 5xx) leave tokens intact so a later
        // retry can succeed without forcing a re-login.
        if (result === "auth_rejected") {
          clearTokens();
          notifySessionEnded();
        }
      }
      const body = await res.json().catch(() => ({}));
      throw new ApiError(401, body);
    }

    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      if (res.status === 403 && body.error === "entitlement_required") {
        throw new EntitlementError(res.status, body);
      }
      noticeSchoolAccessEnded(res.status, body);
      throw new ApiError(res.status, body);
    }

    if (read) {
      try {
        return await read(res);
      } catch (e) {
        if (e instanceof ApiError) throw e;
        // The body broke off — our own timeout, or the connection
        // dropped. To the caller that's the same as a fetch that never
        // got a response, so it reads the same way.
        const isTimeout = (e as { name?: string }).name === "AbortError";
        setApiHealth(true);
        throw new NetworkError(isTimeout ? "timeout" : "fetch_failed");
      }
    }
    if (res.status === 204) return undefined as T;
    return res.json();
  } finally {
    clearTimeout(timer);
  }
}

// ── Auth endpoints ──

/** Split complete server-sent events off the front of `buffer`. Returns
 *  them and whatever's left (a partial event still arriving). Comment
 *  lines (`:`) are dropped. */
export function parseSseEvents(buffer: string): {
  events: { event: string; data: string }[];
  rest: string;
} {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: { event: string; data: string }[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (!line || line.startsWith(":")) continue;
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
      if (field === "event") event = value;
      else if (field === "data") data.push(value);
    }
    if (data.length) events.push({ event, data: data.join("\n") });
  }
  return { events, rest };
}

/** Read /turn/stream: forward `delta`s, resolve on `done`, and turn an
 *  `error` into the ApiError the unstreamed /turn would have thrown. */
async function readTurnStream(
  res: Response,
  onText: (bubble: number, text: string) => void,
  idleTimeout: number,
): Promise<IntegrityStateResponse> {
  if (!res.body) throw new TypeError("no response body");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await readWithin(reader, idleTimeout);
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parsed = parseSseEvents(buffer);
    buffer = parsed.rest;
    for (const { event, data } of parsed.events) {
      if (event === "delta") {
        const d = JSON.parse(data) as { bubble: number; text: string };
        onText(d.bubble, d.text);
      } else if (event === "done") {
        void reader.cancel();
        return JSON.parse(data) as IntegrityStateResponse;
      } else if (event === "error") {
        const e = JSON.parse(data) as { status: number; detail: string };
        throw new ApiError(e.status, { detail: e.detail });
      }
    }
  }
  throw new TypeError("the stream ended without a result");
}

/** One `reader.read()`, abandoned (and the stream cancelled) when nothing
 *  arrives for `ms`. Rejects as an AbortError, like our request timeout. */
async function readWithin<T>(
  reader: ReadableStreamDefaultReader<T>,
  ms: number,
): Promise<ReadableStreamReadResult<T>> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const silence = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(Object.assign(new Error("the stream went quiet"), { name: "AbortError" }));
      void reader.cancel();
    }, ms);
  });
  try {
    return await Promise.race([reader.read(), silence]);
  } finally {
    clearTimeout(timer);
  }
}

export const auth = {
  checkEmail(email: string) {
    return apiFetch<{ available: boolean }>("/auth/check-email", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
  },

  validateInvite(token: string) {
    return apiFetch<InviteData>(`/auth/invite/${token}`);
  },

  validateSectionInvite(token: string) {
    return apiFetch<SectionInviteData>(`/auth/invite/section/${token}`);
  },

  claimSectionInvite(token: string) {
    return apiFetch<{ status: string; section_id: string }>(
      "/auth/invite/section/claim",
      { method: "POST", body: JSON.stringify({ token }) },
    );
  },

  register(data: {
    email: string;
    password: string;
    name: string;
    grade_level: number;
    role?: "student" | "teacher";
    invite_token?: string;
    section_invite_token?: string;
    join_code?: string;
    /** The required agreement checkbox; the server refuses signup without it. */
    accept_terms: boolean;
  }) {
    return apiFetch<TokenPair>("/auth/register", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },

  login(email: string, password: string) {
    return apiFetch<LoginResult>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  loginVerifyMfa(mfaPendingToken: string, code: string) {
    return apiFetch<TokenPair>("/auth/login/verify-mfa", {
      method: "POST",
      body: JSON.stringify({ mfa_pending_token: mfaPendingToken, code }),
    });
  },

  mfaEnable() {
    return apiFetch<void>("/auth/mfa/enable", { method: "POST" });
  },

  mfaDisable(password: string) {
    return apiFetch<void>("/auth/mfa/disable", {
      method: "POST",
      body: JSON.stringify({ password }),
    });
  },

  /** Personal-data export — returns everything Veradic holds about
   *  the requesting user (account, activity summary, role-specific
   *  records). For teachers this satisfies the PA Personnel Files Act
   *  data-access requirement. */
  myData() {
    return apiFetch<Record<string, unknown>>("/auth/my-data");
  },

  me() {
    return apiFetch<User>("/auth/me");
  },

  /** Record agreement to the current Terms and Privacy Policy. 204. */
  acceptTerms() {
    return apiFetch<void>("/auth/me/accept-terms", { method: "POST" });
  },

  /** Mark a persona's first-run onboarding tour as seen. Idempotent on
   *  the server — safe to call again when re-running the tour from the
   *  menu. Returns 204 (no body). */
  markTourSeen(persona: string) {
    return apiFetch<void>("/auth/me/tour-seen", {
      method: "POST",
      body: JSON.stringify({ persona }),
    });
  },

  entitlements() {
    return apiFetch<EntitlementsResponse>("/auth/entitlements");
  },

  enrolledCourses() {
    return apiFetch<{ courses: EnrolledCourse[] }>("/auth/enrolled-courses");
  },

  forgotPassword(email: string) {
    return apiFetch<{ status: string }>("/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
  },

  setPassword(token: string, password: string) {
    return apiFetch<{ status: string }>("/auth/set-password", {
      method: "POST",
      body: JSON.stringify({ token, password }),
    });
  },

  deleteAccount(password: string) {
    return apiFetch<void>("/auth/account", {
      method: "DELETE",
      body: JSON.stringify({ password }),
    });
  },

  /** A school's student asking for their account to be deleted; one of
   *  their teachers approves or declines. 204, and asking again is a no-op. */
  requestDeletion() {
    return apiFetch<void>("/auth/account/deletion-request", { method: "POST" });
  },
};

// ── Session endpoints ──

export const session = {
  create(data: {
    problem: string;
    mode: "learn" | "practice";
    subject: string;
    image_base64?: string;
    section_id?: string;
  }) {
    return apiFetch<SessionResponse>("/session", {
      method: "POST",
      body: JSON.stringify(data),
      timeout: SESSION_CREATE_TIMEOUT,
    });
  },

  get(sessionId: string) {
    return apiFetch<SessionResponse>(`/session/${sessionId}`);
  },

  respond(
    sessionId: string,
    data: { student_response: string; request_advance: boolean },
  ) {
    // A Learn chat runs the tutor (api/core/session.py → step_chat).
    return apiFetch<StepResponse>(`/session/${sessionId}/respond`, {
      method: "POST",
      body: JSON.stringify(data),
      timeout: TUTOR_TIMEOUT,
    });
  },

  similar(sessionId: string) {
    return apiFetch<{ similar_problem: string }>(
      `/session/${sessionId}/similar`,
      {
        method: "POST",
        timeout: SESSION_CREATE_TIMEOUT,
      },
    );
  },

  history(
    filter: { subject: string } | { section_id: string },
    limit = 20,
    offset = 0,
  ) {
    const params = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
      ...filter,
    });
    return apiFetch<SessionHistoryResponse>(`/session/history?${params}`);
  },

  abandon(sessionId: string) {
    return apiFetch<{ status: string }>(`/session/${sessionId}/abandon`, {
      method: "POST",
    });
  },

  createMockTest(problem: string, allProblems?: string[]) {
    return apiFetch<{ id: string }>("/session/mock-test", {
      method: "POST",
      body: JSON.stringify({ problem, all_problems: allProblems ?? [] }),
    });
  },

  completeMockTest(
    sessionId: string,
    data: { total_questions: number; correct_count: number },
  ) {
    return apiFetch<{ status: string }>(
      `/session/mock-test/${sessionId}/complete`,
      {
        method: "POST",
        body: JSON.stringify(data),
      },
    );
  },

  createPracticeBatch(problem: string) {
    return apiFetch<{ id: string }>("/session/practice-batch", {
      method: "POST",
      body: JSON.stringify({ problem }),
    });
  },

  completePracticeBatch(
    sessionId: string,
    data: { total_questions: number; correct_count: number },
  ) {
    return apiFetch<{ status: string }>(
      `/session/practice-batch/${sessionId}/complete`,
      {
        method: "POST",
        body: JSON.stringify(data),
      },
    );
  },
};

// ── Practice endpoints ──

export const practice = {
  generate(data: { problem?: string; problems?: string[]; count?: number; subject: string; image_base64?: string; difficulty?: string }) {
    return apiFetch<PracticeGenerateResponse>("/practice/generate", {
      method: "POST",
      body: JSON.stringify(data),
      timeout: SESSION_CREATE_TIMEOUT,
    });
  },

  check(data: {
    question: string;
    correct_answer: string;
    user_answer: string;
    subject: string;
  }) {
    return apiFetch<PracticeCheckResponse>("/practice/check", {
      method: "POST",
      body: JSON.stringify(data),
      timeout: LLM_TIMEOUT,
    });
  },
};

// ── Weak-spots (Review) endpoints ──

export const weakSpots = {
  /** Flagged problems for the signed-in learner, deduped by problem.
   *  `subject` is required by the backend. */
  list(subject: string, limit = 20) {
    const params = new URLSearchParams({
      subject,
      limit: String(limit),
    });
    return apiFetch<WeakSpotsResponse>(`/weak-spots?${params}`);
  },
};

// ── Image endpoints ──

export const image = {
  extract(imageBase64: string, subject: string) {
    return apiFetch<ImageExtractResponse>("/image/extract", {
      method: "POST",
      body: JSON.stringify({ image_base64: imageBase64, subject }),
      timeout: LLM_TIMEOUT,
    });
  },
};

// ── Work endpoints ──

export const work = {
  submit(data: {
    image_base64: string;
    problem_text: string;
    user_answer: string;
    user_was_correct: boolean;
    subject: string;
  }) {
    return apiFetch<WorkSubmitResponse>("/work/submit", {
      method: "POST",
      body: JSON.stringify(data),
      timeout: SESSION_CREATE_TIMEOUT,
    });
  },
};

// ── Student endpoints ──

export const student = {
  joinSection(joinCode: string) {
    return apiFetch<{ status: string; section_id: string }>("/teacher/join", {
      method: "POST",
      body: JSON.stringify({ join_code: joinCode }),
    });
  },
};

// ── Teacher endpoints ──

export interface TeacherCourse {
  id: string;
  name: string;
  subject: string;
  grade_level: number | null;
  status: string;
  section_count: number;
  doc_count: number;
  /** Any homework in the course, by any of its teachers: it then opens
   *  on Homework rather than Sections. */
  has_homework: boolean;
  /** Submissions waiting on the teacher across all published HWs in
   *  this course. Mirrors the math used by the Submissions tab inbox
   *  so the courses dashboard never disagrees with what's inside. */
  to_review: number;
  /** Flagged submissions across all published HWs, every kind. */
  flagged: number;
  /** The flagged count by kind (api/core/flagged.py): the understanding
   *  check is worth a look; the photo or reading is the problem; the
   *  homework was too long for the AI grader. They add up to `flagged`. */
  worth_a_look: number;
  photo_problems: number;
  too_long: number;
  /** Soonest upcoming due date among published HWs in the course.
   *  Null when nothing is upcoming (overdue is captured by to_review). */
  next_due_at: string | null;
  created_at: string;
}

/** Per-course onboarding milestones driving the first-run "Set up your
 *  class" checklist on the course workspace. Each flag is an EXISTS
 *  probe on the backend. */
export interface CourseSetupStatus {
  has_section: boolean;
  has_student: boolean;
  has_materials: boolean;
  has_homework: boolean;
  has_published_grade: boolean;
}

export interface TeacherSection {
  id: string;
  name: string;
  student_count: number;
  join_code: string | null;
  enrollment_open: boolean;
}

export interface TeacherSectionInvite {
  id: string;
  email: string;
  status: string;
  expires_at: string;
  created_at: string;
}

export interface TeacherSectionDetail {
  id: string;
  name: string;
  join_code: string | null;
  enrollment_open: boolean;
  students: { id: string; name: string; email: string }[];
  pending_invites: TeacherSectionInvite[];
}

export type InviteStudentResult =
  | { status: "enrolled"; student_id: string }
  | { status: "invited"; invite: TeacherSectionInvite };

export interface TeacherDocument {
  id: string;
  filename: string;
  file_type: string;
  file_size: number;
  /** Required — every document lives under a real unit. The
   *  Uncategorized bucket was removed; null is no longer reachable. */
  unit_id: string;
  created_at: string;
}

export interface TeacherUnit {
  id: string;
  name: string;
  position: number;
  parent_id: string | null;
  created_at: string;
  /** Number of documents directly attached to this unit. The teacher's
   *  delete-folder dialog rolls up own + direct subfolders to mirror
   *  the backend's "block delete if any descendant has content" check. */
  document_count: number;
  /** Number of question-bank items directly attached to this unit.
   *  Same rollup story as document_count. */
  question_count: number;
}

export interface TeacherAssignment {
  id: string;
  course_id: string;
  unit_ids: string[];
  title: string;
  /** Free-form student-visible instructions (e.g. "Show all work, no
   *  calculators"). Plain text with optional inline LaTeX. Null when
   *  the teacher hasn't authored any. */
  description: string | null;
  type: string;
  source_type: string | null;
  status: string;
  due_at: string | null;
  late_policy: string;
  /** The homework this was made from: the source of a practice set, or
   *  of a homework duplicated from another course. Null otherwise. */
  source_homework_id: string | null;
  section_ids: string[];
  section_names: string[];
  /** Number of problems in this assignment, cheaply derived from
   *  content.problem_ids on the backend. */
  problem_count: number;
  total_students: number;
  submitted: number;
  graded: number;
  /** Submitted (non-preview) submissions the teacher doesn't stand
   *  behind yet — reviewed_at IS NULL (an AI grade awaiting Approve, or
   *  a hand grade with problems still unscored). A submission with no
   *  grade row yet counts too. The honest "owes review" signal,
   *  unlike `graded` (final_score, set automatically on submit). */
  to_review: number;
  /** Submissions whose grade has been released to the student view
   *  (grade_published_at set by "Publish grades"). */
  published: number;
  /** Published grades edited since (the student still sees the old
   *  one) — a republish the teacher still owes. */
  republish: number;
  /** Students who haven't turned it in whose own due date (an
   *  extension) is still ahead — not missing yet. */
  extended: number;
  /** AI-generated problems originated by this HW that are still
   *  awaiting the teacher's approve/reject decision before they can
   *  join the problem list. Mirrors the "N problems need your review"
   *  banner count on the HW detail page — surfacing it on the list
   *  card lets the teacher spot drafts with work waiting on them
   *  without opening each one. */
  pending_review: number;
  avg_score: number | null;
  created_at: string;
}

/** A homework's own grading rubric. All fields optional. The AI grader
 *  reads them as labeled criteria alongside the class's rules and its
 *  full/partial credit guidance (`ClassRubric`). */
export interface TeacherRubric {
  common_mistakes?: string;
  notes?: string;
  /** Class rules (the course's rubric) this homework opts out of, by id. */
  skipped_rule_ids?: string[];
  /** Only on a grade's `rubric_snapshot`: the class rules the grade was
   *  made under. Never sent on a write. */
  rules?: GradedRule[];
  /** Only on a grade's `rubric_snapshot`: the class's credit guidance
   *  the grade was made under (absent = the defaults). */
  full_credit?: string;
  partial_credit?: string;
}

/** A class's grading rubric: its rules, plus the guidance the AI uses
 *  for any mistake no rule covers (null = the default text). */
export interface ClassRubric {
  rules: ClassRubricRule[];
  rev: number;
  full_credit: string | null;
  partial_credit: string | null;
  method_costs: MethodCosts;
}

/** What breaking a question's method tag costs on this class, in percent
 *  of the problem: ignoring a required method caps it; an answer not in
 *  the required form loses a share. */
export interface MethodCosts {
  ignored_method_cap: number;
  wrong_form_deduct: number;
}

/** What a homework's problems are worth. `by_problem` is keyed by
 *  problem id; `total` is their sum. `custom` = the teacher set
 *  problems by hand (else the total is split evenly). */
export interface HomeworkPoints {
  total: number;
  by_problem: Record<string, number>;
  custom: boolean;
}

/** One feature a correct graph must show, worth whole points. A linked
 *  item takes its class rule's points. `values_to_check`: numbers the
 *  question and answer key never give (the AI worked them out). */
export interface GraphChecklistItem {
  text: string;
  points: number;
  rule_id: string | null;
  rule_text: string | null;
  /** What the linked rule makes this item worth, when it sets points
   *  (the save counts it so); null: the item keeps its own points. */
  rule_points: number | null;
  values_to_check: string[];
}

/** A graph question's checklist as this homework grades it. */
export interface GraphChecklist {
  items: GraphChecklistItem[];
  graph_points: number;
  problem_points: number | null;
  teacher_edited: boolean;
  /** The teacher has looked at it: she edited it or said it looks
   *  right. False for anything the AI wrote and nobody has checked. */
  checked: boolean;
  /** She edited it, then the question or answer key changed: her items
   *  stay, but she hasn't checked them against the new text. */
  key_changed: boolean;
  /** Names this exact checklist; Looks right sends it back. */
  version: string;
  /** False: the AI read the question as asking for no drawing. */
  asks_for_drawing: boolean;
}

/** Per graph problem on a homework: its checklist (null = not written
 *  yet) and whether it can have one (false: no answer key yet). */
export interface HomeworkGraphChecklist {
  checklist: GraphChecklist | null;
  can_write: boolean;
}

/** One of a class's grading rules — every homework in the course
 *  inherits it unless that homework skips it. `points` is how much a
 *  problem loses when the rule is broken (null: the AI sizes it). */
export interface ClassRubricRule {
  id: string;
  text: string;
  points: number | null;
  added_at: string | null;
}

/** A class rule as the grader saw it, frozen on a grade's snapshot. */
export interface GradedRule {
  id: string;
  text: string;
  points: number | null;
}

/** A rule as the settings editor sends it: no id = a new rule. */
export interface ClassRubricRuleInput {
  id?: string;
  text: string;
  points: number | null;
}

/** One line in a problem's itemized grade receipt — the AI's
 *  justification for a single point change. `points_off` is the percent
 *  the AI deducted for this error (0 for a credit/full-marks line);
 *  `reason` is the human-readable explanation; `step_ref` is a 1-based
 *  index into the problem's `student_steps` the error anchors to (null
 *  when it isn't tied to a specific step). The receipt's score reconciles
 *  to `100 − Σ points_off`, which equals the entry's `percent`. */
export interface GradeDeduction {
  points_off: number;
  reason: string;
  step_ref: number | null;
  /** The class rule this deduction applied, if any (id into the grade's
   *  `rubric_snapshot.rules`). */
  rule_id?: string | null;
  /** Where the deduction came from: a class rule (fixed points), the
   *  AI's own judgment (sized by the AI, rounded to half a point), or a
   *  graph checklist item the drawing doesn't show (the item's points).
   *  Absent on grades made before points existed and on hand edits. */
  source?: "class_rule" | "ai_judgment" | "graph_checklist" | "method_requirement" | null;
  /** On a `method_requirement` line: the broken tag's type. Such a line
   *  can be 0 points (the score was already under the class's cap). */
  method_tag?: MethodTagType | null;
}

/** A question's method tag (api/core/method_requirements.py): what it
 *  restricts about how it's answered. Drawing is not one; it is
 *  `requires_drawing`. */
export type MethodTagType = "no_solving" | "required_method" | "exact_form" | "show_prove";

export interface MethodTag {
  type: MethodTagType;
  /** The question's own wording that sets it (may be empty, except for
   *  a required method). */
  phrase: string;
  /** Who found it: the keyword net, the AI, or the teacher. */
  source: "ai" | "keyword" | "teacher";
}

/** The grader's report on one tag for one student's work. */
export interface MethodCheck {
  type: MethodTagType;
  phrase: string;
  followed: "yes" | "no" | "unclear";
  evidence: string;
}

/** One reusable grading setup the teacher already authored on another
 *  assignment. Powers the "Copy grading setup from another homework"
 *  picker on the grading-setup card — reuses existing
 *  `Assignment.rubric` data, no new storage. The endpoint only returns
 *  assignments whose rubric is non-empty. */
export interface RubricSource {
  id: string;
  title: string;
  course_name: string;
  type: string;
  rubric: TeacherRubric;
  created_at: string;
}

/** Per-problem grade row. Shape matches the SubmissionGrade.breakdown
 *  JSON persisted by the grade endpoint — `score_status` drives the
 *  Full/Partial/Zero pill; `percent` is the committed numeric value.
 *  `confidence` is set by the AI grader (null when grade was entered by
 *  the teacher manually, or on historical rows before the field existed).
 *  `deductions` is the AI's itemized ledger that justifies `percent` — it
 *  is the AI's justification for the AI's number, so it is dropped the
 *  moment a teacher overrides the score (the ledger no longer reconciles).
 *  Absent/null on historical rows and on teacher-authored grades. */
export interface GradeBreakdownEntry {
  problem_id: string;
  score_status: "full" | "partial" | "zero";
  percent: number;
  confidence: number | null;
  feedback: string | null;
  deductions?: GradeDeduction[] | null;
  /** On a tagged problem the AI graded: each tag, and whether the work
   *  followed it. A "no" or "unclear" wants the teacher's eyes. */
  method_checks?: MethodCheck[] | null;
}

/** One row per (published HW × section) pair in the Submissions tab
 *  inbox feed. Aggregates computed server-side so the tab renders
 *  with a single GET. */
export interface SubmissionsInboxRow {
  assignment_id: string;
  assignment_title: string;
  section_id: string;
  section_name: string;
  due_at: string | null;
  total_students: number;
  submitted: number;
  /** Flagged submissions, every kind (api/core/flagged.py). */
  flagged: number;
  /** The flagged count by kind; they add up to `flagged`. */
  worth_a_look: number;
  photo_problems: number;
  too_long: number;
  /** Graded but not yet published to students. */
  to_grade: number;
  /** Already published, but the teacher has edited the grade since.
   *  Students still see the old published snapshot — teacher must
   *  republish to ship the edits. Folded into the "to release" pill. */
  dirty: number;
  /** Published — students can see these grades. */
  published: number;
  /** Of `to_grade + dirty`, the grades already approved (a hand grade,
   *  an Approve ✓, or an approved grade edited since): only Publish is
   *  left for these. */
  to_publish: number;
}

/** Why a submission is in the teacher's "Needs you today" triage queue.
 *  Priority order, most urgent first:
 *    flagged  — integrity flagged it (needs a human verdict)
 *    overdue  — past due and still not graded/released
 *    ungraded — submitted, not yet graded/released
 *    dirty    — published, but the teacher edited the grade since */
export type NeedsAttentionReason = "flagged" | "overdue" | "ungraded" | "dirty";

/** One row in the cross-course "Needs you today" queue. Pure routing
 *  metadata — no grades, scores, or answers. Deep-links into the review
 *  surface for (course_id × assignment_id × section_id), focusing the
 *  student. */
export interface NeedsAttentionItem {
  submission_id: string;
  student_id: string;
  student_name: string;
  course_id: string;
  course_name: string;
  subject: string;
  assignment_id: string;
  assignment_title: string;
  section_id: string;
  section_name: string;
  due_at: string | null;
  reason: NeedsAttentionReason;
  /** A grade not yet released that still wants Approve ✓ (an AI grade
   *  nobody approved). */
  to_approve: boolean;
  /** A grade not yet released that's already approved — only Publish is
   *  left. With `to_approve`, the section's share of the review page's
   *  "Publish N grades". */
  to_publish: boolean;
  /** The review page's Flagged chip (same rule as `isFlagged`). */
  flagged: boolean;
  /** Which kind of flag, when flagged: the understanding check is worth
   *  a look ("check"), or the photo or reading is the problem
   *  ("reading"), or the homework was too long for the AI grader
   *  ("too_long"). Home shows them apart and none in alarm red. */
  flag_kind: "check" | "reading" | "too_long" | null;
  /** The review page's "can't be AI-graded" note (unreadable / no
   *  reading) — the teacher grades these from the photo. */
  cant_ai_grade: boolean;
}

/** One row per (student × section enrollment) in the Grades tab roster.
 *  Counts are scoped to assigned+past-due HWs; avg excludes missing. */
export interface GradesRosterRow {
  student_id: string;
  name: string;
  section_id: string;
  section_name: string;
  assigned_count: number;
  graded_count: number;
  missing_count: number;
  /** Mean of published final_scores across assigned HWs. Null if
   *  the student has no published grades yet. */
  avg_percent: number | null;
}

/** Response from the Grades tab roster endpoint. `sections` drives
 *  the filter dropdown (always the full set for the course). */
export interface GradesRosterResponse {
  sections: { id: string; name: string }[];
  students: GradesRosterRow[];
}

/** One gradebook cell. Only `published` carries a score — the Grades
 *  tab is the final record, so a draft number never appears. */
export type GradebookCell =
  | {
      state: "published";
      submission_id: string;
      score: number;
      /** Points the late policy took off, already out of `score`. */
      late_penalty: number;
      published_at: string;
      is_late: boolean;
      /** The AI's original suggestion; null when graded by hand. */
      ai_score: number | null;
      /** Edited since publishing; students still see `score`. */
      edited_since_publish: boolean;
    }
  | { state: "not_published"; submission_id: string; is_late: boolean }
  | { state: "turned_in"; submission_id: string; is_late: boolean }
  | { state: "missing" }
  | { state: "not_turned_in" };

export interface GradebookAssignment {
  id: string;
  title: string;
  due_at: string | null;
  /** Mean of this column's published scores. */
  avg_percent: number | null;
  counted_count: number;
  /** What the homework is worth: its problems' points added up. */
  total_points: number;
}

export interface GradebookStudent {
  student_id: string;
  name: string;
  /** Mean of published scores; missing work is not counted. */
  avg_percent: number | null;
  counted_count: number;
  assigned_count: number;
  missing_count: number;
  /** Keyed by assignment id; every column has a cell. */
  cells: Record<string, GradebookCell>;
}

/** One section's gradebook — newest homework first. */
export interface GradebookResponse {
  section: { id: string; name: string };
  assignments: GradebookAssignment[];
  students: GradebookStudent[];
}

/** One HW row on the student detail page. Covers both graded
 *  (final_score set) and still-being-graded (final_score null) HWs —
 *  the detail page shows every published HW assigned to the section
 *  so nothing disappears while the teacher is mid-grading. */
export interface StudentGradePublishedHw {
  assignment_id: string;
  title: string;
  due_at: string | null;
  graded_at: string | null;
  /** Null when the grade hasn't been published yet — row renders as
   *  "Not graded yet" instead of a score. */
  final_score: number | null;
  teacher_notes: string | null;
  /** A grade that exists but isn't published, so the row doesn't read
   *  "Not graded yet": an AI grade awaiting the teacher's approval, a
   *  finished one awaiting only Publish, or a hand grade covering only
   *  some problems. Null once published or when there's no grade. */
  draft_state: DraftState | null;
  /** The draft score that would publish (late penalty and edits in). */
  draft_score: number | null;
  /** Included so the detail page can link into the review page. */
  section_id: string;
}

/** One missing HW row (past due, no submission from this student). */
export interface StudentGradeMissingHw {
  assignment_id: string;
  title: string;
  due_at: string | null;
}

/** Full published-grade record for one student in one section. */
export interface StudentGradesResponse {
  student: {
    id: string;
    name: string;
    section_id: string;
    section_name: string;
  };
  overall_avg: number | null;
  class_avg: number | null;
  graded_count: number;
  missing_count: number;
  published_hws: StudentGradePublishedHw[];
  missing_hws: StudentGradeMissingHw[];
}

/**
 * One student's ungraded practice/learn engagement, for the teacher's
 * student-detail page. Insight only — no scores, no raw answers. Mirrors
 * GET /teacher/.../students/{id}/practice-activity.
 */
export interface StudentPracticeActivityResponse {
  student: {
    id: string;
    name: string;
    section_id: string;
    section_name: string;
  };
  practiced_count: number;
  learn_walkthroughs: number;
  last_active: string | null;
  outcome_breakdown: {
    first_try: number;
    retry: number;
    revealed: number;
    learn_completed: number;
  };
  /** Bank items the student most often retried/revealed, worst-first. */
  struggle_items: StudentStruggleItem[];
}

export interface StudentStruggleItem {
  bank_item_id: string;
  /** Bank-item title — the concept label. */
  concept: string;
  retry_count: number;
  revealed_count: number;
  struggle_count: number;
}

/** Student Insights tab — one section's graded-homework read. Mirrors
 *  GET /teacher/courses/{c}/sections/{s}/insights
 *  (api/routes/teacher_insights.py). */
export type SectionInsightsResponse = Schemas["SectionInsightsResponse"];
export type InsightsHomework = Schemas["InsightsHomework"];
export type InsightsProblem = Schemas["InsightsProblem"];
export type InsightsPractice = Schemas["InsightsPractice"];

/** Who in each of a practice set's periods has practiced it, and how
 *  many answered each problem. Mirrors GET /teacher/assignments/{id}/practiced
 *  (api/routes/teacher_practice_activity.py). Ungraded: no scores. */
export type SetPracticed = Schemas["SetPracticed"];
export type PracticedSection = Schemas["PracticedSection"];

/** A teacher's "Report a problem" — the context is a snapshot of what
 *  they were looking at, so every field is nullable. */
export interface TeacherReportPayload {
  kind: string;
  note: string | null;
  page_url: string | null;
  submission_id: string | null;
  assignment_id: string | null;
  course_id: string | null;
  section_id: string | null;
  student_id: string | null;
  problem_id: string | null;
  problem_position: number | null;
  ai_grade: {
    score_status: string;
    percent: number;
    confidence: number | null;
    reasoning: string;
  } | null;
  teacher_grade: { score_status: string | null; percent: number | null } | null;
}

export const teacher = {
  deletionRequests() {
    return apiFetch<{ requests: DeletionRequest[] }>("/teacher/deletion-requests");
  },
  confirmSchoolAuthorization() {
    return apiFetch<void>("/teacher/school-authorization", { method: "POST" });
  },
  decideDeletionRequest(studentId: string, decision: "approve" | "decline") {
    return apiFetch<void>(`/teacher/deletion-requests/${studentId}/${decision}`, { method: "POST" });
  },
  courses() {
    return apiFetch<{ courses: TeacherCourse[] }>("/teacher/courses");
  },
  course(id: string) {
    return apiFetch<TeacherCourse>(`/teacher/courses/${id}`);
  },
  courseSetupStatus(id: string) {
    return apiFetch<CourseSetupStatus>(`/teacher/courses/${id}/setup-status`);
  },
  createCourse(data: { name: string; subject?: string; grade_level?: number }) {
    return apiFetch<{ id: string }>("/teacher/courses", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },
  updateCourse(id: string, data: { name: string }) {
    return apiFetch<{ status: string }>(`/teacher/courses/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },
  deleteCourse(id: string) {
    return apiFetch<{ status: string }>(`/teacher/courses/${id}`, { method: "DELETE" });
  },
  /** The class's grading rules — every homework in the course inherits them. */
  courseRubric(courseId: string) {
    return apiFetch<ClassRubric>(`/teacher/courses/${courseId}/rubric`);
  },
  /** Replace the class's rules. A rule sent with its id keeps it. `rev`
   *  is the revision the editor loaded; a 409 means the rules changed
   *  elsewhere since (reload and redo the edit). */
  updateCourseRubric(courseId: string, rules: ClassRubricRuleInput[], rev: number) {
    return apiFetch<ClassRubric>(`/teacher/courses/${courseId}/rubric`, {
      method: "PUT",
      body: JSON.stringify({ rules, rev }),
    });
  },
  /** Set what breaking a method tag costs (whole percents, 0–100). */
  updateCourseMethodCosts(courseId: string, costs: MethodCosts) {
    return apiFetch<ClassRubric>(`/teacher/courses/${courseId}/rubric/method-costs`, {
      method: "PUT",
      body: JSON.stringify(costs),
    });
  },
  /** Set the class's full/partial credit guidance (null = the default). */
  updateCourseCredit(
    courseId: string,
    credit: { full_credit: string | null; partial_credit: string | null },
  ) {
    return apiFetch<ClassRubric>(`/teacher/courses/${courseId}/rubric/credit`, {
      method: "PUT",
      body: JSON.stringify(credit),
    });
  },
  sections(courseId: string) {
    return apiFetch<{ sections: TeacherSection[] }>(`/teacher/courses/${courseId}/sections`);
  },
  section(courseId: string, sectionId: string) {
    return apiFetch<TeacherSectionDetail>(`/teacher/courses/${courseId}/sections/${sectionId}`);
  },
  createSection(courseId: string, name: string) {
    return apiFetch<{ id: string }>(`/teacher/courses/${courseId}/sections`, {
      method: "POST",
      body: JSON.stringify({ name }),
    });
  },
  deleteSection(courseId: string, sectionId: string) {
    return apiFetch<{ status: string }>(`/teacher/courses/${courseId}/sections/${sectionId}`, { method: "DELETE" });
  },
  renameSection(courseId: string, sectionId: string, name: string) {
    return apiFetch<{ status: string }>(`/teacher/courses/${courseId}/sections/${sectionId}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    });
  },
  setEnrollmentOpen(courseId: string, sectionId: string, open: boolean) {
    return apiFetch<{ status: string }>(`/teacher/courses/${courseId}/sections/${sectionId}`, {
      method: "PATCH",
      body: JSON.stringify({ enrollment_open: open }),
    });
  },
  inviteStudent(courseId: string, sectionId: string, email: string) {
    return apiFetch<InviteStudentResult>(
      `/teacher/courses/${courseId}/sections/${sectionId}/invites`,
      { method: "POST", body: JSON.stringify({ email }) },
    );
  },
  resendInvite(courseId: string, sectionId: string, inviteId: string) {
    return apiFetch<{ status: string; invite: TeacherSectionInvite }>(
      `/teacher/courses/${courseId}/sections/${sectionId}/invites/${inviteId}/resend`,
      { method: "POST" },
    );
  },
  revokeInvite(courseId: string, sectionId: string, inviteId: string) {
    return apiFetch<{ status: string }>(
      `/teacher/courses/${courseId}/sections/${sectionId}/invites/${inviteId}`,
      { method: "DELETE" },
    );
  },
  reportProblem(payload: TeacherReportPayload) {
    return apiFetch<{ id: string }>("/teacher/reports", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  removeStudent(courseId: string, sectionId: string, studentId: string) {
    return apiFetch<{ status: string }>(`/teacher/courses/${courseId}/sections/${sectionId}/students/${studentId}`, { method: "DELETE" });
  },
  generateJoinCode(courseId: string, sectionId: string) {
    return apiFetch<{ join_code: string }>(`/teacher/courses/${courseId}/sections/${sectionId}/join-code`, { method: "POST" });
  },
  documents(courseId: string) {
    return apiFetch<{ documents: TeacherDocument[] }>(`/teacher/courses/${courseId}/documents`);
  },
  document(courseId: string, docId: string) {
    return apiFetch<{
      id: string;
      filename: string;
      file_type: string;
      file_size: number;
      image_data: string | null;
      created_at: string;
    }>(`/teacher/courses/${courseId}/documents/${docId}`);
  },
  uploadDocument(courseId: string, data: { file_base64: string; filename: string; unit_id: string }) {
    return apiFetch<{
      id: string;
      filename: string;
      file_type: string;
      file_size: number;
      unit_id: string;
      created_at: string;
    }>(`/teacher/courses/${courseId}/documents`, {
      method: "POST",
      body: JSON.stringify(data),
    });
  },
  updateDocument(courseId: string, docId: string, data: { unit_id: string }) {
    return apiFetch<{ status: string }>(`/teacher/courses/${courseId}/documents/${docId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },
  deleteDocument(courseId: string, docId: string) {
    return apiFetch<{ status: string }>(`/teacher/courses/${courseId}/documents/${docId}`, { method: "DELETE" });
  },
  // Units
  units(courseId: string) {
    return apiFetch<{ units: TeacherUnit[] }>(`/teacher/courses/${courseId}/units`);
  },
  createUnit(courseId: string, data: { name: string; parent_id?: string | null }) {
    return apiFetch<{ id: string; name: string; position: number; parent_id: string | null }>(
      `/teacher/courses/${courseId}/units`,
      { method: "POST", body: JSON.stringify(data) },
    );
  },
  updateUnit(
    courseId: string,
    unitId: string,
    data: { name?: string; position?: number; parent_id?: string | null; clear_parent?: boolean },
  ) {
    return apiFetch<{ status: string }>(`/teacher/courses/${courseId}/units/${unitId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },
  deleteUnit(courseId: string, unitId: string) {
    return apiFetch<{ status: string }>(`/teacher/courses/${courseId}/units/${unitId}`, { method: "DELETE" });
  },
  // Assignments
  assignments(courseId: string) {
    return apiFetch<{ assignments: TeacherAssignment[] }>(`/teacher/courses/${courseId}/assignments`);
  },
  allAssignments() {
    return apiFetch<{ assignments: TeacherAssignment[] }>("/teacher/assignments");
  },
  /** A new draft copy of a homework, in its course or another of the
   *  teacher's: problems, grading rules, points and instructions, due
   *  when and for the sections picked here (never the source's). */
  duplicateAssignment(
    id: string,
    body: { course_id?: string; due_at?: string; section_ids?: string[] },
  ) {
    return apiFetch<{ id: string; title: string; status: string; course_id: string }>(
      `/teacher/assignments/${id}/duplicate`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },
  /** Assignments that already have a non-empty grading rubric, for the
   *  "Copy grading setup from another homework" picker. Lean projection
   *  (id/title/course/rubric) — no content or stats. */
  rubricSources() {
    return apiFetch<{ sources: RubricSource[] }>("/teacher/rubric-sources");
  },
  assignment(assignmentId: string) {
    return apiFetch<TeacherAssignment & {
      content: unknown;
      answer_key: unknown;
      rubric: TeacherRubric | null;
      points: HomeworkPoints;
      /** Keyed by problem id; only problems that require a drawing. */
      graph_checklists: Record<string, HomeworkGraphChecklist>;
      /** Each section it's on, with that section's due date. */
      section_due_dates: SectionDueDate[];
    }>(`/teacher/assignments/${assignmentId}`);
  },
  /** Set a homework's due dates, draft or published: one date for every
   *  section (`due_at`, or `clear_due_at`), or a date per section. With
   *  `dry_run` nothing is saved and the counts say what saving would do
   *  to work already turned in. */
  setDueDates(assignmentId: string, body: Partial<Schemas["DueDatesRequest"]>) {
    return apiFetch<Schemas["DueDatesResponse"]>(`/teacher/assignments/${assignmentId}/due-dates`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  createAssignment(courseId: string, data: {
    title: string; type: string; source_type?: string; due_at?: string;
    late_policy?: string; content?: unknown; answer_key?: unknown;
    /** Required: at least one unit. Multi-unit is for midterms / review HWs. */
    unit_ids: string[];
    document_ids?: string[]; bank_item_ids?: string[];
    /** What the homework is worth, split evenly (default 100). */
    total_points?: number;
  }) {
    return apiFetch<{ id: string; title: string; status: string }>(`/teacher/courses/${courseId}/assignments`, {
      method: "POST",
      body: JSON.stringify(data),
    });
  },
  /** Make a draft practice set from a homework: `count` new versions of
   *  each chosen problem (all by default) for the chosen periods (the
   *  homework's by default). Versions land in the teacher's review queue
   *  as jobs complete; the teacher publishes after approving. */
  cloneHomeworkAsPractice(
    courseId: string,
    hwId: string,
    body: Partial<Schemas["ClonePracticeRequest"]> = {},
  ) {
    return apiFetch<{
      id: string;
      title: string;
      status: string;
      source_homework_id: string;
      job_ids: string[];
    }>(
      `/teacher/courses/${courseId}/assignments/${hwId}/clone-as-practice`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },
  /** Write versions of more homework problems into a practice set made
   *  from that homework. Each version waits for the teacher's approval. */
  addPracticeProblems(
    courseId: string,
    practiceId: string,
    body: Partial<Schemas["PracticeProblemsRequest"]>,
  ) {
    return apiFetch<{ id: string; job_ids: string[] }>(
      `/teacher/courses/${courseId}/assignments/${practiceId}/practice-problems`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },
  updateAssignment(assignmentId: string, data: Record<string, unknown>) {
    return apiFetch<{ status: string }>(`/teacher/assignments/${assignmentId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },
  deleteAssignment(assignmentId: string) {
    return apiFetch<{ status: string }>(`/teacher/assignments/${assignmentId}`, { method: "DELETE" });
  },
  publishAssignment(assignmentId: string) {
    return apiFetch<{ status: string }>(`/teacher/assignments/${assignmentId}/publish`, { method: "POST" });
  },
  unpublishAssignment(assignmentId: string) {
    return apiFetch<{ status: string }>(`/teacher/assignments/${assignmentId}/unpublish`, { method: "POST" });
  },
  assignToSections(assignmentId: string, sectionIds: string[]) {
    return apiFetch<{ status: string }>(`/teacher/assignments/${assignmentId}/sections`, {
      method: "POST",
      body: JSON.stringify({ section_ids: sectionIds }),
    });
  },
  /** The homework's turn-ins, plus every personal due date on it
   *  (student id → ISO date) so the roster can show one on a student who
   *  hasn't turned anything in. */
  submissions(assignmentId: string) {
    return apiFetch<{ submissions: TeacherSubmissionRow[]; personal_due_dates: Record<string, string> }>(
      `/teacher/assignments/${assignmentId}/submissions`,
    );
  },
  /** Reopen this homework for one student until `dueAt` (ISO, with a
   *  time zone): their personal due date. If they'd turned it in, they
   *  may turn it in once more; their grade stands until they do. */
  reopenForStudent(assignmentId: string, studentId: string, dueAt: string) {
    return apiFetch<StudentReopen>(`/teacher/assignments/${assignmentId}/students/${studentId}/reopen`, {
      method: "POST",
      body: JSON.stringify({ due_at: dueAt }),
    });
  },
  /** Undo a reopen: the class due date applies to them again. */
  cancelReopenForStudent(assignmentId: string, studentId: string) {
    return apiFetch<StudentReopen>(`/teacher/assignments/${assignmentId}/students/${studentId}/reopen`, {
      method: "DELETE",
    });
  },
  /** Inbox feed for the Submissions tab — one row per (published
   *  HW × section) pair with aggregate counts. See backend comment
   *  for the shape. */
  submissionsInbox(courseId: string) {
    return apiFetch<{ rows: SubmissionsInboxRow[] }>(
      `/teacher/courses/${courseId}/submissions-inbox`,
    );
  },
  /** Cross-course "Needs you today" triage queue — one row per
   *  submission needing the teacher, prioritized (flagged → overdue →
   *  ungraded → dirty). Routing metadata only; no grades leak. */
  needsAttention() {
    return apiFetch<{ items: NeedsAttentionItem[]; total: number }>(
      "/teacher/needs-attention",
    );
  },
  /** The teacher's draft homework, most recently edited first (a few;
   *  `total` counts them all). Home's "Drafts in progress". */
  drafts() {
    return apiFetch<Drafts>("/teacher/drafts");
  },
  /** Grades tab roster — one row per (student × section). Only
   *  counts HWs that are published, assigned, and past due. */
  gradesRoster(courseId: string, sectionId?: string) {
    const qs = sectionId ? `?section_id=${sectionId}` : "";
    return apiFetch<GradesRosterResponse>(
      `/teacher/courses/${courseId}/grades${qs}`,
    );
  },
  /** One section's gradebook grid: every student × every homework. */
  gradebook(courseId: string, sectionId: string) {
    return apiFetch<GradebookResponse>(
      `/teacher/courses/${courseId}/sections/${sectionId}/gradebook`,
    );
  },
  /** Trigger a CSV download of the gradebook. Pulls the bytes via
   *  authenticated fetch, then builds an in-page anchor and clicks it
   *  to drop the file into the user's Downloads. Bearer auth on the
   *  request precludes the simpler `<a href>` approach since `<a>`
   *  can't carry custom headers.
   *
   *  `sectionId` is optional and respected when provided so the
   *  download matches the active section filter on the Grades tab. */
  async exportGradesCSV(courseId: string, sectionId?: string): Promise<void> {
    const qs = sectionId ? `?section_id=${sectionId}` : "";
    const path = `/teacher/courses/${courseId}/grades/export.csv${qs}`;
    const token = getAccessToken();
    const res = await fetch(`${BASE_URL}${path}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      noticeSchoolAccessEnded(res.status, body);
      throw new ApiError(res.status, body);
    }
    const blob = await res.blob();
    // Server sends a content-disposition with a date-stamped filename;
    // parse it back out so the saved file matches what the backend
    // produced rather than picking a generic frontend default.
    const cd = res.headers.get("Content-Disposition") ?? "";
    const match = cd.match(/filename="?([^";]+)"?/i);
    const filename = match?.[1] ?? "grades.csv";
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
  /** Beside a student's grades: their other courses with this teacher,
   *  and the understanding checks they finished here (summary only). */
  studentContext(courseId: string, sectionId: string, studentId: string) {
    return apiFetch<Schemas["StudentContext"]>(
      `/teacher/courses/${courseId}/sections/${sectionId}/students/${studentId}/context`,
    );
  },
  /** Full published-grade record for one student in one section. */
  studentGrades(courseId: string, sectionId: string, studentId: string) {
    return apiFetch<StudentGradesResponse>(
      `/teacher/courses/${courseId}/sections/${sectionId}/students/${studentId}/grades`,
    );
  },
  /** One student's ungraded practice/learn engagement (insight, not a
   *  grade): practiced count, last-active, outcome mix, walkthroughs,
   *  and the concepts they worked hardest on. */
  studentPracticeActivity(courseId: string, sectionId: string, studentId: string) {
    return apiFetch<StudentPracticeActivityResponse>(
      `/teacher/courses/${courseId}/sections/${sectionId}/students/${studentId}/practice-activity`,
    );
  },
  /** Student Insights for one section: homework coverage, the selected
   *  homework's whole-class counts per problem (flagged when at least half
   *  the class didn't get full credit, with the common reasons why), and
   *  the practice set made from it.
   *  Omit `assignmentId` to get the newest homework with counted grades. */
  sectionInsights(courseId: string, sectionId: string, assignmentId?: string) {
    const q = assignmentId ? `?assignment_id=${encodeURIComponent(assignmentId)}` : "";
    return apiFetch<SectionInsightsResponse>(
      `/teacher/courses/${courseId}/sections/${sectionId}/insights${q}`,
    );
  },
  /** Who in each of a practice set's periods has practiced it, and how
   *  many students answered each problem. Teacher-only; ungraded. */
  setPracticed(assignmentId: string) {
    return apiFetch<SetPracticed>(`/teacher/assignments/${assignmentId}/practiced`);
  },
  /** Replace the per-problem breakdown (and/or teacher notes) for a
   *  submission. Full replacement semantics — send every entry on
   *  each call. Returns the recomputed overall `final_score`. */
  gradeSubmission(
    submissionId: string,
    data: { breakdown?: GradeBreakdownEntry[]; teacher_notes?: string },
  ) {
    return apiFetch<{
      status: string;
      final_score: number | null;
      /** What the late policy took off final_score. */
      late_penalty: number;
      grade_published_at: string | null;
      grade_dirty: boolean;
      /** Review state after the save — authoritative, mirror it back. A
       *  hand grade (no AI score) self-approves on the save that grades its
       *  last problem and un-approves if one is cleared; an AI grade's
       *  stamp is untouched by a save (editing an approved AI grade keeps
       *  the approval). Null after an un-grade (empty breakdown). */
      reviewed_at: string | null;
    }>(`/teacher/submissions/${submissionId}/grade`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },
  /** Approve an AI-suggested grade — stamp reviewed_at. The review page
   *  calls this from the explicit "Approve" button, enabled only once
   *  every problem has a grade. Hand grades never need it (they
   *  self-approve on save). Requires an existing grade — 400s on an
   *  ungraded / skipped-unreadable row. */
  markReviewed(submissionId: string) {
    return apiFetch<{ status: string; reviewed_at: string }>(
      `/teacher/submissions/${submissionId}/mark-reviewed`,
      { method: "POST" },
    );
  },
  /** Waive (or restore) the late penalty on one student's turn-in.
   *  Returns the new score and lateness fields. */
  setLatePenaltyWaived(submissionId: string, waived: boolean) {
    return apiFetch<{
      status: string;
      final_score: number | null;
      grade_dirty: boolean;
      due_at: string | null;
      days_late: number;
      late_penalty_percent: number;
      late_penalty: number;
      late_penalty_waived: boolean;
    }>(`/teacher/submissions/${submissionId}/late-penalty`, {
      method: "POST",
      body: JSON.stringify({ waived }),
    });
  },
  /** The teacher's ✓ ("yes") or ✗ ("no") on a graph checklist item the
   *  drawing check couldn't decide. Returns the problem's new breakdown
   *  entry, its graph check, and the homework score. */
  setGraphItemVerdict(
    submissionId: string,
    body: { problem_id: string; n: number; verdict: "yes" | "no" },
  ) {
    return apiFetch<{
      status: string;
      final_score: number | null;
      late_penalty: number;
      entry: GradeBreakdownEntry;
      graph: TeacherGraphCheck;
      grade_dirty: boolean;
      graph_items_open: number;
    }>(`/teacher/submissions/${submissionId}/graph-items`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  /** Undo an approval — clear reviewed_at. The inverse of markReviewed;
   *  the grade is untouched, only the review stamp is cleared, so the
   *  submission drops back to "not reviewed". Idempotent (a no-op on an
   *  already-unreviewed grade), so it always resolves reviewed_at: null. */
  unmarkReviewed(submissionId: string) {
    return apiFetch<{ status: string; reviewed_at: null }>(
      `/teacher/submissions/${submissionId}/unmark-reviewed`,
      { method: "POST" },
    );
  },
  /** Re-run AI grading against the assignment's current rubric.
   *  Override semantics — replaces the live breakdown even if the
   *  teacher had manually reviewed. Keeps published_* intact, so
   *  students don't see the regrade until the teacher republishes.
   *  The review page only surfaces the trigger when the grade's
   *  rubric_snapshot differs from the assignment's current rubric. */
  regradeSubmission(submissionId: string) {
    return apiFetch<{
      status: string;
      final_score: number | null;
      late_penalty: number;
      ai_score: number | null;
      breakdown: GradeBreakdownEntry[] | null;
      ai_breakdown: AiGradeEntry[] | null;
      rubric_snapshot: TeacherRubric | null;
      graded_at: string | null;
      grade_published_at: string | null;
      grade_dirty: boolean;
    }>(`/teacher/submissions/${submissionId}/regrade`, {
      method: "POST",
      timeout: AI_GRADE_TIMEOUT,
    });
  },
  /** AI-grade every never-graded submission in this section, now —
   *  exactly the rows whose `ai_grade_block` is null.
   *
   *  AI grading is queued and normally runs when the homework's due
   *  date passes, so the whole class grades together and shares one
   *  cached prompt prefix. A homework with NO due date is never graded
   *  automatically — there's no moment that means "the class is in" —
   *  so for those this is the only way work ever gets graded.
   *
   *  Also revives failed, skipped and `done` jobs whose submission has
   *  no grade data (e.g. a hand grade cleared after the drain). Only an
   *  in-flight job is left alone; `queued: 0` means there was simply
   *  nothing to do, which is not an error. */
  gradePendingSubmissions(assignmentId: string, sectionId: string) {
    // Section-scoped on purpose: an assignment spans sections, and the
    // review page counts (and promises) only this one.
    return apiFetch<{ status: string; queued: number }>(
      `/teacher/assignments/${assignmentId}/grade-pending?section_id=${sectionId}`,
      { method: "POST" },
    );
  },
  /** Email these students a reminder to confirm their reading, naming
   *  the teacher. At most one per student per 12 hours, counting the
   *  automatic ones. At most 60 per call; the server spaces its sends
   *  (~0.6s each), so this gets a long timeout: cut off early, the
   *  emails still go but the card never learns which. */
  nudgeStudents(assignmentId: string, submissionIds: string[]) {
    return apiFetch<NudgeResult[]>(`/teacher/assignments/${assignmentId}/reminders`, {
      method: "POST",
      body: JSON.stringify({ submission_ids: submissionIds }),
      timeout: 120_000,
    });
  },
  /** "Grade with AI" — first grading of one never-graded submission the
   *  student has confirmed. 409 if it has any grade data, was flagged as
   *  misread, is still waiting on the student, or has no readable work; 400 if AI
   *  grading is off. Never a regrade.
   *
   *  Deliberately forfeits the shared cached prefix — a single call has
   *  nothing to share with — which is the right trade when the teacher
   *  needs this grade in front of them. */
  gradeSubmissionNow(submissionId: string) {
    return apiFetch<{ status: string; queued: number }>(
      `/teacher/submissions/${submissionId}/grade-now`,
      { method: "POST" },
    );
  },
  /** Publish (or republish) approved grades. Never releases a grade the
   *  teacher hasn't approved. No scope = every section of the homework
   *  (Publish all); `sectionId` = the class period she's reviewing;
   *  `submissionId` = one student. `unapproved_remaining` = graded grades
   *  in that scope still waiting on her Approve. */
  publishGrades(
    assignmentId: string,
    scope: { sectionId?: string; submissionId?: string } = {},
  ) {
    return apiFetch<{ status: string; published_count: number; unapproved_remaining: number }>(
      `/teacher/assignments/${assignmentId}/publish-grades`,
      {
        method: "POST",
        body: JSON.stringify({
          section_id: scope.sectionId ?? null,
          submission_id: scope.submissionId ?? null,
        }),
      },
    );
  },
  // Visibility
  getVisibility(courseId: string) {
    return apiFetch<{ hidden_units: Record<string, string[]>; hidden_docs: Record<string, string[]> }>(
      `/teacher/courses/${courseId}/visibility`,
    );
  },
  toggleVisibility(courseId: string, data: { section_id: string; target_type: string; target_id: string }) {
    return apiFetch<{ is_hidden: boolean }>(`/teacher/courses/${courseId}/visibility/toggle`, {
      method: "POST",
      body: JSON.stringify(data),
    });
  },
  // AI suggestions
  suggestUnits(courseId: string, filenames: string[], documentIds?: string[]) {
    return apiFetch<{ suggestions: { filename: string; suggested_unit: string; is_new: boolean; confidence: number }[] }>(
      `/teacher/courses/${courseId}/suggest-units`,
      { method: "POST", body: JSON.stringify({ filenames, document_ids: documentIds }), timeout: 120_000 },
    );
  },
  // ── Question bank ──
  bank(
    courseId: string,
    filters?: {
      status?: string;
      unit_id?: string;
      /** Scope to questions generated from a specific homework. Used
       *  by the HW detail banner so two HWs in the same unit don't
       *  share their pending pool. */
      assignment_id?: string;
      difficulty?: string;
      parent_question_id?: string;
    },
  ) {
    const params = new URLSearchParams();
    if (filters?.status) params.set("status_filter", filters.status);
    if (filters?.unit_id) params.set("unit_id", filters.unit_id);
    if (filters?.assignment_id) params.set("assignment_id", filters.assignment_id);
    if (filters?.difficulty) params.set("difficulty", filters.difficulty);
    if (filters?.parent_question_id)
      params.set("parent_question_id", filters.parent_question_id);
    const qs = params.toString();
    return apiFetch<{ items: BankItem[]; counts: BankCounts }>(
      `/teacher/courses/${courseId}/question-bank${qs ? `?${qs}` : ""}`,
    );
  },
  generateBank(courseId: string, data: {
    count: number;
    /** The HW the teacher is on — every item produced gets stamped
     *  with this so it knows which homework it belongs to. */
    assignment_id: string;
    /** Required — generated items live under this unit. The
     *  Uncategorized bucket was removed. */
    unit_id: string;
    document_ids?: string[];
    constraint?: string | null;
    /** Customize-section selections. Omit (or null) for the default
     *  1-click flow. */
    params?: GenerationParams | null;
  }) {
    return apiFetch<BankJob>(`/teacher/courses/${courseId}/question-bank/generate`, {
      method: "POST",
      body: JSON.stringify(data),
    });
  },
  uploadWorksheet(courseId: string, data: {
    /** Base64-encoded JPEG/PNG/PDF — magic bytes verified server-side. */
    images: string[];
    assignment_id: string;
    unit_id: string;
    /** Optional natural-language scope hint, e.g. "Q1-13 odd" or
     *  "skip word problems". Mirrors the constraint field used by the
     *  generate flow. Forwarded into the extraction prompt. */
    constraint?: string | null;
  }) {
    return apiFetch<BankJob>(`/teacher/courses/${courseId}/question-bank/upload`, {
      method: "POST",
      body: JSON.stringify(data),
      timeout: 30_000,
    });
  },
  bankJob(courseId: string, jobId: string) {
    return apiFetch<BankJob>(`/teacher/courses/${courseId}/question-bank/generation-jobs/${jobId}`);
  },
  updateBankItem(itemId: string, data: {
    title?: string;
    question?: string;
    /** Whole-array replace. Steps keep any figure_spec/figure_svg they
     *  carry, so reorder/delete must move whole step objects. */
    solution_steps?: BankSolutionStep[];
    final_answer?: string;
    /** MCQ wrong-answer choices. Must be exactly 3 strings when set
     *  so the composed [correct, ...wrong] yields 4 choices. */
    distractors?: string[];
    difficulty?: string;
    /** Move the item to a different unit. Required to be a real id
     *  when set (Uncategorized bucket removed). */
    unit_id?: string;
    /** Override whether a drawing is part of the answer. Allowed on
     *  published items: it affects grading from now on (and regrades),
     *  never a published grade. */
    requires_drawing?: boolean;
    /** Replace the method tags (the whole list). Allowed on published
     *  items; never regrades by itself. */
    method_requirements?: { type: MethodTagType; phrase: string }[];
  }) {
    return apiFetch<BankItem>(`/teacher/question-bank/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },
  revertBankItem(itemId: string) {
    return apiFetch<BankItem>(`/teacher/question-bank/${itemId}/revert`, { method: "POST" });
  },
  /** Replace a graph question's checklist with the teacher's own. */
  updateGraphChecklist(itemId: string, items: { text: string; points: number; rule_id: string | null }[]) {
    return apiFetch<unknown>(`/teacher/question-bank/${itemId}/graph-checklist`, {
      method: "PUT",
      body: JSON.stringify({ items }),
    });
  },
  /** The teacher read the checklist and it looks right. `version` is the
   *  one she was shown; a 409 means it has changed since. */
  markGraphChecklistChecked(itemId: string, version: string) {
    return apiFetch<unknown>(`/teacher/question-bank/${itemId}/graph-checklist/checked`, {
      method: "POST",
      body: JSON.stringify({ version }),
    });
  },
  /** Write the checklist again from the answer key, replacing edits. */
  rewriteGraphChecklist(itemId: string) {
    return apiFetch<unknown>(`/teacher/question-bank/${itemId}/graph-checklist/rewrite`, {
      method: "POST",
    });
  },
  approveBankItem(itemId: string, options?: { assignmentId?: string }) {
    return apiFetch<{ status: string }>(`/teacher/question-bank/${itemId}/approve`, {
      method: "POST",
      body: JSON.stringify({ assignment_id: options?.assignmentId ?? null }),
    });
  },
  rejectBankItem(itemId: string) {
    return apiFetch<{ status: string }>(`/teacher/question-bank/${itemId}/reject`, { method: "POST" });
  },
  generateSimilarBank(itemId: string, data: { count: number; constraint?: string | null }) {
    return apiFetch<BankJob>(`/teacher/question-bank/${itemId}/generate-similar`, {
      method: "POST",
      body: JSON.stringify(data),
    });
  },
  regenerateBankItem(itemId: string, instructions?: string) {
    return apiFetch<BankItem>(`/teacher/question-bank/${itemId}/regenerate`, {
      method: "POST",
      body: JSON.stringify({ instructions: instructions ?? null }),
      timeout: 120_000,
    });
  },
  deleteBankItem(itemId: string) {
    return apiFetch<{ status: string }>(`/teacher/question-bank/${itemId}`, { method: "DELETE" });
  },
  /** One Workshop chat turn. The server stops a turn's AI work at 170 s
   *  (CHAT_TURN_DEADLINE_S) and Railway cuts at ~300 s: waiting 200 s means
   *  the browser hears how the turn ended rather than giving up on a turn
   *  the server then saves. `clientMessageId` is kept for a resend of the
   *  same message, so a turn the server already saved comes back as it is
   *  instead of running (and billing) again. */
  sendBankChat(itemId: string, message: string, clientMessageId?: string) {
    return apiFetch<BankItem>(`/teacher/question-bank/${itemId}/chat`, {
      method: "POST",
      body: JSON.stringify({ message, client_message_id: clientMessageId }),
      timeout: 200_000,
    });
  },
  acceptBankChatProposal(itemId: string, messageIndex: number) {
    return apiFetch<BankItem>(`/teacher/question-bank/${itemId}/chat/accept`, {
      method: "POST",
      body: JSON.stringify({ message_index: messageIndex }),
    });
  },
  discardBankChatProposal(itemId: string, messageIndex: number) {
    return apiFetch<BankItem>(`/teacher/question-bank/${itemId}/chat/discard`, {
      method: "POST",
      body: JSON.stringify({ message_index: messageIndex }),
    });
  },
  clearBankChat(itemId: string) {
    return apiFetch<BankItem>(`/teacher/question-bank/${itemId}/chat/clear`, { method: "POST" });
  },
  // ── Submissions ──
  submissionDetail(submissionId: string) {
    return apiFetch<TeacherSubmissionDetail>(`/teacher/submissions/${submissionId}`).then(
      (d) => ({ ...d, files: stablePhotoUrls(d.files) }),
    );
  },
  /** The photos of an earlier turn-in, for "View original photos". */
  attemptFiles(submissionId: string, attemptNumber: number) {
    return apiFetch<{ files: SubmissionFile[] }>(
      `/teacher/submissions/${submissionId}/attempts/${attemptNumber}/files`,
    ).then((r) => ({ files: stablePhotoUrls(r.files) }));
  },
  integrityDetail(submissionId: string) {
    return apiFetch<TeacherIntegrityDetail>(`/teacher/integrity/submissions/${submissionId}`);
  },
  dismissIntegrityProblem(submissionId: string, problemId: string, reason: string) {
    return apiFetch<void>(`/teacher/integrity/submissions/${submissionId}/dismiss`, {
      method: "POST",
      body: JSON.stringify({ problem_id: problemId, reason }),
    });
  },
  /** Set the teacher's session-level resolution on an integrity check —
   *  the "I handled this" action. Clears the flag from the roster's
   *  needs-attention aggregate. Does NOT change the AI's disposition,
   *  nor any grade. */
  resolveIntegrity(submissionId: string, resolution: IntegrityResolutionOutcome) {
    return apiFetch<void>(`/teacher/integrity/submissions/${submissionId}/resolve`, {
      method: "POST",
      body: JSON.stringify({ resolution }),
    });
  },
  /** Undo the latest resolve: the server puts back exactly what it
   *  replaced (outcome + who/when, or unresolved) and returns the
   *  restored resolution. 409 when there's nothing to undo. */
  undoResolveIntegrity(submissionId: string) {
    return apiFetch<{ resolution: IntegrityResolution }>(
      `/teacher/integrity/submissions/${submissionId}/resolve/undo`,
      { method: "POST" },
    );
  },
  /** Create or reuse a shadow student, return its JWT pair. Pass the
   *  homework being previewed so the shadow lands in a section that
   *  homework was actually assigned to — without it a homework pushed
   *  to only some sections isn't visible from the shadow's seat. */
  previewAsStudent(assignmentId?: string) {
    return apiFetch<TokenPair>("/teacher/preview-student", {
      method: "POST",
      body: JSON.stringify(assignmentId ? { assignment_id: assignmentId } : {}),
    });
  },
};

/** Why a complete check carries no disposition. */
export type IntegrityIncompleteReason = "not_started" | "left_partway" | "turn_cap";

/** The roster's "Didn't finish the check" state. never_confirmed = the
 *  student never confirmed the reading, so the check never ran (only
 *  after the same 12h deadline an abandoned check gets). */
export type UnfinishedCheck = "never_confirmed" | "not_started" | "left_partway";

export interface IntegrityOverview {
  overall_status: "complete" | "in_progress";
  disposition: IntegrityDisposition | null;
  problem_count: number;
  complete_count: number;
  /** How many student turns in this conversation were flagged as
   *  notable. Drives the queue-row Activity pill text — "Activity:
   *  clean" (0), "Activity: 1 notable moment" (1), "Activity: N
   *  notable moments" (≥2). Null on in-progress / no telemetry. */
  notable_count: number | null;
  /** Teacher's session-level resolution. "unresolved" until a teacher
   *  marks the check reviewed; the other outcomes drop it from the
   *  roster's flagged filter. */
  resolution: IntegrityResolution;
  /** Why a complete check has no disposition, plus "unreadable" for a
   *  skipped check — both read complete + null disposition otherwise.
   *  Lets the roster's Flagged filter mirror the server count. */
  incomplete_reason: IntegrityIncompleteReason | "unreadable" | null;
}

/** An earlier turn-in of a submission (`TeacherSubmissionDetail.attempts`). */
export interface SubmissionAttempt {
  number: number;
  /** "retake": the student replaced flagged photos. "reopen": they
   *  turned it in again after the teacher reopened it. */
  reason: "retake" | "reopen";
  /** Pages in it. The photos load on demand — `teacher.attemptFiles`. */
  file_count: number;
  submitted_at: string;
  is_late: boolean;
  extraction_flagged_at: string | null;
  extraction_flag_note: string | null;
  replaced_at: string;
  /** The grade it had when it was replaced (reopen only), after any late
   *  penalty, and whether the student had been shown it. */
  final_score: number | null;
  grade_published: boolean;
}

/** A section a homework is on, and that section's due date. */
export type SectionDueDate = Schemas["SectionDueDate"];

/** One student's result from a "Nudge": sent, failed, already reminded
 *  in the last 12 hours, or nothing left to confirm. */
export type NudgeResult = Schemas["NudgeResult"];

export interface StudentReopen {
  student_id: string;
  /** The personal due date in force; null once removed. */
  due_at: string | null;
  /** Set when they'd turned it in: one more turn-in is owed. */
  reopened_at: string | null;
}

export interface TeacherSubmissionRow {
  id: string;
  section_id: string;
  student_id: string;
  student_name: string;
  student_email: string;
  is_preview: boolean;
  status: string;
  submitted_at: string | null;
  is_late: boolean;
  /** Lateness against this student's due date: how many started days
   *  late, the percent of the score the homework's late policy takes off
   *  for that (10 per day under penalty_per_day), the points the live
   *  grade actually had taken off (0 when waived or ungraded), and
   *  whether the teacher waived it. */
  due_at: string | null;
  days_late: number;
  late_penalty_percent: number;
  late_penalty: number;
  late_penalty_waived: boolean;
  /** Reopened for this student, who hasn't turned it in again yet;
   *  `due_at` is their personal date. */
  reopened_at: string | null;
  ai_score: number | null;
  ai_breakdown: unknown;
  teacher_score: number | null;
  teacher_notes: string | null;
  final_score: number | null;
  /** Per-problem grade breakdown; null until the teacher has saved
   *  grades. Future AI PR pre-fills this too. */
  breakdown: GradeBreakdownEntry[] | null;
  /** Frozen rubric the AI grader applied to this submission. Compare
   *  to the assignment's live rubric to detect drift — mismatch is
   *  what surfaces the "Regrade with current rubric" CTA on the
   *  review page. Null for pre-snapshot historical rows or when no
   *  custom rubric was authored at grading time. */
  rubric_snapshot: TeacherRubric | null;
  grade_published_at: string | null;
  /** True if the grade has been published AND edited since. Students
   *  still see the published snapshot — teacher must republish. */
  grade_dirty: boolean;
  /** When the teacher vetted this grade — set either by editing any
   *  problem score (editing == reviewing) or an explicit "Mark
   *  reviewed" click. Null = the AI-suggested grade is still unopened.
   *  Drives the roster review marker + the publish trust disclosure. */
  reviewed_at: string | null;
  /** Non-score grading disposition. "skipped_unreadable" = the photo
   *  was too low-confidence to auto-grade; "skipped_too_long" = the
   *  homework was too long for the AI to grade in one pass. Either way
   *  nothing was pre-filled — the teacher grades it manually. Null on
   *  the normal path. */
  ai_grading_status: string | null;
  integrity_overview: IntegrityOverview | null;
  /** "Didn't finish the check" — its own pill and banner, never flagged. */
  unfinished_check: UnfinishedCheck | null;
  /** Student explicitly said "Reader got something wrong" on the
   *  post-submit confirm screen. Non-null = no AI grading or
   *  integrity ran — teacher grades manually. Folded into the
   *  Submissions-inbox flagged count. */
  extraction_flagged_at: string | null;
  /** Null when "Grade with AI" can act on this submission; otherwise
   *  why not. The server's rule (`grading_queue.ai_grade_block`) — the
   *  same one grade-now / grade-pending enforce — so the button and the
   *  "Grade N ungraded" count never promise what the action won't do. */
  ai_grade_block: AiGradeBlock | null;
  /** This submission's grading-queue job, if one exists. `running`
   *  means a grade is in flight; `failed` means the last try gave up. */
  grading_job_status: "queued" | "running" | "done" | "skipped" | "failed" | null;
  /** The student still has to confirm (or dispute) the AI's reading —
   *  the rule the reminders and Nudge use. Not `ai_grade_block`, which
   *  reports ai_disabled / graded ahead of it. */
  owes_confirm: boolean;
  /** The last "confirm your reading" email that reached the student on
   *  this turn-in, automatic or a teacher's nudge. */
  last_reminded_at: string | null;
  /** Graph checklist items the drawing check couldn't decide; Approve
   *  waits on them. */
  graph_items_open?: number;
}

export type AiGradeBlock =
  | "ai_disabled"
  | "graded"
  | "flagged"
  | "unreadable"
  | "too_long"
  | "no_extraction"
  | "extracting"
  | "awaiting_confirmation";

/** One line of student work, attributed by the backend to a specific
 *  HW problem. `latex` and `plain_english` carry the *current* view —
 *  the student's edit if they corrected the row on the post-submit
 *  confirm screen, otherwise the Vision read.
 *
 *  When `edited` is true, `original_*` carry what Vision originally
 *  extracted, so the review UI can offer an expandable "view
 *  original AI read" disclosure for verification. */
export interface TeacherSubmissionStep {
  latex: string;
  plain_english: string;
  edited?: boolean;
  original_latex?: string | null;
  original_plain_english?: string | null;
}

export interface TeacherSubmissionDrawing {
  kind: string;
  present: boolean;
  description: string;
  /** One entry per line/curve actually drawn, in the extractor's words. */
  plotted_elements: string[];
  labeled_points: string[];
  answer_on_drawing: string | null;
  /** A cropped second look confirmed this inventory. */
  verified: boolean;
  /** That second look couldn't confirm the first pass. */
  unconfirmed: boolean;
  /** "not_found" (also older rows, as null) or "labeled_points_disagree". */
  unconfirmed_reason: string | null;
  /** The crop's reading of the labeled points, when it disagreed. */
  zoomed_labeled_points: string[];
}

export interface TeacherSubmissionDetailProblem {
  bank_item_id: string;
  position: number;
  question: string;
  final_answer: string | null;
  student_answer: string | null;
  /** Step-by-step extracted work for this problem. Empty when the
   *  student left this problem blank or extraction never ran. */
  student_steps: TeacherSubmissionStep[];
  /** Drawings the extractor inventoried for this problem (graph, number
   *  line, diagram…) — the same facts the grader was given. `present:
   *  false` records a required drawing that's missing. Empty on rows
   *  extracted before the channel existed. */
  drawings: TeacherSubmissionDrawing[];
  /** The question requires a drawing: only these problems' drawings are
   *  checked, graded and shown in full. */
  requires_drawing: boolean;
  /** 1-based page(s) of `files` this problem's work was written on,
   *  derived from the extraction and range-checked against the real file
   *  count. Empty when the extractor didn't tag it — every row from
   *  before page labelling — in which case the UI shows no marker rather
   *  than guessing. */
  pages: number[];
  /** Units in the read answer that appear nowhere in this problem's
   *  work — most likely added by the reader from the question. A prompt
   *  to check the photo, not a verdict. */
  units_not_in_work: string[];
  /** What this problem is worth on this homework. */
  points: number;
  /** The drawing check, item by item, when this problem was graded in
   *  two parts (its question has a graph checklist). Null otherwise. */
  graph?: TeacherGraphCheck | null;
}

export interface TeacherGraphCheckItem {
  n: number;
  text: string;
  points: number;
  /** The check's call: "yes" earns the points, "no" takes them off,
   *  "unclear" keeps them until the teacher decides. */
  verdict: "yes" | "no" | "unclear";
  /** What the check saw, in its words. */
  seen: string;
  /** The teacher's ✓ / ✗ on an unclear item. */
  teacher?: "yes" | "no" | null;
}

export interface TeacherGraphCheck {
  /** The problem's points, and the share the checklist covers. */
  points: number;
  graph_points: number;
  items: TeacherGraphCheckItem[];
  /** Unclear items still waiting on the teacher; Approve waits on these. */
  open_items: number;
  /** She re-scored the problem by hand; the checklist no longer sets it. */
  overridden: boolean;
  /** "not_drawn" (no drawing anywhere) or "failed" (the check couldn't run). */
  note?: string | null;
}

export interface TeacherSubmissionDetail {
  submission_id: string;
  assignment_id: string;
  assignment_title: string;
  student_id: string;
  student_name: string;
  student_email: string;
  submitted_at: string;
  is_late: boolean;
  /** Lateness against this student's due date: how many started days
   *  late, the percent of the score the homework's late policy takes off
   *  for that (10 per day under penalty_per_day), the points the live
   *  grade actually had taken off (0 when waived or ungraded), and
   *  whether the teacher waived it. */
  due_at: string | null;
  days_late: number;
  late_penalty_percent: number;
  late_penalty: number;
  late_penalty_waived: boolean;
  /** All files the student submitted, in upload order. Null only on
   *  rows that pre-date the multi-file column. */
  files: SubmissionFile[] | null;
  problems: TeacherSubmissionDetailProblem[];
  /** Extracted lines the extractor couldn't tie to any problem on this
   *  assignment — null `problem_position`, or a position that isn't on
   *  it. The grader receives these as context, so the review page shows
   *  them rather than leaving the teacher behind the model. Empty on a
   *  clean submission. */
  other_work: TeacherSubmissionStep[];
  /** Drawings the extractor couldn't tie to a problem; the grader sees
   *  them as context under Other work, so the teacher does too. */
  other_drawings: TeacherSubmissionDrawing[];
  /** False when the submission was read before drawings were inventoried. */
  drawings_inventoried: boolean;
  /** How sure the reader was it read this page correctly (0-1). Null on
   *  rows extracted before this was surfaced. */
  extraction_confidence: number | null;
  /** When the student signed off on the reading. Null + no flag means
   *  nobody ever checked this transcript. It does NOT mean grading never
   *  ran: a teacher can regrade an unconfirmed submission by hand. */
  extraction_confirmed_at: string | null;
  extraction_flagged_at: string | null;
  /** The student's optional "what did it get wrong?" note, sent with the
   *  flag. Null when blank or flagged before notes existed. */
  extraction_flag_note: string | null;
  /** Lines the student corrected on the confirm screen (the rows marked
   *  `edited`). On a flagged reading, these are the fixes they made
   *  before sending it to the teacher. */
  extraction_edit_count: number;
  /** The student flagged this turn-in's first reading and retook their
   *  photos. Null when there was no retake of this turn-in. */
  retaken_at: string | null;
  /** Earlier turn-ins a newer one replaced, oldest first. Everything
   *  else here is the live turn-in. */
  attempts: SubmissionAttempt[];
  /** Reopened for the student, who hasn't turned it in again yet. The
   *  grade here stands until they do; `due_at` is their date. */
  reopened_at: string | null;
  breakdown: GradeBreakdownEntry[] | null;
  ai_breakdown: AiGradeEntry[] | null;
  final_score: number | null;
  teacher_notes: string | null;
  grade_published_at: string | null;
  /** True if the grade has been published AND edited since. Students
   *  still see the published snapshot — teacher must republish. */
  grade_dirty: boolean;
  /** Non-score grading disposition. "skipped_unreadable" = the photo
   *  was too low-confidence to auto-grade; "skipped_too_long" = the
   *  homework was too long for the AI to grade in one pass. Either way
   *  the teacher grades it manually. Null on the normal path. */
  ai_grading_status: string | null;
  /** When the teacher vetted this grade (edit or explicit "Mark
   *  reviewed"). Null = AI-suggested, still unopened. */
  reviewed_at: string | null;
}

export interface AiGradeEntry {
  problem_position: number;
  /** Null when the student left the problem blank or the extraction
   *  couldn't recover an answer — see grading_ai schema. */
  student_answer: string | null;
  score_status: "full" | "partial" | "zero";
  percent: number;
  /** Calibrated 0.0-1.0 from the AI grader. Null on historical rows
   *  before the field existed. The review UI shows a "Low confidence"
   *  badge when below 0.6. */
  confidence: number | null;
  /** Teacher-facing explanation of why this grade was given. Drives
   *  the AI verdict card on the review page. */
  reasoning: string;
  /** Student-facing draft feedback, second-person, 1-2 sentences. The
   *  teacher's textarea pre-fills from this when the AI grade is
   *  active. Null on historical rows graded before this field shipped
   *  — those rows fall back to `reasoning`-derived feedback in the
   *  live breakdown copy (which is what the textarea actually reads). */
  student_feedback: string | null;
}

export interface BankSolutionStep {
  title: string;
  description: string;
  figure_spec?: Record<string, unknown> | null;
  figure_svg?: string | null;
}

export interface BankChatProposal {
  question: string | null;
  solution_steps: {
    title: string;
    description: string;
    figure_spec?: Record<string, unknown> | null;
    figure_svg?: string | null;
  }[] | null;
  final_answer: string | null;
  /** Top-level question figure when the proposal changes the diagram.
   *  Pre-rendered server-side so the preview can show it before
   *  Accept. Null when the proposal doesn't touch the figure. */
  figure_spec?: Record<string, unknown> | null;
  figure_svg?: string | null;
}

export interface BankChatMessage {
  role: "ai" | "teacher";
  text: string;
  ts: string;
  proposal?: BankChatProposal;
  accepted?: boolean;
  discarded?: boolean;
  superseded?: boolean;
}

export interface BankItem {
  id: string;
  course_id: string;
  /** Required — every bank item lives under a real unit. The
   *  Uncategorized bucket was removed; null is no longer reachable. */
  unit_id: string;
  title: string;
  question: string;
  /** Solution steps may carry a per-step geometry figure (rendered
   *  SVG) when the construction evolves between steps (e.g. dropping
   *  an altitude). figure_spec is the canonical source-of-truth for a
   *  future visual editor; figure_svg is what gets rendered. */
  solution_steps: BankSolutionStep[] | null;
  final_answer: string | null;
  /** 3 wrong-answer choices generated alongside the solution. Empty
   *  for FRQ items where distractor generation failed. The MCQ
   *  renderer composes the 4 visible choices from
   *  [final_answer, ...distractors] (deterministic shuffle keyed on
   *  the item id). */
  distractors: string[];
  difficulty: string;
  /** "frq" (default — free response) or "mcq" (multiple choice). MCQ
   *  items render the 4 choices alongside the problem text. */
  format: string;
  status: string;
  locked: boolean;
  /** The question asks the student to draw (graph, sketch, table of
   *  values…). Drawings are recorded everywhere but checked and graded
   *  only on these problems. Set from the question text; the teacher
   *  can override it. */
  requires_drawing: boolean;
  /** A teacher set the flag; AI rewrites and undo leave it alone. */
  requires_drawing_teacher_set: boolean;
  /** How the question restricts the way it's answered: the chips under
   *  it. Set from the question text; the teacher edits them. */
  method_requirements: MethodTag[];
  /** A teacher set the tags; new wording and undo leave them alone. */
  method_requirements_teacher_set: boolean;
  source: string;
  parent_question_id: string | null;
  used_in: {
    id: string;
    title: string;
    type: string;
    status: string;
    /** Units the assignment is in. May be empty for legacy data. */
    unit_ids: string[];
  }[];
  source_doc_ids: string[] | null;
  generation_prompt: string | null;
  /** Structured figure spec (the JSON DSL the LLM emits). Canonical
   *  source-of-truth — future visual editors mutate this; the SVG
   *  below is the cached display artifact. Null for non-geometry
   *  items. Shape mirrors api/core/geometry/dsl.py's TriangleFigure
   *  but the frontend treats it as opaque JSON for now. */
  figure_spec: Record<string, unknown> | null;
  /** Pre-rendered SVG string. Frontend embeds it inline above the
   *  question via DOMPurify + dangerouslySetInnerHTML. Null for
   *  non-geometry items. */
  figure_svg: string | null;
  has_previous_version: boolean;
  chat_messages: BankChatMessage[];
  chat_soft_cap: number;
  created_at: string;
  updated_at: string;
}

/** Customize-section selections sent on the generate-bank request.
 *  Every default value emits NO prompt instruction, so omitting the
 *  whole object reproduces the 1-click flow exactly. Mirror of the
 *  GenerationParams Pydantic model in
 *  api/routes/teacher_question_bank.py. */
export interface GenerationParams {
  problem_type: "mixed" | "word" | "computation" | "multi_step" | "proof";
  answer_form:
    | "auto"
    | "integer"
    | "radical"
    | "rational_exponent"
    | "exact"
    | "decimal_2"
    | "decimal_3";
  difficulty: "mixed" | "easy" | "medium" | "hard" | "ramp";
  calculator: "either" | "no_calc" | "calc_allowed";
  format: "frq" | "mcq";
}

export const DEFAULT_GENERATION_PARAMS: GenerationParams = {
  problem_type: "mixed",
  answer_form: "auto",
  difficulty: "mixed",
  calculator: "either",
  format: "frq",
};

export interface BankCounts {
  pending: number;
  approved: number;
  rejected: number;
  archived: number;
}

export interface BankJob {
  id: string;
  course_id: string;
  /** Required — every job is for a real unit (Uncategorized removed). */
  unit_id: string;
  mode: "generate" | "upload";
  status: "queued" | "running" | "done" | "failed";
  requested_count: number;
  difficulty: string;
  constraint: string | null;
  produced_count: number;
  error_message: string | null;
  /** A finished set that came back short: how many were left out and why.
   *  Not an error — shown beside the problems that were made. */
  notice?: string | null;
  // Set when this is a "generate similar" job — children inherit
  // this as their parent_question_id, building the variation tree.
  parent_question_id: string | null;
  created_at: string;
  updated_at: string;
}

// ── School student endpoints ──
//
// All routes are mounted at /v1/school/student. The shape mirrors the
// pydantic models in api/routes/school_student_practice.py — keep in
// sync if you change one.

export interface StudentClassSummary {
  section_id: string;
  section_name: string;
  course_id: string;
  course_name: string;
  course_subject: string;
}

export interface StudentHomeworkSummary {
  assignment_id: string;
  title: string;
  type: string;
  due_at: string | null;
  problem_count: number;
  /** "not_started" | "submitted". Drives the badge on the HW list. */
  status: string;
  /** Not turned in, and the late policy closed it at the due date. */
  closed: boolean;
  /** Turned in, then reopened for this student: they may turn it in
   *  once more, by `due_at`. */
  can_resubmit: boolean;
  /** What's left on turned-in work: confirm the AI's reading, or finish
   *  the understanding check. Null when there's nothing to do. A nudge
   *  only — grading never waits on it. */
  next_step: StudentNextStep | null;
}

export type StudentNextStep = "confirm_reading" | "finish_check";

export interface StudentPracticeSummary {
  assignment_id: string;
  title: string;
  problem_count: number;
  source_homework_id: string | null;
  source_homework_title: string | null;
  /** This student's progress: "new" (untouched), "learned" (read the
   *  walkthroughs, never practiced) or "practiced" (finished a run). */
  status: StudentPracticeStatus;
  /** The latest finished run: first-try count out of problems answered.
   *  Null until the set is practiced. */
  last_run_first_try: number | null;
  last_run_total: number | null;
}

export type StudentPracticeStatus = Schemas["StudentPracticeSummary"]["status"];

/** Per-problem payload on a practice detail. Unlike HW primaries,
 *  practice problems expose the full answer + steps since the whole
 *  point is to let the student self-check and learn. */
export interface StudentPracticeProblem {
  bank_item_id: string;
  position: number;
  question: string;
  /** Pre-rendered geometry SVG; null when the problem has no figure. */
  figure_svg: string | null;
  solution_steps: {
    title?: string;
    description: string;
    figure_spec?: Record<string, unknown> | null;
    figure_svg?: string | null;
  }[] | null;
  final_answer: string | null;
  distractors: string[] | null;
  difficulty: string;
}

export interface StudentPracticeDetail {
  assignment_id: string;
  title: string;
  course_id: string;
  course_name: string;
  source_homework_id: string | null;
  source_homework_title: string | null;
  problems: StudentPracticeProblem[];
}

export interface StudentLinkedPracticeResponse {
  practice_assignment_id: string | null;
}

/** A homework's late policy (api/core/late_policy.py). */
export type LatePolicy = Schemas["StudentHomeworkDetail"]["late_policy"];

export interface StudentHomeworkProblem {
  bank_item_id: string;
  position: number;
  question: string;
  /** Pre-rendered geometry SVG; null when the question has no figure.
   *  Safe to ship pre-submission because the figure is part of the
   *  problem, not the answer. */
  figure_svg: string | null;
  // final_answer is intentionally omitted: the HW primary is locked
  // and the student must not be able to read the answer client-side.
  difficulty: string;
  approved_variation_count: number;
  /** "frq" (default) or "mcq". Renderer shows mcq_choices below the
   *  problem text for MCQ items. */
  format: string;
  /** Pre-shuffled choices (correct + 3 wrong) for MCQ items.
   *  Server-side ordering hides which one is correct. Empty for FRQ. */
  mcq_choices: string[];
}

/** Per-problem published-grade row on the student-facing HW detail.
 *  Shape mirrors api/routes/school_student_practice.py::StudentProblemFeedback
 *  — the student-safe projection of SubmissionGrade.published_breakdown. */
export interface StudentProblemFeedback {
  problem_id: string;
  score_status: "full" | "partial" | "zero";
  percent: number;
  feedback: string | null;
}

export interface StudentHomeworkDetail {
  assignment_id: string;
  title: string;
  /** Teacher-authored instructions (e.g. "Show all work, no
   *  calculators"). Plain text with optional inline LaTeX; null or
   *  empty means nothing to show — the page hides the block. */
  description: string | null;
  type: string;
  /** This student's due date. */
  due_at: string | null;
  /** What turning in late costs. */
  late_policy: LatePolicy;
  /** Not turned in, and the late policy closed it at the due date: no
   *  upload panel, and a turn-in would be refused. */
  closed: boolean;
  /** Turned in, and the teacher reopened it for this student: they may
   *  turn it in once more, by `due_at` (their personal date). */
  can_resubmit: boolean;
  course_id: string;
  course_name: string;
  /** Course subject ("math" | "physics" | "chemistry"). Seeds the
   *  post-grade remediation CTAs (practice/learn a missed problem) with
   *  the right subject — problem rows don't carry it. */
  course_subject: string;
  problems: StudentHomeworkProblem[];
  /** Always true for a real student. False only for a teacher's preview
   *  shadow, which is waived through the publish gate so she can check
   *  the homework before it goes out. */
  published: boolean;
  submitted: boolean;
  submission_id: string | null;
  /** ISO timestamp — null before submission. */
  submitted_at: string | null;
  /** Percent 0-100, or null if no grade published yet. */
  final_score: number | null;
  /** Points the late policy took off the published score (already out
   *  of final_score; 10% of the score per started day late). 0 when none. */
  late_penalty: number;
  /** ISO timestamp — null until teacher publishes. */
  grade_published_at: string | null;
  /** Per-problem published-grade rows; null before publish. Uses the
   *  published_breakdown snapshot — the live teacher draft never
   *  surfaces here. */
  breakdown: StudentProblemFeedback[] | null;
  /** What's left on turned-in work: confirm the AI's reading, or finish
   *  the understanding check. Null when there's nothing to do. A nudge
   *  only — grading never waits on it. */
  next_step: StudentNextStep | null;
}

/** Backend `SubmissionFileOut` (api/schemas/extraction.py). `url` is a
 *  short-lived presigned link to the photo (never the bytes) — see
 *  lib/submission-photos.ts for why responses pass through
 *  `stablePhotoUrls`; `media_type` is image/jpeg|png or application/pdf;
 *  `filename` is never set by the backend today and is read defensively
 *  (falls back to "Page N") on the confirm/submitted screens. Aliased
 *  onto the generated schema so it can't drift. */
export type SubmissionFile = Schemas["SubmissionFileOut"];

export interface StudentSubmission {
  submission_id: string;
  submitted_at: string;
  is_late: boolean;
  /** All files the student submitted, in upload order. Null only on
   *  rows that pre-date the multi-file column (no real users yet). */
  files: SubmissionFile[] | null;
  final_answers: Record<string, string>;
  /** Full Vision extraction (all steps + per-problem final answers +
   *  overall confidence). Null when extraction hasn't run, failed,
   *  or the HW has both integrity and AI grading disabled. Drives
   *  the post-submit confirm screen grouped by problem_position. */
  extraction: IntegrityExtraction | null;
  /** Student signed off on the reading. Non-null = integrity +
   *  grading have been kicked off (or already finished). */
  extraction_confirmed_at: string | null;
  /** Student said "Reader got something wrong" on the confirm
   *  screen. Mutually exclusive with extraction_confirmed_at —
   *  flagged submissions skip AI entirely and wait for the teacher. */
  extraction_flagged_at: string | null;
  /** Assignment-level pipeline toggles. Extraction only runs when at
   *  least one is true — the student-side router uses these to skip
   *  the "Preparing your check" spinner when no pipeline will ever
   *  populate `extraction`. */
  integrity_check_enabled: boolean;
  ai_grading_enabled: boolean;
  /** The student flagged the reading and may still replace their photos,
   *  once, for a fresh one — see `retakeSubmission`. */
  can_retake: boolean;
}

export interface SubmitHomeworkResponse {
  submission_id: string;
  submitted_at: string;
  is_late: boolean;
}

export interface VariationPayload {
  bank_item_id: string;
  question: string;
  /** Pre-rendered geometry SVG; null when the look-alike has no figure. */
  figure_svg: string | null;
  final_answer: string | null;
  distractors: string[];
  solution_steps: {
    title?: string;
    description?: string;
    /** Per-step geometry figure (already rendered server-side).
     *  Lets practice/learn loops display step figures consistently
     *  with the workshop + homework views. */
    figure_spec?: Record<string, unknown> | null;
    figure_svg?: string | null;
  }[] | null;
  difficulty: string;
}

export interface FlaggedConsumption {
  consumption_id: string;
  variation: VariationPayload;
  served_at: string;
}

// ── Student dashboard + grades (mirror api/routes/school_student_practice.py) ──

export interface DashboardAssignment {
  assignment_id: string;
  title: string;
  type: string;
  due_at: string | null;
  course_id: string;
  course_name: string;
  section_name: string;
  status: "not_started" | "submitted";
  is_late: boolean;
  /** What's left on turned-in work: confirm the AI's reading, or finish
   *  the understanding check. Null when there's nothing to do. A nudge
   *  only — grading never waits on it. */
  next_step: StudentNextStep | null;
  /** Turned in, then reopened for this student: listed as to do again
   *  (status "not_started"), since they may turn it in once more. */
  can_resubmit?: boolean;
}

export interface DashboardGrade {
  assignment_id: string;
  title: string;
  course_id: string;
  course_name: string;
  section_name: string;
  /** Percent 0-100. Render with shared PercentBadge. */
  final_score: number;
  published_at: string;
}

export interface StudentDashboardResponse {
  first_name: string;
  due_this_week: DashboardAssignment[];
  overdue: DashboardAssignment[];
  /** Never turned in, closed by the late policy at the due date. */
  closed: DashboardAssignment[];
  in_review: DashboardAssignment[];
  recently_graded: DashboardGrade[];
  /** Published practice the student hasn't practiced yet, reached in the
   *  last 3 weeks. Newest first. */
  practice_waiting: DashboardPractice[];
}

export type DashboardPractice = Schemas["DashboardPractice"];

export interface StudentGradesResponse {
  grades: DashboardGrade[];
}

// ── Practice activity (mirror api/routes/school_student_practice.py) ──

/** One finished problem from a practice/learn session, posted to the
 *  activity log. Practice rows carry outcome first_try|retry|revealed;
 *  learn rows carry "completed" (or null) plus a tutor message count. */
export interface PracticeActivityRow {
  bank_item_id: string;
  /** The run this answer belongs to: resending a row is a no-op. */
  run_id: string;
  mode: "practice" | "learn";
  outcome?: "first_try" | "retry" | "revealed" | "completed" | null;
  tutor_message_count?: number;
}

/** Per-set rollup on the student's own "Your practice" view. */
export interface PracticeActivitySetSummary {
  practice_assignment_id: string;
  title: string;
  course_id: string;
  course_name: string;
  problems_practiced: number;
  first_try_count: number;
  learn_walkthroughs: number;
  /** ISO timestamp of the most recent activity in this set. */
  last_active: string;
}

/** The authenticated student's own practice/learn history — headline
 *  totals plus recent activity grouped by practice set. */
export interface StudentPracticeActivityResponse {
  problems_practiced: number;
  /** 0..1 fraction, or null when nothing has been practiced yet. */
  first_try_rate: number | null;
  learn_walkthroughs: number;
  /** ISO timestamp, or null when there's no activity. */
  last_active: string | null;
  sets: PracticeActivitySetSummary[];
}

export interface PreviewSeat {
  section_id: string;
  name: string;
  /** The section the preview is sitting in right now. */
  current: boolean;
}

export interface PreviewSeatsResponse {
  course_id: string;
  course_name: string;
  seats: PreviewSeat[];
}

export const schoolStudent = {
  listClasses() {
    return apiFetch<StudentClassSummary[]>("/school/student/classes");
  },
  /** Preview-only: which sections of this course the shadow could sit
   *  in, and which one it currently occupies. 403 for a real student. */
  previewSeats(courseId: string) {
    return apiFetch<PreviewSeatsResponse>(
      `/school/student/preview/courses/${courseId}/seats`,
    );
  },
  /** Preview-only: move the shadow's seat to another section of the
   *  same course. One seat per course, so this is a move. */
  movePreviewSeat(courseId: string, sectionId: string) {
    return apiFetch<{ status: string }>(
      `/school/student/preview/courses/${courseId}/seat`,
      { method: "POST", body: JSON.stringify({ section_id: sectionId }) },
    );
  },
  getDashboard() {
    return apiFetch<StudentDashboardResponse>("/school/student/dashboard");
  },
  getAllGrades() {
    return apiFetch<StudentGradesResponse>("/school/student/grades");
  },
  listHomework(courseId: string) {
    return apiFetch<StudentHomeworkSummary[]>(`/school/student/courses/${courseId}/homework`);
  },
  listPractice(courseId: string) {
    return apiFetch<StudentPracticeSummary[]>(
      `/school/student/courses/${courseId}/practice`,
    );
  },
  homeworkDetail(assignmentId: string) {
    return apiFetch<StudentHomeworkDetail>(`/school/student/homework/${assignmentId}`);
  },
  practiceDetail(assignmentId: string) {
    return apiFetch<StudentPracticeDetail>(
      `/school/student/practice/${assignmentId}`,
    );
  },
  /** Practice set linked to this HW (source_homework_id match),
   *  filtered to published + student-visible. Returns null when no
   *  link exists — integrity chat uses that as the silent signal. */
  linkedPracticeForHomework(homeworkId: string) {
    return apiFetch<StudentLinkedPracticeResponse>(
      `/school/student/homework/${homeworkId}/linked-practice`,
    );
  },
  completeConsumption(consumptionId: string) {
    return apiFetch<void>(`/school/student/bank-consumption/${consumptionId}/complete`, {
      method: "POST",
    });
  },
  flagConsumption(consumptionId: string, flagged: boolean) {
    return apiFetch<void>(`/school/student/bank-consumption/${consumptionId}/flag`, {
      method: "POST",
      body: JSON.stringify({ flagged }),
    });
  },
  flaggedConsumptions(assignmentId: string, bankItemId: string) {
    return apiFetch<FlaggedConsumption[]>(
      `/school/student/homework/${assignmentId}/problems/${bankItemId}/flagged`,
    );
  },
  /** Free pixel check behind the upload screen's sideways block (and,
   *  for a PDF, its too-small pages). `image` is a small copy of one
   *  photo, or a whole PDF. */
  pageOrientation(image: string) {
    const json = JSON.stringify({ image });
    return apiFetch<Schemas["PageOrientationResponse"]>(
      `/school/student/homework/page-orientation`,
      { method: "POST", body: json, timeout: uploadTimeoutFor(json.length) },
    );
  },
  /** `rotations`: clockwise quarter turns per file, parallel to `files`
   *  — the server stores each page the way the student turned it. */
  submitHomework(
    assignmentId: string,
    body: { files: string[]; rotations?: number[]; orientations?: string[] },
  ) {
    const json = JSON.stringify(body);
    return apiFetch<SubmitHomeworkResponse>(`/school/student/homework/${assignmentId}/submit`, {
      method: "POST",
      body: json,
      timeout: uploadTimeoutFor(json.length),
    });
  },
  getMySubmission(assignmentId: string) {
    return apiFetch<StudentSubmission>(
      `/school/student/homework/${assignmentId}/submission`,
    ).then((s) => ({ ...s, files: stablePhotoUrls(s.files) }));
  },
  // ── Integrity check ──
  // The conversational understanding-check. A single /turn endpoint
  // replaces the old /next + /answer pair.
  getIntegrityState(submissionId: string) {
    return apiFetch<IntegrityStateResponse>(
      `/school/student/integrity/submissions/${submissionId}`,
    );
  },
  /** Send a reply and stream the agent's answer. `onText(bubble, text)`
   *  gets each piece of agent text as it's written — appended to bubble
   *  `bubble`, one bubble per agent message — but only text the turn is
   *  certain to show. Resolves with the same state the turn would return
   *  unstreamed, which replaces the streamed bubbles; rejects (dropping
   *  them) on an error, or when the stream goes silent for `idleTimeout`
   *  (the server pings every ~5s while it works). */
  streamIntegrityTurn(
    submissionId: string,
    body: {
      message: string;
      /** True for an "I'm stuck" tap: the server ignores `message` and
       *  writes its own canonical text. Allowed once per problem. */
      stuck?: boolean;
      seconds_on_turn?: number;
      /** Client-captured behavioral signals — teacher-facing evidence
       *  only, never surfaced back to the student. Shape mirrors the
       *  backend TurnTelemetry model. */
      telemetry?: IntegrityTurnTelemetry;
    },
    onText: (bubble: number, text: string) => void,
    idleTimeout: number = TURN_STREAM_IDLE_TIMEOUT,
  ) {
    return apiFetch<IntegrityStateResponse>(
      `/school/student/integrity/submissions/${submissionId}/turn/stream`,
      {
        method: "POST",
        body: JSON.stringify(body),
        timeout: TURN_STREAM_MAX_TIMEOUT,
        read: (res) => readTurnStream(res, onText, idleTimeout),
      },
    );
  },
  /** Student signs off on Vision's reading. Server stamps
   *  extraction_confirmed_at and spawns the integrity + grading
   *  background pipeline — neither fires until this is called.
   *
   *  Optional `edits`: a sparse map of student corrections to the
   *  Vision extraction (OCR misreads). Keys are
   *  `"{problem_position}:{step_num}"` for steps and
   *  `"{problem_position}:final"` for final answers; values are the
   *  student's plain-English replacement text. Empty string clears
   *  that row. The server overlays edits onto the stored extraction
   *  before grading runs, and preserves the Vision original on the
   *  submission row for the teacher review view. */
  confirmExtraction(submissionId: string, edits?: Record<string, string>) {
    const hasEdits = edits && Object.keys(edits).length > 0;
    return apiFetch<{ status: string; already_confirmed?: boolean }>(
      `/school/student/submissions/${submissionId}/confirm-extraction`,
      hasEdits
        ? { method: "POST", body: JSON.stringify({ edits }) }
        : { method: "POST" },
    );
  },
  /** Student said most of the reading is wrong — routes submission
   *  to teacher for manual grading. Does NOT spawn integrity or
   *  grading. Mutually exclusive with confirmExtraction — the
   *  server 409s if either terminal state is already set.
   *
   *  Optional `note` ("what did it get wrong?") and `edits` (lines the
   *  student fixed first, same shape as confirmExtraction's) ride along
   *  for the teacher; neither is ever graded. */
  flagExtractionSubmission(
    submissionId: string,
    body?: { note?: string; edits?: Record<string, string> },
  ) {
    const note = body?.note?.trim() || null;
    const edits = body?.edits && Object.keys(body.edits).length > 0 ? body.edits : null;
    return apiFetch<{ status: string; already_flagged?: boolean }>(
      `/school/student/submissions/${submissionId}/flag-extraction`,
      note || edits
        ? { method: "POST", body: JSON.stringify({ note, edits }) }
        : { method: "POST" },
    );
  },
  /** Replace the photos of a flagged, ungraded turn-in for a fresh
   *  reading — once. Same body and validation as `submitHomework`; the
   *  original photos are kept for the teacher. */
  retakeSubmission(
    submissionId: string,
    body: { files: string[]; rotations?: number[]; orientations?: string[] },
  ) {
    const json = JSON.stringify(body);
    return apiFetch<SubmitHomeworkResponse>(`/school/student/submissions/${submissionId}/retake`, {
      method: "POST",
      body: json,
      timeout: uploadTimeoutFor(json.length),
    });
  },
  // ── Learn-mode chat + Practice→Learn pivot ──
  stepChat(
    bankItemId: string,
    body: { step_index: number; question: string; prior_messages: SchoolChatMessage[] },
  ) {
    return apiFetch<{ reply: string }>(
      `/school/student/bank-item/${bankItemId}/step-chat`,
      { method: "POST", body: JSON.stringify(body), timeout: TUTOR_TIMEOUT },
    );
  },
  problemChat(
    bankItemId: string,
    body: { question: string; prior_messages: SchoolChatMessage[] },
  ) {
    return apiFetch<{ reply: string }>(
      `/school/student/bank-item/${bankItemId}/problem-chat`,
      { method: "POST", body: JSON.stringify(body), timeout: TUTOR_TIMEOUT },
    );
  },
  // ── Practice activity log ──
  /** Append a finished session's per-problem outcomes for a practice
   *  set. Append-only; the server inserts one row per supplied problem.
   *  Fire-and-forget at the call site — practice is formative, so a
   *  failed write must never block the student. */
  recordActivity(assignmentId: string, rows: PracticeActivityRow[]) {
    return apiFetch<{ recorded: number }>(
      `/school/student/practice/${assignmentId}/activity`,
      { method: "POST", body: JSON.stringify(rows) },
    );
  },
  /** A run's start or finish, for the open → start → finish funnel. */
  recordPracticeEvent(
    assignmentId: string,
    body: {
      event: "started" | "finished";
      mode: "practice" | "learn";
      run_id: string;
      problem_count: number;
    },
  ) {
    return apiFetch<{ recorded: boolean }>(
      `/school/student/practice/${assignmentId}/events`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },
  /** The student's own practice/learn history — totals plus recent
   *  activity grouped by set. Optionally scoped to one course. */
  practiceActivity(courseId?: string) {
    const q = courseId ? `?course_id=${encodeURIComponent(courseId)}` : "";
    return apiFetch<StudentPracticeActivityResponse>(
      `/school/student/practice/activity${q}`,
    );
  },
};

export interface SchoolChatMessage {
  role: "user" | "assistant";
  content: string;
}

// ── Integrity check types (mirror api/routes/integrity_check.py) ──

/**
 * Session-level disposition emitted by the agent's finish_check.
 * - pass: understood deeply.
 * - needs_practice: procedural only — did the work, theory is thin.
 *   Also covers the mom/tutor/AI-helped gray zone.
 * - tutor_pivot: got the problem wrong AND couldn't explain it.
 *   Learning, not cheating.
 * - flag_for_review: correct work on paper but can't articulate it,
 *   and/or behavioral red flags. Teacher reviews; agent never accuses.
 *
 * Null on the submission when status is extracting / awaiting_student /
 * in_progress / skipped_unreadable, or when the agent ran out of turns
 * without a conclusion (teacher-review fallback).
 */
export type IntegrityDisposition =
  | "pass"
  | "needs_practice"
  | "tutor_pivot"
  | "flag_for_review";

/** Teacher's session-level resolution of an integrity check — the
 *  "I handled this" action layered on top of the AI verdict. The three
 *  non-default outcomes all clear the flag from the roster's
 *  needs-attention aggregate. The disposition is untouched. */
export type IntegrityResolution =
  | "unresolved"
  | "cleared"
  | "confirmed_concern"
  | "contacted";

/** The three outcomes a teacher can choose when marking a check
 *  reviewed (excludes the default "unresolved"). */
export type IntegrityResolutionOutcome = Exclude<
  IntegrityResolution,
  "unresolved"
>;

export type IntegrityOverallStatus =
  | "no_check"           // HW has integrity checks disabled
  | "extracting"         // pipeline is still running Vision extraction
  | "awaiting_student"   // opening agent turn written, student hasn't engaged yet
  | "in_progress"        // student has sent >=1 message, check not yet complete
  | "complete"           // agent finished (or was force-finalized)
  | "skipped_unreadable"; // extraction confidence too low, no chat

export type IntegrityProblemStatus =
  | "pending"
  | "verdict_submitted"
  | "dismissed"
  | "skipped_unreadable"
  | "diagnosis_only";

/** Categorical bucket for the silent per-wrong-problem misconception
 *  diagnosis. procedural_slip / conceptual_gap come from the LLM;
 *  blank / unreadable / error are pipeline-side sentinels. Null on
 *  chat-probed rows (the chat verdict's ai_reasoning is richer). */
export type IntegrityDiagnosisKind =
  | "procedural_slip"
  | "conceptual_gap"
  | "blank"
  | "unreadable"
  | "error";

export interface IntegrityProblemSummary {
  problem_id: string;
  /** 0-based index in the *sampled* problem list. Internal — useful
   *  for ordering, NOT what to label the student. With MAX_SAMPLE=1
   *  this is always 0. */
  sample_position: number;
  /** 1-based position on the *homework* (i.e., 3 if it's the third
   *  problem on the assignment). What to show the student as
   *  "Problem N". Server computes from assignment.problem_ids. */
  hw_position: number;
  status: IntegrityProblemStatus;
  /** Question text the student is being asked about — rendered in the
   *  chat's reference panel so the student can see the original
   *  prompt alongside the agent's follow-ups. Null when the bank item
   *  was deleted between publish and state fetch. */
  question: string | null;
}

export type IntegrityTurnRole = "agent" | "student";

export interface IntegrityTurn {
  ordinal: number;
  role: IntegrityTurnRole;
  content: string;
  created_at: string;
  /** True on the agent turn that presents the inline variant problem
   *  (the one after `generate_variant` runs). Rendered distinctly so
   *  the student visually registers "this is a fresh problem to
   *  approach," not normal chat flow. Defaults to false on older
   *  server responses. */
  is_variant_probe?: boolean;
}

/**
 * Behavioral signals the student client captures during a turn.
 * Shape mirrors api/routes/integrity_check.py::TurnTelemetry. Sent
 * on POST /turn as `body.telemetry`; persisted on the student turn
 * row; never returned to the student in the state response.
 */
export interface IntegrityTurnTelemetry {
  focus_blur_events: Array<{ at: string; duration_ms: number }>;
  paste_events: Array<{ at: string; byte_count: number }>;
  typing_cadence: {
    total_ms: number;
    pauses_over_3s: number;
    edits: number;
  } | null;
  need_more_time_used: boolean;
  device_type: "desktop" | "mobile" | null;
}

export interface IntegrityStateResponse {
  submission_id: string;
  overall_status: IntegrityOverallStatus;
  disposition: IntegrityDisposition | null;
  /** Vision extraction of the student's own work for the sampled
   *  problem. Null when no check has started yet (pipeline still
   *  extracting or integrity disabled). */
  extraction: IntegrityExtraction | null;
  problems: IntegrityProblemSummary[];
  transcript: IntegrityTurn[];
  /** True once the student has used their one "I'm stuck" tap on the
   *  problem. The button disables (server-enforced either way). */
  stuck_tap_used: boolean;
  /** Closed because the student didn't finish it (never answered / left
   *  partway). The chat says so instead of the "thanks" closing. */
  closed_unfinished: boolean;
  /** True when the agent read the student's last two replies as not
   *  trying ("idk", filler). The chat shows a one-time, non-blocking
   *  "answer in your own words" popup; nothing is refused. */
  nudge_own_words: boolean;
}

// ── Teacher integrity detail (mirror api/routes/integrity_check.py) ──

export type TeacherIntegrityTurnRole =
  | "agent"
  | "agent_note"
  | "student"
  | "tool_call"
  | "tool_result";

export interface TeacherIntegrityTranscriptTurn {
  ordinal: number;
  role: TeacherIntegrityTurnRole;
  content: string;
  tool_name: string | null;
  seconds_on_turn: number | null;
  created_at: string;
  /** Client-captured behavioral signals for this student turn —
   *  focus/blur events, paste events, typing cadence. Populated on
   *  student rows only; null elsewhere. Teacher-facing evidence. */
  telemetry: IntegrityTurnTelemetry | null;
}

/** Backend `ExtractionStepOut` (api/schemas/extraction.py). One work step
 *  Vision transcribed; `problem_position` is the 1-based HW problem it
 *  belongs to, null when the extractor couldn't confidently attribute it
 *  (scratchwork, cross-problem setup). */
export type IntegrityExtractionStep = Schemas["ExtractionStepOut"];

/** Backend `ExtractionFinalAnswerOut` (api/schemas/extraction.py). One
 *  entry per HW problem that had a discernible answer on the page. */
export type IntegrityExtractionFinalAnswer = Schemas["ExtractionFinalAnswerOut"];

/** Backend `ExtractionOut` (api/schemas/extraction.py): ordered steps +
 *  per-problem final answers + overall confidence. Aliased onto the
 *  generated schema so it can't drift. */
export type IntegrityExtraction = Schemas["ExtractionOut"];

/**
 * Six-dimension rubric stored per probed problem. Required dimensions
 * (paraphrase_originality, causal_fluency) always carry a low/mid/high
 * score. Optional dimensions carry "not_probed" when the agent didn't
 * ask that follow-up; self_correction carries "not_observed" when
 * there wasn't enough turn volume to judge.
 */
export interface IntegrityRubric {
  paraphrase_originality: "low" | "mid" | "high";
  causal_fluency: "low" | "mid" | "high";
  transfer: "low" | "mid" | "high" | "not_probed";
  prediction: "low" | "mid" | "high" | "not_probed";
  authority_resistance: "low" | "mid" | "high" | "not_probed";
  self_correction: "low" | "mid" | "high" | "not_observed";
}

export type IntegrityInlineVariantResult =
  | "specific_approach"
  | "approach_after_followup"
  | "blank_or_wrong"
  | "not_applicable";

export interface TeacherIntegrityProblemRow {
  problem_id: string;
  bank_item_id: string;
  question: string;
  sample_position: number;
  /** 1-based HW position — what the student saw as "Problem N" in
   *  chat. Render this on the teacher panel so the label matches the
   *  student's experience. */
  hw_position: number;
  status: IntegrityProblemStatus;
  rubric: IntegrityRubric | null;
  ai_reasoning: string | null;
  teacher_dismissed: boolean;
  teacher_dismissal_reason: string | null;
  student_work_extraction: IntegrityExtraction | null;
  /** Silent misconception hypothesis written from the student's
   *  extracted work alone. Populated only on `diagnosis_only` rows
   *  (every wrong problem the chat didn't probe). Null on chat-probed
   *  rows AND on `blank` / `unreadable` / `error` kinds where the UI
   *  renders fallback copy from `diagnosis_kind` instead. */
  diagnosis_note: string | null;
  /** Categorical bucket for the diagnosis. See IntegrityDiagnosisKind. */
  diagnosis_kind: IntegrityDiagnosisKind | null;
}

export type IntegrityActivityReason =
  | "large_paste"
  | "full_paste"
  | "long_tab_out"
  | "dominant_tab_out";

export interface IntegrityActivityNotableTurn {
  ordinal: number;
  reasons: IntegrityActivityReason[];
}

/** Precomputed rollup of student-turn telemetry — what the teacher
 *  panel renders. Null when no student turn carried telemetry, the
 *  check hasn't finalized, or the row predates activity_summary. */
export interface IntegrityActivitySummary {
  totals: {
    tab_out_count: number;
    tab_out_total_ms: number;
    paste_count: number;
    paste_total_chars: number;
    paste_largest_chars: number;
  };
  notable_turns: IntegrityActivityNotableTurn[];
}

export interface TeacherIntegrityDetail {
  submission_id: string;
  overall_status: string;
  disposition: IntegrityDisposition | null;
  overall_summary: string | null;
  // 4-8 word verdict title the agent emitted in finish_check. Null when
  // no AI verdict ran (skipped_unreadable / force-finalize) — the banner
  // falls back to the hardcoded INTEGRITY_STYLE label in those cases.
  headline: string | null;
  /** Why a complete check has no disposition. not_started / left_partway
   *  = the student didn't finish; turn_cap = inconclusive. Null when the
   *  agent reached a verdict or the check is still open. */
  incomplete_reason: IntegrityIncompleteReason | null;
  inline_variant_used: boolean;
  inline_variant_result: IntegrityInlineVariantResult | null;
  activity_summary: IntegrityActivitySummary | null;
  /** Teacher-action layer (separate from the AI verdict). The
   *  resolution a teacher set after reviewing; "unresolved" until then. */
  resolution: IntegrityResolution;
  /** Name of the teacher who resolved it + when. Both null while
   *  unresolved. */
  resolved_by_name: string | null;
  resolved_at: string | null;
  problems: TeacherIntegrityProblemRow[];
  transcript: TeacherIntegrityTranscriptTurn[];
  /** Three or more replies in a row the agent read as not trying.
   *  Shown as a neutral note beside the summary — never a flag. */
  didnt_engage: boolean;
}

// ── Contact endpoints ──

export type ContactLead = Schemas["ContactFormRequest"];
export type LeadOutcome = Schemas["LeadOutcomeRequest"];

export const contact = {
  submitLead(data: ContactLead) {
    return apiFetch<{ status: string; message: string }>("/contact/lead", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },
  /** How the calendar ended for a lead already sent: booked, wants
   *  other times, or it didn't load. */
  reportOutcome(data: LeadOutcome) {
    return apiFetch<{ status: string }>("/contact/lead/outcome", {
      method: "POST",
      // A booking is often the last thing they do before closing the tab.
      keepalive: true,
      body: JSON.stringify(data),
    });
  },
};
