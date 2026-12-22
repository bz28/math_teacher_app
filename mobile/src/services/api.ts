import * as SecureStore from "expo-secure-store";
import type { components } from "./api-schema.gen";

// Server-derived schema types (generated from the FastAPI OpenAPI spec via
// `npm run gen:api`). Aliasing the client types to these makes backend contract
// drift a compile error instead of a runtime surprise.
type Schemas = components["schemas"];

const DEV_HOST = process.env.EXPO_PUBLIC_API_HOST ?? "localhost";
const DEV_PORT = process.env.EXPO_PUBLIC_API_PORT ?? "8000";
// Any known public tunnel host -> HTTPS without port. Direct LAN/localhost
// dev keeps http+port. Add new tunnel suffixes here as we adopt them.
const isNgrok = DEV_HOST.endsWith(".ngrok-free.dev");
const isCloudflareTunnel = DEV_HOST.endsWith(".trycloudflare.com");
const isTunnel = isNgrok || isCloudflareTunnel;
const API_BASE = __DEV__
  ? isTunnel
    ? `https://${DEV_HOST}/v1`
    : `http://${DEV_HOST}:${DEV_PORT}/v1`
  : "https://mathteacherapp-production.up.railway.app/v1";

// One-time diagnostic on bundle load. If Metro served a stale bundle
// (i.e. expo started without --clear after .env changed), this will
// print a host that doesn't match mobile/.env — that's the smoking gun.
if (__DEV__) console.warn(`[api] API_BASE = ${API_BASE}`);

const ACCESS_TOKEN_KEY = "access_token";
const REFRESH_TOKEN_KEY = "refresh_token";

// Session types
export interface StepDetail {
  title?: string;
  description: string;
  final_answer?: string;
  choices?: string[];
}

export interface SessionData {
  id: string;
  problem: string;
  problem_type: string;
  current_step: number;
  total_steps: number;
  status: string;
  mode: string;
  subject: string;
  steps: StepDetail[];
}

export interface StepResponse {
  action: string;
  feedback: string;
  current_step: number;
  total_steps: number;
  is_correct: boolean;
}

const DEFAULT_TIMEOUT_MS = 15_000;
const LLM_TIMEOUT_MS = 30_000;
// A Learn chat reply: the tutor thinks first, and the server's worst
// case is 2 attempts of 45 s plus a 1 s backoff (api/core/tutor.py
// TUTOR_WORST_CASE_S = 91 s). Waiting past it means the student sees how
// the reply ended ("That's a big question…") instead of a timeout while
// the server is still answering. Mirrors web's TUTOR_TIMEOUT.
const TUTOR_TIMEOUT_MS = 120_000;

const USER_NAME_KEY = "user_name";
const USER_ID_KEY = "user_id";
const USER_ROLE_KEY = "user_role";
const USER_SCHOOL_KEY = "user_school_id";

let _authToken: string | null = null;
let _refreshToken: string | null = null;
let _refreshPromise: Promise<RefreshResult> | null = null;
let _onSessionExpired: (() => void) | null = null;
let _userName: string | null = null;
let _userId: string | null = null;
let _userRole: string | null = null;
let _userSchoolId: string | null = null;

// Structured outcome of a refresh attempt. The previous design used a
// boolean return plus a module-level `_lastRefreshWasAuthRejection`
// flag to communicate the second bit of information. That flag was
// racy: it lived outside any single request's lifecycle, so when
// multiple in-flight 401s converged on the shared refresh promise, a
// later refresh could mutate the flag between an earlier caller's
// "did it succeed?" check and its "should I clear tokens?" check —
// occasionally clearing tokens after a transient failure (silent
// logout) or leaving stale tokens after a real auth rejection.
// Returning the outcome through the promise eliminates the shared
// state: each caller awaits and reads its own answer. Mirrors
// web/src/lib/api.ts and dashboard/src/lib/api.ts.
type RefreshResult = "success" | "auth_rejected" | "transient_error";

