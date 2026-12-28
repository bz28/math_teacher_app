// The single registry of activity-log actions.
//
// Every action written by api/core/audit_log.record_activity appears
// here exactly once, and this file is the ONLY source for both the
// filter dropdown and the sentence rendered in a row's Details column.
// They used to be independent hardcoded lists, which is how the five
// user.* actions ended up filterable but rendered as an em-dash: two
// lists, one updated, nobody noticed. One list can still fall behind
// the backend, but it can no longer disagree with itself.
//
// Adding an action: add an entry here and it appears in the dropdown,
// gets a sentence, and picks up its family's badge colour. Nothing
// else to touch.

export type ActivityFamily =
  | "assignment"
  | "generation"
  | "grade"
  | "bank_item"
  | "user"
  | "student";

export interface ActivityAction {
  /** The exact `action` string on the log row. */
  action: string;
  /** Short human name — the dropdown option, and the row's badge unless
   *  `badgeLabel` overrides it. */
  label: string;
  /** Sentence for the Details column, from the row's small metadata. */
  detail: (m: Meta) => string;
  /** Optional per-row badge override. One endpoint can be two different
   *  actions to a teacher — PATCH covers both re-tagging and renaming —
   *  and a "Retagged" badge over a "Renamed …" sentence contradicts
   *  itself on the same row. The dropdown still offers only `label`,
   *  because the backend has one action string to filter on. */
  badgeLabel?: (m: Meta) => string;
}

type Meta = Record<string, unknown>;

const str = (m: Meta, k: string) => (m[k] == null ? "" : String(m[k]));
const num = (m: Meta, k: string) =>
  typeof m[k] === "number" ? (m[k] as number) : undefined;
const quoted = (m: Meta, k: string, fallback: string) =>
  str(m, k) ? `${fallback} "${str(m, k)}"` : fallback;
const plural = (n: number | undefined, word: string) =>
  `${n ?? "?"} ${word}${n === 1 ? "" : "s"}`;
// turn_index is how many prior messages the student had already sent, so
// the human-facing turn number is one more. Depth is the struggle
// signal — a 9th question on one step is a different event from a 1st.
const turn = (n: number | undefined) =>
  n === undefined ? undefined : n === 0 ? "first question" : `question ${n + 1}`;
const join = (...parts: (string | false | undefined)[]) =>
  parts.filter(Boolean).join(" · ");

// Content field keys as they're written by the backend, in the words a
// teacher would use for them.
const FIELD_NAMES: Record<string, string> = {
  question: "question",
  solution: "solution",
  solution_steps: "solution",
  final_answer: "final answer",
  distractors: "answer choices",
};

const fields = (m: Meta): string => {
  const raw = Array.isArray(m.fields) ? (m.fields as unknown[]) : [];
  return raw.map((f) => FIELD_NAMES[String(f)] ?? String(f)).join(", ");
};

export const ACTIVITY_FAMILIES: {
  family: ActivityFamily;
  /** Group heading in the dropdown. */
  label: string;
  /** The group's "everything in here" option. Spelled out per family
   *  rather than derived from `label` — lowercasing "AI generation"
   *  gave "All ai generation". */
  allLabel: string;
}[] = [
  { family: "assignment", label: "Assignments", allLabel: "All assignment actions" },
  { family: "generation", label: "AI generation", allLabel: "All generation actions" },
  { family: "grade", label: "Grading", allLabel: "All grading actions" },
  { family: "bank_item", label: "Question bank", allLabel: "All question-bank actions" },
  { family: "user", label: "User administration", allLabel: "All user actions" },
  // NOTE: `student` is deliberately absent. ACTIVITY_FAMILIES drives the
  // filter dropdown in TeacherActivitySection, which is scoped to ONE
  // teacher (`actor_user_id: teacherId`) — so a student group there
  // would be nine options that can only ever return zero rows, the exact
  // "reads as a broken filter" complaint this registry was built to fix.
  // The student entries still live in ACTIVITY_ACTIONS below, because
  // BY_ACTION is built from it and supplies the row sentences wherever a
  // surface does render student events.
];

/** Why a homework upload was refused — `submission.rejected`'s
 *  `reason` (api/core/submission_rejections.py). */
export const UPLOAD_REJECTION_REASONS: Record<string, string> = {
  upload_too_large: "Upload too large to send",
  file_too_large: "A file was over its size cap",
  file_invalid: "A file wasn't a readable image or PDF",
  submission_too_large: "Submission over the total size cap",
  page_too_small: "A page was too small to read",
  pdfs_too_large: "PDFs over the per-turn-in PDF cap",
};