// When the dev backend is fronted by ngrok-free, every request without
// this header gets the HTML "ERR_NGROK_6024 — you are about to visit"
// interstitial instead of the real API response. The fetch then either
// throws "Network request failed" trying to parse HTML as JSON or
// silently fails downstream. Setting the header on every request via
// the central wrapper makes the interstitial vanish.
function withNgrokBypass(headers: HeadersInit | undefined): HeadersInit | undefined {
  if (!isNgrok) return headers;
  return { ...(headers ?? {}), "ngrok-skip-browser-warning": "1" };
}

function fetchWithTimeout(url: string, init: RequestInit, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<Response> {
  const controller = new AbortController();
  const id = setTimeout(() => controller.abort(), timeoutMs);
  return fetch(url, {
    ...init,
    headers: withNgrokBypass(init.headers),
    signal: controller.signal,
  }).finally(() => clearTimeout(id));
}

export function setOnSessionExpired(callback: () => void) {
  _onSessionExpired = callback;
}

export async function saveTokens(access: string, refresh: string) {
  _authToken = access;
  _refreshToken = refresh;
  await Promise.all([
    SecureStore.setItemAsync(ACCESS_TOKEN_KEY, access),
    SecureStore.setItemAsync(REFRESH_TOKEN_KEY, refresh),
  ]);
}

export async function saveUserName(name: string) {
  _userName = name;
  await SecureStore.setItemAsync(USER_NAME_KEY, name);
}

export function getUserName(): string | null {
  return _userName;
}

export async function saveUserId(id: string) {
  _userId = id;
  await SecureStore.setItemAsync(USER_ID_KEY, id);
}

export function getUserId(): string | null {
  return _userId;
}

/** Account role ("student" | "teacher" | "admin"). Null until /auth/me resolves. */
export function getUserRole(): string | null {
  return _userRole;
}

/** Whether /auth/me says the user still has to agree to the current terms. */
let _needsTermsAcceptance = false;
export function getNeedsTermsAcceptance(): boolean {
  return _needsTermsAcceptance;
}

/** School the user belongs to, or null for personal learners. */
export function getUserSchoolId(): string | null {
  return _userSchoolId;
}

export interface Me {
  id: string;
  name?: string;
  role: string;
  school_id: string | null;
  school_name?: string | null;
  /** True until the user agrees to the current Terms and Privacy Policy. */
  needs_terms_acceptance?: boolean;
  /** When a school's student asked for their account to be deleted; null if no open request. */
  deletion_requested_at?: string | null;
}

/** Cache + persist the identity fields we route on (id, name, role, school). */
async function cacheMe(data: Me): Promise<void> {
  _userRole = data.role ?? null;
  _userSchoolId = data.school_id ?? null;
  _needsTermsAcceptance = data.needs_terms_acceptance ?? false;
  await Promise.all([
    data.id ? saveUserId(data.id) : Promise.resolve(),
    data.name ? saveUserName(data.name) : Promise.resolve(),
    SecureStore.setItemAsync(USER_ROLE_KEY, _userRole ?? ""),
    SecureStore.setItemAsync(USER_SCHOOL_KEY, _userSchoolId ?? ""),
  ]);
}

/** A school's student asking for their account to be deleted; one of
 *  their teachers approves or declines. Asking again is a no-op. */
export async function requestAccountDeletion(): Promise<void> {
  const resp = await _fetchWithRefresh(`${API_BASE}/auth/account/deletion-request`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!resp.ok) {
    const data = await resp.json().catch(() => null);
    throw new Error(extractError(data, resp.status));
  }
}

/** Record agreement to the current Terms and Privacy Policy (204, no body). */
export async function acceptTerms(): Promise<void> {
  const resp = await _fetchWithRefresh(`${API_BASE}/auth/me/accept-terms`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!resp.ok) {
    const data = await resp.json().catch(() => null);
    throw new Error(extractError(data, resp.status));
  }
}

/**
 * Fetch the current user from /auth/me and cache the fields the app
 * routes on (id, name, role, school_id). Returns null on failure.
 */
export async function fetchMe(): Promise<Me | null> {
  try {
    const data = await apiGet<Me>("/auth/me");
    await cacheMe(data);
    return data;
  } catch {
    return null;
  }
}

export async function loadStoredAuth(): Promise<boolean> {
  const [access, refresh, storedName, storedId, storedRole, storedSchool] = await Promise.all([
    SecureStore.getItemAsync(ACCESS_TOKEN_KEY),
    SecureStore.getItemAsync(REFRESH_TOKEN_KEY),
    SecureStore.getItemAsync(USER_NAME_KEY),
    SecureStore.getItemAsync(USER_ID_KEY),
    SecureStore.getItemAsync(USER_ROLE_KEY),
    SecureStore.getItemAsync(USER_SCHOOL_KEY),
  ]);
  if (!access || !refresh) return false;
  _authToken = access;
  _refreshToken = refresh;
  _userName = storedName;
  _userId = storedId;
  // Seed role/school from cache so offline cold-starts can still route
  // correctly; the /auth/me below refreshes them when the network is up.
  _userRole = storedRole || null;
  _userSchoolId = storedSchool || null;
  // Verify the access token is still valid
  try {
    const resp = await fetchWithTimeout(`${API_BASE}/auth/me`, {
      headers: { Authorization: `Bearer ${access}` },
    });
    if (resp.ok) {
      await cacheMe(await resp.json());
      return true;
    }
    if (resp.status === 401) return (await _tryRefresh()) === "success";
    // Server error (5xx) — trust cached tokens rather than logging user out
    if (resp.status >= 500) return true;
    return false;
  } catch {
    // Network error / timeout — trust cached tokens rather than logging user out
    return true;
  }
}

export async function clearAuth() {
  _authToken = null;
  _refreshToken = null;
  _userName = null;
  _userId = null;
  _userRole = null;
  _userSchoolId = null;
  await Promise.all([
    SecureStore.deleteItemAsync(ACCESS_TOKEN_KEY),
    SecureStore.deleteItemAsync(REFRESH_TOKEN_KEY),
    SecureStore.deleteItemAsync(USER_NAME_KEY),
    SecureStore.deleteItemAsync(USER_ID_KEY),
    SecureStore.deleteItemAsync(USER_ROLE_KEY),
    SecureStore.deleteItemAsync(USER_SCHOOL_KEY),
  ]);
}

async function _tryRefresh(): Promise<RefreshResult> {
  if (!_refreshToken) return "auth_rejected";
  // Deduplicate concurrent refresh attempts
  if (_refreshPromise) return _refreshPromise;
  _refreshPromise = _doRefresh();
  try {
    return await _refreshPromise;
  } finally {
    _refreshPromise = null;
  }
}

async function _doRefresh(): Promise<RefreshResult> {
  try {
    const resp = await fetchWithTimeout(`${API_BASE}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: _refreshToken }),
    });
    // Definitive rejection — token is revoked or invalid
    if (resp.status === 401) return "auth_rejected";
    // Server error — don't treat as auth failure, token may still be valid
    if (!resp.ok) return "transient_error";
    const data = await resp.json();
    await saveTokens(data.access_token, data.refresh_token);
    return "success";
  } catch {
    return "transient_error";
  }
}


function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (_authToken) headers["Authorization"] = `Bearer ${_authToken}`;
  return headers;
}

function extractError(data: Record<string, unknown> | null, status: number): string {
  if (!data) return `Request failed (${status})`;
  // Handle entitlement error format: { error: "entitlement_required", message: "..." }
  if (data.error === "entitlement_required" && typeof data.message === "string") {
    return data.message;
  }
  if (!data.detail) return `Request failed (${status})`;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail.map((e: { msg?: string }) => e.msg ?? String(e)).join(". ");
  }
  return `Request failed (${status})`;
}

async function _fetchWithRefresh(url: string, init: RequestInit, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<Response> {
  let resp = await fetchWithTimeout(url, init, timeoutMs);
  if (resp.status === 401 && _refreshToken) {
    const result = await _tryRefresh();
    if (result === "success") {
      // Retry with new token
      const newInit = { ...init, headers: authHeaders() };
      resp = await fetchWithTimeout(url, newInit, timeoutMs);
    } else if (result === "auth_rejected") {
      // Only clear auth on definitive 401 from refresh endpoint.
      // Network errors / 5xx leave tokens intact so a later retry can succeed.
      await clearAuth();
      _onSessionExpired?.();
    }
  }
  // Entitlement 403s carry a structured body ({ error: "entitlement_required",
  // entitlement, message, is_limit }). Convert here — in the shared path — so
  // every verb (POST/GET/DELETE) surfaces an EntitlementError identically. Read
  // a clone so a non-entitlement 403 still lets the caller read resp.json().
  if (resp.status === 403) {
    const data = await resp.clone().json().catch(() => null);
    if (data?.error === "entitlement_required") {
      throw new EntitlementError(
        typeof data.message === "string" ? data.message : "Feature requires Pro subscription",
        typeof data.entitlement === "string" ? data.entitlement : "",
        data.is_limit === true,
      );
    }
  }
  return resp;
}

export class EntitlementError extends Error {
  public entitlement: string;
  /** True when the 403 was a usage-limit hit; false when it's a Pro-only gate. */
  public isLimit: boolean;
  constructor(message: string, entitlement: string, isLimit = false) {
    super(message);
    this.name = "EntitlementError";
    this.entitlement = entitlement;
    this.isLimit = isLimit;
  }
}

async function apiPost<T>(path: string, body: object, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<T> {
  const resp = await _fetchWithRefresh(`${API_BASE}${path}`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(body),
  }, timeoutMs);
  if (!resp.ok) {
    const data = await resp.json().catch(() => null);
    throw new Error(extractError(data, resp.status));
  }
  return resp.json();
}

async function apiGet<T>(path: string): Promise<T> {
  const resp = await _fetchWithRefresh(`${API_BASE}${path}`, { headers: authHeaders() });
  if (!resp.ok) {
    const data = await resp.json().catch(() => null);
    throw new Error(extractError(data, resp.status));
  }
  return resp.json();
}

async function apiDelete(path: string, body: object): Promise<void> {
  const resp = await _fetchWithRefresh(`${API_BASE}${path}`, {
    method: "DELETE",
    headers: authHeaders(),
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const data = await resp.json().catch(() => null);
    throw new Error(extractError(data, resp.status));
  }
}

// Session API — LLM-backed endpoints use longer timeout
export const createSession = (
  problem: string, mode: string = "learn", subject: string = "math", imageBase64?: string,
) =>
  apiPost<SessionData>(
    "/session",
    { problem, mode, subject, ...(imageBase64 && { image_base64: imageBase64 }) },
    LLM_TIMEOUT_MS,
  );

export const getSession = (id: string) =>
  apiGet<SessionData>(`/session/${id}`);

export const respondToStep = (
  id: string,
  studentResponse: string,
  requestAdvance = false,
) =>
  apiPost<StepResponse>(`/session/${id}/respond`, {
    student_response: studentResponse,
    request_advance: requestAdvance,
  }, TUTOR_TIMEOUT_MS);

// Session history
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

// ── School student ─────────────────────────────────────────
export type SchoolAssignment = Schemas["DashboardAssignment"];
export type SchoolGrade = Schemas["DashboardGrade"];
export type SchoolDashboard = Schemas["StudentDashboardResponse"];

export const getSchoolDashboard = () =>
  apiGet<SchoolDashboard>("/school/student/dashboard");

export const getSchoolGrades = () =>
  apiGet<{ grades: SchoolGrade[] }>("/school/student/grades");

/** Enroll the current student in a section by join code. */
export const joinSection = (joinCode: string) =>
  apiPost<{ status: string; section_id: string }>("/teacher/join", { join_code: joinCode });

export type HomeworkProblem = Schemas["StudentHomeworkProblem"];
export type HomeworkGradeBreakdown = Schemas["StudentProblemFeedback"];
export type HomeworkDetail = Schemas["StudentHomeworkDetail"];

export const getHomework = (assignmentId: string) =>
  apiGet<HomeworkDetail>(`/school/student/homework/${assignmentId}`);

// The submit body is every page inline as base64, so its wall-clock is
// the phone's upload speed, not the server (which only inserts a row
// and kicks off extraction in the background). A fixed 30s aborted
// multi-page submits on cellular and the student saw a connection
// error (prod, 2026-09-14, web). Budget by size: a round-trip floor
// plus the bytes at a pessimistic 100 KB/s, capped so a dead link
// still fails.
const UPLOAD_TIMEOUT_FLOOR_MS = 30_000;
const UPLOAD_TIMEOUT_CEILING_MS = 10 * 60_000;
const UPLOAD_SLOW_LINK_BYTES_PER_SEC = 100 * 1024;

export function uploadTimeoutFor(bodyBytes: number): number {
  const transferMs = (bodyBytes / UPLOAD_SLOW_LINK_BYTES_PER_SEC) * 1000;
  return Math.min(UPLOAD_TIMEOUT_CEILING_MS, UPLOAD_TIMEOUT_FLOOR_MS + transferMs);
}

/** Submit photos of handwritten work. Timeout scales with payload size. */
/** `rotations`: clockwise quarter turns per file, parallel to `files` —
 *  the server stores each page the way the student turned it.
 *  `orientations`: how each file got past the sideways check, parallel to
 *  `files` — audit only, logged on the submission. */
export const submitHomework = (
  assignmentId: string,
  files: string[],
  rotations?: number[],
  orientations?: string[],
) =>
  apiPost<{ submission_id: string; submitted_at: string; is_late: boolean }>(
    `/school/student/homework/${assignmentId}/submit`,
    { files, rotations, orientations },
    uploadTimeoutFor(files.reduce((n, f) => n + f.length, 0)),
  );

/** Replace the photos of a flagged, ungraded turn-in for a fresh reading —
 *  once. Same arguments and validation as `submitHomework`; the original
 *  photos are kept for the teacher. */
export const retakeSubmission = (
  submissionId: string,
  files: string[],
  rotations?: number[],
  orientations?: string[],
) =>
  apiPost<{ submission_id: string; submitted_at: string; is_late: boolean }>(
    `/school/student/submissions/${submissionId}/retake`,
    { files, rotations, orientations },
    uploadTimeoutFor(files.reduce((n, f) => n + f.length, 0)),
  );

/** Free pixel check behind the upload screen's sideways block (and, for
 *  a PDF, its too-small pages). `image` is a small copy of one photo, or
 *  a whole PDF. */
export const checkPageOrientation = (image: string) =>
  apiPost<Schemas["PageOrientationResponse"]>(
    `/school/student/homework/page-orientation`,
    { image },
    uploadTimeoutFor(image.length),
  );

// The Vision extraction wire shape — a flat list of steps and final
// answers, each tagged with the 1-based HW problem_position it belongs to
// (null = unattributed scratchwork). The UI groups by position. These
// alias the backend-generated schemas so the wire shape has a single
// authoritative source (api/schemas/extraction.py) instead of a
// hand-maintained copy that can drift. `SubmissionState` mirrors
// StudentSubmissionDetail — it additionally carries `final_answers`,
// which mobile doesn't currently read.
export type ExtractionStep = Schemas["ExtractionStepOut"];
export type ExtractionFinalAnswer = Schemas["ExtractionFinalAnswerOut"];
export type Extraction = Schemas["ExtractionOut"];
export type SubmissionFile = Schemas["SubmissionFileOut"];
export type SubmissionState = Schemas["StudentSubmissionDetail"];

export const getSubmission = (assignmentId: string) =>
  apiGet<SubmissionState>(`/school/student/homework/${assignmentId}/submission`);

/** Sign off on the OCR'd work so grading/integrity can run. */
/**
 * Confirm the OCR'd work, optionally with student corrections. `edits` is a
 * sparse map keyed "{problem_position}:{step_num}" (a step's plain-English) or
 * "{problem_position}:final" (a final answer); an empty value deletes that row.
 */
export const confirmExtraction = (submissionId: string, edits?: Record<string, string>) =>
  apiPost<{ status: string; already_confirmed: boolean }>(
    `/school/student/submissions/${submissionId}/confirm-extraction`,
    { edits: edits && Object.keys(edits).length > 0 ? edits : null },
  );

/** Max length of the flag note — the server's `_MAX_FLAG_NOTE_LEN`. */
export const FLAG_NOTE_MAX = 500;

/** "The whole reading is wrong" — routes the submission to manual teacher grading.
 *  The optional note ("what did it get wrong?") and any lines the student
 *  fixed first go to the teacher; neither is ever graded. */
export const flagExtraction = (
  submissionId: string,
  body?: { note?: string; edits?: Record<string, string> },
) =>
  apiPost<{ status: string; already_flagged: boolean }>(
    `/school/student/submissions/${submissionId}/flag-extraction`,
    {
      note: body?.note?.trim() || null,
      edits: body?.edits && Object.keys(body.edits).length > 0 ? body.edits : null,
    },
  );

export const MIN_INTEGRITY_MESSAGE_CHARS = 5;

export type IntegrityProblem = Schemas["ProblemSummary"];
export type IntegrityTurn = Schemas["TurnOut"];
// overall_status: no_check | extracting | awaiting_student | in_progress |
// complete | skipped_unreadable. disposition is teacher-only (null to the
// student until complete, and even then pass/flag look the same at the door).
export type IntegrityState = Schemas["IntegrityStateResponse"];

export const getIntegrityState = (submissionId: string) =>
  apiGet<IntegrityState>(`/school/student/integrity/submissions/${submissionId}`);

/**
 * Send a student turn and get the agent's reply (runs the agent loop, so slow).
 * `stuck` = an "I'm stuck" tap: the server ignores `message`, writes its own
 * canonical text, and allows it once per problem.
 */
export const postIntegrityTurn = (
  submissionId: string,
  message: string,
  secondsOnTurn: number,
  telemetry?: Schemas["TurnTelemetry"],
  stuck = false,
) =>
  apiPost<IntegrityState>(
    `/school/student/integrity/submissions/${submissionId}/turn`,
    {
      message,
      stuck,
      seconds_on_turn: secondsOnTurn,
      telemetry: telemetry ?? { device_type: "mobile" },
    },
    LLM_TIMEOUT_MS,
  );

// ── Teacher-assigned practice (ungraded; self-checked client-side) ──
export type StudentClass = Schemas["StudentClassSummary"];
export type PracticeSet = Schemas["StudentPracticeSummary"];
export type PracticeSetDetail = Schemas["StudentPracticeDetail"];
export type PracticeSetProblem = Schemas["StudentPracticeProblem"];

/** Sections the student is enrolled in (one row per section; dedupe by course_id). */
export const getStudentClasses = () =>
  apiGet<StudentClass[]>("/school/student/classes");

export const getCoursePractice = (courseId: string) =>
  apiGet<PracticeSet[]>(`/school/student/courses/${courseId}/practice`);

/** Practice problems ship final_answer + distractors so the student self-checks. */
export const getPracticeDetail = (assignmentId: string) =>
  apiGet<PracticeSetDetail>(`/school/student/practice/${assignmentId}`);

export const getSessionHistory = (subject: string, limit = 20, offset = 0) =>
  apiGet<SessionHistoryResponse>(`/session/history?subject=${subject}&limit=${limit}&offset=${offset}`);

// Weak spots — recent problems where the student's submitted work was
// flagged by diagnosis. Powers the Review tab.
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

export const getWeakSpots = (subject: string, limit = 20) =>
  apiGet<WeakSpotsResponse>(`/weak-spots?subject=${subject}&limit=${limit}`);

export const createMockTestSession = (problem: string, allProblems?: string[]) =>
  apiPost<{ id: string }>("/session/mock-test", { problem, all_problems: allProblems ?? [] });

export const completeMockTestSession = (id: string, totalQuestions: number, correctCount: number) =>
  apiPost<{ status: string }>(`/session/mock-test/${id}/complete`, {
    total_questions: totalQuestions,
    correct_count: correctCount,
  });

export const createPracticeBatchSession = (problem: string) =>
  apiPost<{ id: string }>("/session/practice-batch", { problem });

export const completePracticeBatchSession = (id: string, totalQuestions: number, correctCount: number) =>
  apiPost<{ status: string }>(`/session/practice-batch/${id}/complete`, {
    total_questions: totalQuestions,
    correct_count: correctCount,
  });

// Auth API
// A login either grants tokens or — for MFA-enabled (teacher/admin)
// accounts — returns an `mfa_pending_token` with no access token. Mobile
// has no MFA code-entry flow, so the caller treats a token-less response
// as "a teacher signed in" and routes to the web-app gate.
export const login = (email: string, password: string) =>
  apiPost<{ access_token?: string; refresh_token?: string; mfa_pending_token?: string }>(
    "/auth/login",
    { email, password },
  );

export const checkEmail = (email: string) =>
  apiPost<{ available: boolean }>("/auth/check-email", { email });

export const register = (
  email: string,
  password: string,
  name: string,
  gradeLevel: number,
  joinCode: string,
  acceptTermsChecked: boolean,
) =>
  apiPost<{ access_token: string; refresh_token: string }>("/auth/register", {
    email,
    password,
    name,
    grade_level: gradeLevel,
    // Required: signup is invite-only, and the API refuses a student
    // without a class code. It enrolls them in that section and stamps
    // school_id.
    join_code: joinCode,
    // The required agreement checkbox; the API refuses signup without it.
    accept_terms: acceptTermsChecked,
  });

export const forgotPassword = (email: string) =>
  apiPost<{ status: string; message: string }>("/auth/forgot-password", { email });

export const deleteAccount = (password: string) =>
  apiDelete("/auth/account", { password });

/** The user's personal data as a JSON object (account, activity, role-specific). */
export const getMyData = () => apiGet<Record<string, unknown>>("/auth/my-data");

// Entitlements
export interface EntitlementLimits {
  daily_sessions_used: number;
  daily_sessions_limit: number | null;
  daily_scans_used: number;
  daily_scans_limit: number | null;
  daily_chats_used: number;
  daily_chats_limit: number | null;
}

export interface EntitlementsData {
  is_pro: boolean;
  subscription_tier: string;
  subscription_status: string;
  subscription_expires_at: string | null;
  limits: EntitlementLimits;
  gated_features: string[];
}

export const getEntitlements = () =>
  apiGet<EntitlementsData>("/auth/entitlements");

// Practice API
export interface PracticeProblem {
  question: string;
  answer: string;
  distractors?: string[];
}

/**
 * Call /practice/generate with one of two shapes:
 *   - `problem: string` + `count > 0`  → backend generates `count` similar problems from this source
 *   - `problem: string` + `count === 0` → backend solves the problem (returns answer + distractors)
 *   - `problems: string[]` + `count > 0` → backend round-robins across sources, returns `count` total
 *   - `problems: string[]` + `count === 0` → backend returns one similar per source (length-preserving)
 */
export const generatePracticeProblems = (
  problem: string | string[],
  count: number,
  subject: string = "math",
) => {
  const body = Array.isArray(problem)
    ? { problems: problem, count, subject }
    : { problem, count, subject };
  return apiPost<{ problems: PracticeProblem[] }>("/practice/generate", body, LLM_TIMEOUT_MS);
};

export const checkPracticeAnswer = (question: string, correctAnswer: string, userAnswer: string, subject: string = "math") =>
  apiPost<{ is_correct: boolean }>("/practice/check", {
    question,
    correct_answer: correctAnswer,
    user_answer: userAnswer,
    subject,
  }, LLM_TIMEOUT_MS);

// Image API — vision calls can be slow
export const extractProblemsFromImage = (imageBase64: string, subject: string = "math") =>
  apiPost<{ problems: string[]; confidence: string }>("/image/extract", {
    image_base64: imageBase64,
    subject,
  }, LLM_TIMEOUT_MS);

// Work submission API
export interface WorkDiagnosisStep {
  step_description: string;
  status: "correct" | "error" | "skipped" | "suboptimal" | "unclear";
  student_work: string | null;
  feedback: string | null;
}

export interface WorkDiagnosis {
  steps: WorkDiagnosisStep[];
  summary: string;
  has_issues: boolean;
  overall_feedback: string;
}

export interface SubmitWorkResponse {
  id: string;
  diagnosis: WorkDiagnosis | null;
}

export const submitWork = (
  imageBase64: string,
  problemText: string,
  userAnswer: string,
  userWasCorrect: boolean,
  subject: string = "math",
) =>
  apiPost<SubmitWorkResponse>("/work/submit", {
    image_base64: imageBase64,
    problem_text: problemText,
    user_answer: userAnswer,
    user_was_correct: userWasCorrect,
    subject,
  }, LLM_TIMEOUT_MS);