export const ACTIVITY_ACTIONS: Record<ActivityFamily, ActivityAction[]> = {
  assignment: [
    {
      action: "assignment.create",
      label: "Created",
      detail: (m) => join(str(m, "title"), str(m, "type")) || "Created assignment",
    },
    {
      action: "assignment.update",
      label: "Edited",
      detail: (m) => join(str(m, "title"), str(m, "status")) || "Edited assignment",
    },
    {
      action: "assignment.duplicate",
      label: "Duplicated",
      detail: (m) => quoted(m, "title", "Duplicated a homework"),
    },
    {
      action: "assignment.due_dates",
      label: "Changed due date",
      detail: (m) => {
        const due = str(m, "due_at");
        return join(str(m, "title"), due ? `due ${new Date(due).toLocaleString()}` : "no due date") ||
          "Changed due date";
      },
    },
    {
      action: "assignment.publish",
      label: "Published",
      detail: (m) => quoted(m, "title", "Published"),
    },
    {
      action: "assignment.unpublish",
      label: "Unpublished",
      detail: (m) => quoted(m, "title", "Unpublished"),
    },
    {
      action: "assignment.reopen_student",
      label: "Reopened for a student",
      detail: (m) => {
        const due = str(m, "due_at");
        return due ? `Personal due date ${new Date(due).toLocaleString()}` : "Reopened for one student";
      },
    },
    {
      action: "assignment.reopen_student_cancel",
      label: "Undid a reopen",
      detail: () => "Back to the class due date for one student",
    },
  ],

  generation: [
    {
      action: "generation.start",
      label: "Started generation",
      detail: (m) => {
        const mode = str(m, "mode");
        if (mode === "upload") return `Uploaded ${plural(num(m, "page_count"), "page")}`;
        const label = mode === "similar" ? "similar question" : "question";
        return `Generated ${plural(num(m, "requested_count"), label)}`;
      },
    },
  ],

  grade: [
    {
      action: "grade.save",
      label: "Saved grade",
      detail: (m) => {
        const sc = num(m, "final_score");
        return sc != null ? `Saved grade · ${sc}` : "Saved grade";
      },
    },
    {
      action: "grade.mark_reviewed",
      label: "Marked reviewed",
      detail: (m) => {
        const sc = num(m, "final_score");
        return sc != null ? `Marked reviewed · ${sc}` : "Marked reviewed";
      },
    },
    {
      action: "grade.graph_item",
      label: "Decided graph item",
      detail: (m) =>
        `Marked graph item ${num(m, "n") ?? "?"} ${m.verdict === "yes" ? "shown" : "missing"}`,
    },
    {
      action: "grade.late_penalty",
      label: "Late penalty",
      detail: (m) => (m.waived ? "Waived the late penalty" : "Restored the late penalty"),
    },
    {
      action: "grade.unmark_reviewed",
      label: "Reopened",
      detail: () => "Reopened for review",
    },
    {
      // "Grade all": AI-grade every never-graded submission now.
      action: "grade.ai_batch",
      label: "Grade all (AI)",
      detail: (m) => `Sent ${plural(num(m, "queued"), "submission")} to AI grading`,
    },
    {
      // "Grade with AI" on one student's submission.
      action: "grade.ai_single",
      label: "Grade with AI",
      detail: () => "Sent one submission to AI grading",
    },
    {
      // Regrade on the review page: the AI grades again against the
      // current rubric and replaces the live grade.
      action: "grade.regrade",
      label: "Regraded with AI",
      detail: () => "Replaced the grade with a fresh AI pass",
    },
    {
      action: "grade.publish",
      label: "Published grades",
      detail: (m) =>
        `Published ${plural(num(m, "published_count"), "grade")}` +
        (m.submission_id ? " (one student)" : m.section_id ? " (one section)" : "") +
        (m.reviewed_only ? " (reviewed only)" : ""),
    },
  ],

  bank_item: [
    {
      action: "bank_item.approve",
      label: "Approved",
      detail: (m) => quoted(m, "title", "Approved item"),
    },
    {
      action: "bank_item.reject",
      label: "Rejected",
      detail: (m) => quoted(m, "title", "Rejected item"),
    },
    {
      action: "bank_item.edit",
      label: "Edited",
      detail: (m) => join(quoted(m, "title", "Edited item"), fields(m)),
    },
    {
      action: "bank_item.retag",
      label: "Retagged",
      // A rename and a re-tag are the same endpoint but read very
      // differently; `renamed_from` is what separates them.
      badgeLabel: (m) => (str(m, "renamed_from") ? "Renamed" : "Retagged"),
      detail: (m) =>
        join(
          str(m, "renamed_from")
            ? `Renamed "${str(m, "renamed_from")}" → "${str(m, "title")}"`
            : quoted(m, "title", "Retagged item"),
          // Appended rather than returned early, so a request that renames
          // AND re-tags doesn't silently drop half of what it recorded.
          str(m, "difficulty") && `difficulty ${str(m, "difficulty")}`,
          m.unit_id != null && "moved unit",
        ),
    },
    {
      action: "bank_item.regenerate",
      label: "Regenerated",
      detail: (m) =>
        join(
          quoted(m, "title", "Regenerated item"),
          str(m, "mode") === "guided" ? "guided revision" : "fresh take",
        ),
    },
    {
      action: "bank_item.workshop_chat",
      label: "Asked the AI",
      detail: (m) => quoted(m, "title", "Asked the AI about"),
    },
    {
      action: "bank_item.workshop_accept",
      label: "Accepted proposal",
      detail: (m) => join(quoted(m, "title", "Accepted AI proposal for"), fields(m)),
    },
    {
      action: "bank_item.workshop_discard",
      label: "Discarded proposal",
      detail: (m) => quoted(m, "title", "Discarded AI proposal for"),
    },
    {
      action: "bank_item.revert",
      label: "Undid edit",
      detail: (m) =>
        join(
          quoted(m, "title", "Undid edit to"),
          // The whole reason this action is logged: Undo restores the
          // pre-edit status too, which the bank shows. Say so on the
          // row, or the item's status and this timeline appear to
          // contradict each other.
          str(m, "restored_status") && `status back to ${str(m, "restored_status")}`,
        ),
    },
    {
      action: "bank_item.delete",
      label: "Deleted",
      detail: (m) =>
        join(
          quoted(m, "title", "Deleted item"),
          str(m, "status") && `was ${str(m, "status")}`,
        ),
    },
  ],

  user: [
    {
      action: "user.role_change",
      label: "Changed role",
      detail: (m) => `${str(m, "old_role") || "?"} → ${str(m, "new_role") || "?"}`,
    },
    {
      action: "user.subscription_change",
      label: "Changed subscription",
      detail: (m) =>
        `${str(m, "old_tier")}/${str(m, "old_status")} → ` +
        `${str(m, "new_tier")}/${str(m, "new_status")}`,
    },
    {
      action: "user.activate",
      label: "Activated",
      detail: (m) => join("Activated", str(m, "email"), str(m, "role")),
    },
    {
      action: "user.deactivate",
      label: "Deactivated",
      detail: (m) => join("Deactivated", str(m, "email"), str(m, "role")),
    },
    {
      action: "user.delete",
      label: "Deleted user",
      detail: (m) => join("Deleted", str(m, "email"), str(m, "role")),
    },
    {
      // A school's student asking to be deleted, and their teacher's
      // decision (api/routes/deletion_requests.py).
      action: "account.deletion_request",
      label: "Asked for account deletion",
      detail: () => "Asked for their account to be deleted",
    },
    {
      action: "account.deletion_approve",
      label: "Approved account deletion",
      detail: (m) => join("Deleted on the student's request", str(m, "email")),
    },
    {
      action: "account.deletion_decline",
      label: "Declined account deletion",
      detail: () => "Declined a student's request to delete their account",
    },
    {
      action: "teacher.school_authorization",
      label: "Confirmed school authorization",
      detail: () => "Confirmed their school authorized them to use Veradic with students",
    },
    {
      // District data requests (api/core/school_data.py).
      action: "school.export",
      label: "Exported school data",
      detail: (m) => (str(m, "student_id") ? "Exported one student's data" : "Exported the school's student data"),
    },
    {
      action: "school.erase",
      label: "Erased school data",
      detail: (m) => join("Erased all data for", str(m, "name")),
    },
  ],
  // Student lifecycle milestones. These are the half of a homework the
  // log used to miss entirely — without them a timeline jumps from
  // "teacher published" to "teacher graded" with the actual work
  // invisible in between. Metadata is ids and counts only (FERPA: this
  // table never holds student content), so the sentences describe the
  // SHAPE of what happened and deep-link for the substance.
  student: [
    {
      action: "submission.create",
      label: "Submitted homework",
      detail: (m) =>
        join(
          `Submitted ${plural(num(m, "file_count"), "file")}`,
          m.is_late ? "late" : undefined,
        ),
    },
    {
      // The upload the platform turned away. Recorded from the handler
      // (bad file, over a cap) and from the request-size middleware —
      // always for a signed-in student; the actor is null only once the
      // account is deleted.
      // Reasons: api/core/submission_rejections.py.
      action: "submission.rejected",
      label: "Upload rejected",
      detail: (m) => {
        const mb = num(m, "request_bytes");
        const size = mb !== undefined ? `${(mb / 1024 / 1024).toFixed(1)} MB` : undefined;
        return join(UPLOAD_REJECTION_REASONS[str(m, "reason")] ?? "Upload rejected", size);
      },
    },
    {
      action: "submission.confirm_extraction",
      label: "Confirmed reading",
      detail: (m) => {
        const n = num(m, "corrections_count");
        return n
          ? `Confirmed the reading after ${plural(n, "correction")}`
          : "Confirmed the reading as-is";
      },
    },
    {
      action: "submission.flag_extraction",
      label: "Flagged reading",
      detail: () => "Said the reader got something wrong — sent for manual grading",
    },
    {
      action: "submission.retake",
      label: "Retook photos",
      detail: (m) =>
        join(
          `Replaced ${plural(num(m, "previous_file_count"), "file")} with ${plural(num(m, "file_count"), "file")} for a fresh reading`,
          m.is_late ? "late" : undefined,
        ),
    },
    {
      action: "submission.resubmit",
      label: "Turned in again",
      detail: (m) =>
        join(
          `${plural(num(m, "file_count"), "file")} after a reopen — the earlier turn-in kept`,
          m.is_late ? "late" : undefined,
        ),
    },
    {
      action: "practice.next_variation",
      label: "Served practice",
      detail: (m) =>
        str(m, "mode") === "learn"
          ? "Served a Learn variation"
          : "Served a practice variation",
    },
    {
      // The practice funnel: open → start → finish. Open is logged from
      // the set's detail read (once per 30-minute visit); start and
      // finish once per run. Counts only, never answers.
      action: "practice.open",
      label: "Opened practice",
      detail: () => "Opened a practice set",
    },
    {
      action: "practice.start",
      label: "Started practice",
      detail: (m) =>
        join(
          str(m, "mode") === "learn" ? "Started a Learn run" : "Started a practice run",
          plural(num(m, "problem_count"), "problem"),
        ),
    },
    {
      action: "practice.finish",
      label: "Finished practice",
      detail: (m) =>
        join(
          str(m, "mode") === "learn" ? "Finished a Learn run" : "Finished a practice run",
          plural(num(m, "problem_count"), "problem"),
        ),
    },
    {
      action: "practice.learn_start",
      label: "Started Learn",
      detail: () => "Pivoted a practised problem into a Learn walkthrough",
    },
    {
      action: "consumption.complete",
      label: "Finished problem",
      detail: (m) => join("Finished a problem", str(m, "context")),
    },
    {
      action: "consumption.flag",
      // The one endpoint toggles both ways, so the badge has to read
      // from the row or an un-flag renders as "Flagged".
      label: "Flagged problem",
      badgeLabel: (m) => (m.flagged ? "Flagged problem" : "Un-flagged problem"),
      detail: (m) =>
        m.flagged
          ? "Flagged a problem to revisit"
          : "Removed a flag from a problem",
    },
    {
      action: "tutor.step_chat",
      label: "Asked about a step",
      detail: (m) =>
        join(
          `Asked about step ${(num(m, "step_index") ?? 0) + 1}`,
          turn(num(m, "turn_index")),
        ),
    },
    {
      action: "tutor.problem_chat",
      label: "Asked about a problem",
      detail: (m) => join("Asked about the whole problem", turn(num(m, "turn_index"))),
    },
  ],
};

const BY_ACTION: Map<string, ActivityAction> = new Map(
  Object.values(ACTIVITY_ACTIONS)
    .flat()
    .map((a) => [a.action, a]),
);

export function actionLabel(action: string, metadata?: Meta | null): string {
  const entry = BY_ACTION.get(action);
  if (!entry) return action;
  return (metadata && entry.badgeLabel?.(metadata)) || entry.label;
}

/**
 * The Details sentence for one row.
 *
 * An action with no registry entry falls back to its raw metadata keys
 * rather than an em-dash. Losing the sentence when the backend adds an
 * action is tolerable; silently showing "—" over real data is what let
 * five actions look empty for months.
 */
export function activityDetail(action: string, metadata: Meta | null): string {
  if (!metadata) return "—";
  const entry = BY_ACTION.get(action);
  if (entry) return entry.detail(metadata) || "—";
  const raw = Object.entries(metadata)
    .filter(([, v]) => v != null && v !== "")
    .map(([k, v]) => `${k}: ${String(v)}`)
    .join(" · ");
  return raw || "—";
}

export function actionFamily(action: string): string {
  return action.split(".")[0];
}
