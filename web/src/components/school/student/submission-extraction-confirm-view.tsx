"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  ApiError,
  schoolStudent,
  type IntegrityExtraction,
  type IntegrityExtractionFinalAnswer,
  type IntegrityExtractionStep,
  type SubmissionFile,
} from "@/lib/api";
import { MathText } from "@/components/shared/math-text";
import {
  AlertTriangleIcon,
  CheckIcon,
  ChevronRightIcon,
  FileTextIcon,
  PencilIcon,
  XIcon,
} from "@/components/ui/icons";
import { onPhotoError } from "@/lib/submission-photos";
import { Modal } from "@/components/ui/modal";
import { useDeviceType } from "./use-device-type";
import {
  firstAnswerPreview,
  FLAG_NOTE_MAX,
  FLAG_NOTE_STARTERS,
  flagNoteReady,
  hasEditableLines,
  withStarter,
} from "./extraction-flag";

interface Props {
  submissionId: string;
  /** Every file the student submitted, in upload order. Rendered as
   *  a persistent strip so the student can visually match each
   *  problem against its source page (the model handles cross-page
   *  stitching natively when files are sent in order — we don't ask
   *  it to tag a `source_page`, the strip handles that). */
  submittedFiles: SubmissionFile[];
  extraction: IntegrityExtraction;
  /** The homework's understanding-check toggle. Off, confirming leads
   *  straight to the submitted view, so the "Next: a quick chat" panel
   *  would promise a step that never comes. */
  integrityCheckEnabled: boolean;
  /** Student confirmed the reader got it right (with optional edits
   *  applied). Parent transitions to the chat / submitted view. */
  onContinue: () => void;
  /** Student said the whole reading is wrong ("The whole reading is wrong").
   *  We fire the flag endpoint here and hand control back to the
   *  parent, which transitions onward — the flag is a signal for the
   *  teacher, not a gate. `detailsDropped` is true when the student
   *  sent a note or edits the server did not store (it was already
   *  flagged, or had moved on), so the terminal doesn't claim they
   *  went along. */
  onFlagged: (result: { detailsDropped: boolean }) => void;
}

/**
 * Post-extraction confirm screen. Renders the FULL submission's
 * extraction (all steps + per-problem final answers) grouped by
 * problem_position, side-by-side with the submitted photo.
 *
 * The student can fix individual OCR misreads by tapping a step or
 * final answer; their edits are sent with the confirm POST and the
 * server overlays them on top of the stored Vision read before AI
 * grading runs. The original Vision extraction stays on the
 * submission row for the teacher review view to surface as evidence.
 */

// Soft time budget matches the chat header. Mobile typing is ~2x
// slower, so mobile students see a longer expectation.
const BUDGET_COPY: Record<"desktop" | "mobile", string> = {
  desktop: "Takes about 3 minutes.",
  mobile: "Takes about 5 minutes.",
};

type ProblemGroup = {
  /** Null = unattributed scratchwork / cross-problem setup.
   *  Unattributed steps cannot be edited — there's no
   *  problem_position to key the edit by. They render read-only. */
  position: number | null;
  steps: IntegrityExtractionStep[];
  /** Every final answer Vision attributed to this problem. The
   *  schema doesn't enforce uniqueness on problem_position, so two
   *  entries can share a position — we render all of them rather
   *  than silently keeping the last. */
  finalAnswers: IntegrityExtractionFinalAnswer[];
};

/** Bucket extraction steps by problem_position + attach each
 *  problem's final answer(s). Unattributed steps (position=null) land
 *  in their own "Other work" group rendered last. */
function groupByProblem(extraction: IntegrityExtraction): ProblemGroup[] {
  // Use a Map keyed by "number|null" so we can preserve insertion
  // order for same-position steps AND still split out unattributed
  // steps into their own bucket.
  const map = new Map<number | "null", ProblemGroup>();
  for (const step of extraction.steps) {
    const key = step.problem_position ?? "null";
    if (!map.has(key)) {
      map.set(key, {
        position: step.problem_position,
        steps: [],
        finalAnswers: [],
      });
    }
    map.get(key)!.steps.push(step);
  }
  for (const fa of extraction.final_answers) {
    // Coerce null with the same "null" sentinel the steps loop uses,
    // so a final_answer with null position dedupes into the same
    // "Other work" bucket. Previously the steps loop used "null"
    // (string) and this loop used null (the value) — different Map
    // keys, so two ProblemGroup entries with position=null landed in
    // the output. The render then collided on key={g.position ?? "other"}.
    const key = fa.problem_position ?? "null";
    if (!map.has(key)) {
      // Problem had a final answer but no tagged steps — still worth
      // surfacing so the student sees the answer we read for that
      // problem.
      map.set(key, {
        position: fa.problem_position,
        steps: [],
        finalAnswers: [fa],
      });
    } else {
      map.get(key)!.finalAnswers.push(fa);
    }
  }
  return Array.from(map.values()).sort((a, b) => {
    // Unattributed ("Other work") always renders last.
    if (a.position === null) return 1;
    if (b.position === null) return -1;
    return a.position - b.position;
  });
}

function stepKey(position: number, stepNum: number): string {
  return `${position}:${stepNum}`;
}

function finalKey(position: number): string {
  return `${position}:final`;
}

/** What the student sees for an unedited step: rendered LaTeX block
 *  when present, else the plain-English fallback. Mirrors the read-
 *  only display so an edited row reverts to identical typography
 *  after a "View original" expand. */
function ReadOnlyStepText({ step }: { step: IntegrityExtractionStep }) {
  if (step.latex) {
    return (
      <div className="text-text-primary">
        <MathText text={`$$${step.latex}$$`} />
      </div>
    );
  }
  return (
    <span className="font-medium text-text-primary">{step.plain_english}</span>
  );
}

function ReadOnlyFinalAnswerText({
  fa,
}: {
  fa: IntegrityExtractionFinalAnswer;
}) {
  const latex = fa.answer_latex?.trim() ?? "";
  const plain = fa.answer_plain?.trim() ?? "";
  if (latex) {
    return <MathText text={`$$${latex}$$`} />;
  }
  return <span>{plain}</span>;
}

/** Inline editor shell shared by step + final-answer rows. The
 *  caller chooses what the read-only display looks like; this owns
 *  edit-mode state, the textarea, Save/Cancel buttons, and the
 *  edited / view-original disclosure. */
function EditableRow({
  editKey,
  originalText,
  editedText,
  readOnlyDisplay,
  originalDisplay,
  onSaveEdit,
  onClearEdit,
  ariaLabel,
  registerPendingCommit,
  highlight,
}: {
  editKey: string;
  /** Plain-text fallback used to seed the textarea. Vision returns
   *  empty plain_english for steps that arrived as pure LaTeX —
   *  fall back to the latex source so the student can edit it as
   *  text instead of starting from a blank field. */
  originalText: string;
  /** Saved edit, if any. When set, the row is "edited"; the
   *  read-only display shows this text and the original is hidden
   *  behind a disclosure. */
  editedText: string | null;
  /** What the row shows when not in edit mode. Caller passes the
   *  rendered LaTeX block / plain-text span so this component
   *  doesn't have to know about the underlying schema. */
  readOnlyDisplay: React.ReactNode;
  /** What the "View what we originally read" disclosure expands to —
   *  caller passes the *original* rendered display so the student
   *  sees what was on the page before they corrected it. Only
   *  consumed when edited. */
  originalDisplay: React.ReactNode;
  onSaveEdit: (key: string, text: string) => void;
  onClearEdit: (key: string) => void;
  ariaLabel: string;
  /** Parent passes a setter that captures "the function I should call
   *  if the student navigates away with the editor open". We register
   *  our `commit` while editing and clear it on cancel/commit. The
   *  parent invokes it from goTo / handleContinue so an in-flight
   *  draft survives pagination instead of being silently dropped. */
  registerPendingCommit: (fn: (() => void) | null) => void;
  /** Fix mode: the student said only a few lines are wrong, so every
   *  pencil is filled in to show where to tap. */
  highlight: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
  const [draft, setDraft] = useState("");

  const isEdited = editedText !== null;

  function startEdit() {
    setDraft(editedText ?? originalText);
    setEditing(true);
  }
  function cancelEdit() {
    setEditing(false);
    setDraft("");
    registerPendingCommit(null);
  }
  function commit() {
    const trimmed = draft.trim();
    setEditing(false);
    setDraft("");
    registerPendingCommit(null);
    if (!trimmed) {
      // Empty save: on an already-edited row this is the student's
      // "wipe my edit" gesture — drop it so the original Vision read
      // stands again. On a never-edited row it's a no-op (we don't
      // surface deletion of original Vision rows here; a reading that
      // wrong is what "Something looks wrong" → "The whole reading is wrong" is for).
      if (isEdited) onClearEdit(editKey);
      return;
    }
    if (trimmed === originalText.trim()) {
      // Edited back to the original — clear the edit so we don't
      // ship a no-op overlay.
      onClearEdit(editKey);
      return;
    }
    onSaveEdit(editKey, trimmed);
  }

  // Re-register `commit` with the parent so its snapshot closes over
  // the latest `draft`. The parent invokes it from goTo /
  // handleContinue so an in-flight edit survives navigation.
  // Unmount-while-editing (pagination remounts the active section)
  // also flushes the draft via the cleanup branch.
  const commitRef = useRef(commit);
  const editingRef = useRef(editing);
  useEffect(() => {
    commitRef.current = commit;
    editingRef.current = editing;
  });
  useEffect(() => {
    if (editing) registerPendingCommit(() => commitRef.current());
    else registerPendingCommit(null);
  }, [editing, registerPendingCommit]);
  useEffect(() => {
    return () => {
      if (editingRef.current) commitRef.current();
    };
  }, []);

  if (editing) {
    return (
      <div className="space-y-2">
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-label={`Edit ${ariaLabel}`}
          maxLength={2000}
          className="block w-full min-h-[44px] rounded-[--radius-sm] border border-border bg-surface px-2 py-1.5 text-sm text-text-primary focus:border-primary focus:outline-none"
          rows={2}
          autoFocus
        />
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={commit}
            className="min-h-[44px] rounded-[--radius-sm] bg-primary px-3 text-xs font-bold text-white hover:bg-primary/90 sm:min-h-[32px]"
          >
            Save
          </button>
          <button
            type="button"
            onClick={cancelEdit}
            className="min-h-[44px] rounded-[--radius-sm] border border-border px-3 text-xs font-medium text-text-secondary hover:border-text-muted sm:min-h-[32px]"
          >
            Cancel
          </button>
        </div>
      </div>
    );
  }

  return (
    <div>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">{readOnlyDisplay}</div>
        <button
          type="button"
          onClick={startEdit}
          aria-label={`Edit ${ariaLabel}`}
          title="Looks wrong? Tap to fix."
          className={`shrink-0 inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[--radius-sm] border transition-colors sm:min-h-[32px] sm:min-w-[32px] ${
            highlight
              ? "border-primary bg-primary-bg text-primary hover:bg-primary hover:text-white motion-safe:animate-[fix-pencil-pulse_1.1s_ease-out_2]"
              : "border-border-light text-text-muted hover:border-primary hover:text-primary"
          }`}
        >
          <PencilIcon className="h-4 w-4" />
        </button>
      </div>
      {isEdited && (
        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-1 rounded-full bg-primary-bg px-2 py-0.5 font-semibold text-primary">
            <PencilIcon className="h-3 w-3" /> Edited
          </span>
          <button
            type="button"
            onClick={() => setShowOriginal((v) => !v)}
            aria-expanded={showOriginal}
            className="text-text-muted underline-offset-2 hover:text-text-secondary hover:underline"
          >
            {showOriginal ? "Hide original" : "View what we originally read"}
          </button>
          <button
            type="button"
            onClick={() => onClearEdit(editKey)}
            className="text-text-muted underline-offset-2 hover:text-text-secondary hover:underline"
          >
            Undo edit
          </button>
        </div>
      )}
      {isEdited && showOriginal && (
        <div className="mt-1.5 rounded-[--radius-sm] border border-border-light bg-bg-subtle/40 px-2 py-1.5 text-xs text-text-secondary">
          <div className="text-[10px] font-bold uppercase tracking-wider text-text-muted">
            We originally read
          </div>
          <div className="mt-0.5">{originalDisplay}</div>
        </div>
      )}
    </div>
  );
}

export function SubmissionExtractionConfirmView({
  submissionId,
  submittedFiles,
  extraction,
  integrityCheckEnabled,
  onContinue,
  onFlagged,
}: Props) {
  // Two mutually-exclusive terminal actions on the confirm screen:
  //   Continue → server stamps extraction_confirmed_at, applies any
  //              `edits` overlay, spawns integrity + AI grading.
  //   Flag     → server stamps extraction_flagged_at, submission goes
  //              to the teacher for manual grading. No AI calls run.
  //              The student's optional note and any edits they made
  //              ride along so the teacher sees where the misread is.
  //
  // "Something looks wrong" doesn't flag straight away: it first asks
  // which problem looks wrong, and picking one drops the student onto
  // that problem's lines to fix. Most misreads are a line or two (prod:
  // 25 flags with zero edits, 36 confirms with edits) — the incident
  // behind this step was one ambiguous digit, sent to the teacher whole
  // because "Most of it is wrong?" was one tap away and fixing it wasn't
  // pointed at. Each tile shows the answer we read, so the misread is
  // spotted without paging through. "The whole reading is wrong" stays a
  // real path — to the note step, which now needs a note, then flags.
  const [flagStep, setFlagStep] = useState<"which" | "note" | null>(null);
  const [fixMode, setFixMode] = useState(false);
  // The problem the student picked as wrong; names it in the fix hint.
  const [fixTarget, setFixTarget] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const flagTitleId = useId();
  const problemsRef = useRef<HTMLDivElement>(null);
  // Switching steps unmounts the button that had focus; land it on the
  // new step's heading so keyboard and screen-reader users aren't
  // dropped onto <body> (and a phone keyboard doesn't pop for an
  // optional note). Opening is handled by Modal's own initial focus.
  const stepHeadingRef = useRef<HTMLHeadingElement>(null);
  const prevFlagStep = useRef<typeof flagStep>(null);
  useEffect(() => {
    if (prevFlagStep.current !== null && flagStep !== null) {
      stepHeadingRef.current?.focus();
    }
    prevFlagStep.current = flagStep;
  }, [flagStep]);
  const canFixLines = useMemo(() => hasEditableLines(extraction), [extraction]);
  const noteReady = flagNoteReady(note);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Sparse map of student corrections keyed by step / final-answer
  // identity. POSTed alongside the confirm call.
  //
  // Mirrored to a ref so a final-keystroke flush from `commitPending()`
  // — which lands inside the same handleContinue tick — can be POSTed
  // in this same call. React state updates are batched; reading
  // `edits` after a setEdits(...) would still see the pre-flush value
  // and silently drop the student's last edit.
  const [edits, setEdits] = useState<Record<string, string>>({});
  const editsRef = useRef<Record<string, string>>({});
  const editCount = Object.keys(edits).length;
  const device = useDeviceType();
  const groups = useMemo(() => groupByProblem(extraction), [extraction]);
  // Free navigation between problems — every group the student has
  // landed on gets a ✓. Forced walk-through felt condescending in
  // testing; the pagination still nudges them through naturally.
  const [activeIndex, setActiveIndex] = useState(0);
  const [visited, setVisited] = useState<Set<number>>(() => new Set([0]));
  const [zoomedFile, setZoomedFile] = useState<SubmissionFile | null>(null);
  const panelId = useId();
  // EditableRow registers a "commit my draft" callback here while
  // edit mode is open. We invoke it on navigation so the student
  // never loses an in-flight correction by clicking next/prev/dot or
  // "Looks good →". The active section remounts on activeIndex
  // change (key={activeGroup.position}), so without this the local
  // textarea state would be discarded silently.
  const pendingCommitRef = useRef<(() => void) | null>(null);
  const commitPending = () => {
    const fn = pendingCommitRef.current;
    pendingCommitRef.current = null;
    fn?.();
  };
  const totalProblems = groups.length;
  const isLast = activeIndex >= totalProblems - 1;
  const goTo = (i: number) => {
    if (i < 0 || i >= totalProblems) return;
    commitPending();
    setActiveIndex(i);
    setVisited((prev) =>
      prev.has(i) ? prev : new Set(prev).add(i),
    );
  };
  // Empty-page banner: extraction returned fewer attributable problems
  // than files uploaded. Doesn't block confirm — just informs.
  // When zero problems were attributed, every uploaded page is "blank"
  // from the extractor's perspective; surface that honestly instead
  // of subtracting a phantom "1 group" floor.
  const attributedProblems = groups.filter((g) => g.position !== null).length;
  const blankPageCount =
    attributedProblems === 0
      ? submittedFiles.length
      : Math.max(0, submittedFiles.length - attributedProblems);

  function saveEdit(key: string, text: string) {
    editsRef.current = { ...editsRef.current, [key]: text };
    setEdits(editsRef.current);
  }

  function clearEdit(key: string) {
    if (!(key in editsRef.current)) return;
    const next = { ...editsRef.current };
    delete next[key];
    editsRef.current = next;
    setEdits(next);
  }

  // Set once a confirm with edits came back 409 and the student was told.
  const conflictShownRef = useRef(false);

  async function handleContinue() {
    // Flush any open editor draft so the last keystrokes ride along
    // on this confirm. commit() updates editsRef synchronously even
    // though setEdits is batched, so we POST editsRef.current rather
    // than the stale `edits` snapshot.
    commitPending();
    setSubmitting(true);
    setError(null);
    try {
      await schoolStudent.confirmExtraction(submissionId, editsRef.current);
      onContinue();
    } catch (e) {
      // 409 means server state moved (someone else flagged in another
      // tab, or the window raced past our local view) — the student's
      // edits will NOT have been persisted by this request.
      //
      // When the student had no edits, silently routing forward is
      // the right recovery: nothing was lost. When edits were in
      // flight, surface a clear message so the student knows their
      // corrections didn't apply, then keep them on the screen so
      // they can re-confirm (the second call hits already_confirmed
      // and routes them naturally).
      //
      // A second 409 routes forward too: the reading can be closed for
      // good (the teacher had the AI grade it), so re-confirming would
      // only fail again — the re-fetch lands them on the right screen.
      if (e instanceof ApiError && e.status === 409) {
        if (Object.keys(editsRef.current).length === 0 || conflictShownRef.current) {
          onContinue();
          return;
        }
        conflictShownRef.current = true;
        // The server says why when it can (e.g. the teacher already had
        // the AI grade it, which closes the reading for good).
        const detail = typeof e.body?.detail === "string" ? e.body.detail : null;
        setError(
          detail
            ? `${detail} Your edits weren't applied. Tap Confirm to continue.`
            : "This submission already moved on, so your edits weren't applied — your teacher will see what we originally read. Tap Confirm to continue.",
        );
        setSubmitting(false);
        return;
      }
      setError("Couldn't confirm. Try again.");
      setSubmitting(false);
    }
  }

  function openFlagStep() {
    // Bank an open editor's draft first, so it counts toward the
    // "your fixes go too" line and is sent with the flag.
    commitPending();
    setError(null);
    setFlagStep(canFixLines ? "which" : "note");
  }

  function startFixing(index: number) {
    setFlagStep(null);
    setFixMode(true);
    setFixTarget(groups[index]?.position ?? null);
    setError(null);
    goTo(index);
    // The flag button sits below the problems; bring the lines (and
    // the hint above them) back into view.
    problemsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function handleFlag() {
    if (!noteReady) return;
    setSubmitting(true);
    setError(null);
    // Whether this request carried anything for the teacher. If the
    // server didn't store it (already flagged, or the state moved on),
    // the terminal must not claim it went along.
    const sentDetails = !!note.trim() || Object.keys(editsRef.current).length > 0;
    try {
      const res = await schoolStudent.flagExtractionSubmission(submissionId, {
        note,
        edits: editsRef.current,
      });
      setFlagStep(null);
      onFlagged({ detailsDropped: sentDetails && !!res.already_flagged });
    } catch (e) {
      // 409 = server already past the confirm/flag decision (student
      // confirmed in another tab, or the submission was already
      // flagged). Exit to the terminal and let the parent re-route
      // rather than looping on "Try again". Nothing from this request
      // was stored.
      if (e instanceof ApiError && e.status === 409) {
        setFlagStep(null);
        onFlagged({ detailsDropped: sentDetails });
        return;
      }
      setSubmitting(false);
      setError("Couldn't send it to your teacher. Try again.");
    }
  }

  const activeGroup = groups[activeIndex];

  return (
    <div className="mx-auto max-w-6xl px-4 py-8">
      <p className="eyebrow text-primary/80">Check the reading</p>
      <h1 className="mt-1.5 font-serif text-[2rem] leading-tight text-text-primary">
        Does this match what you wrote?
      </h1>
      <p className="mt-2 max-w-2xl text-sm leading-relaxed text-text-secondary">
        Here&apos;s what we read from your photos. Walk through each problem and
        tap the{" "}
        <PencilIcon className="inline h-3.5 w-3.5 align-text-bottom text-text-muted" />{" "}
        on any line to fix a misread — your teacher grades exactly what you
        confirm here. Your pages stay on the side so you can match each problem
        to the right one.
      </p>

      {blankPageCount > 0 && (
        <div className="mt-4 flex items-start gap-2.5 rounded-[--radius-sm] border border-warning/25 bg-warning-bg/60 p-3 text-sm text-warning-dark">
          <AlertTriangleIcon className="mt-0.5 h-4 w-4 shrink-0 text-warning" strokeWidth={2} />
          <span>
            We couldn&apos;t read problems on{" "}
            {blankPageCount === 1
              ? "1 of your pages"
              : `${blankPageCount} of your pages`}
            . Make sure each photo is clear and your work is visible.
          </span>
        </div>
      )}

      {totalProblems === 0 ? (
        <p className="mt-6 italic text-sm text-text-muted">
          No legible work was read from your photos. Tap &ldquo;Something
          looks wrong&rdquo; so your teacher knows, or continue if this
          looks right.
        </p>
      ) : (
        <div
          ref={problemsRef}
          // minmax(0, …), not the implicit auto track: a grid item's
          // minimum width is its content's, and the horizontal page strip's
          // content is every thumbnail side by side. With a few pages the
          // column grew past a phone's width and pushed every line's
          // pencil and the Next button off-screen — the student could see
          // the misread but not reach the control to fix it.
          className="mt-6 grid scroll-mt-4 grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-[180px_minmax(0,1fr)]"
        >
          {/* Persistent file strip — vertical on desktop, horizontal
              scroll on mobile. Every page stays visible so the student
              can match the active problem to its source page. */}
          <FileStrip
            files={submittedFiles}
            onZoom={setZoomedFile}
          />

          <div>
            {fixMode && (
              <div
                role="status"
                className="mb-3 flex items-start gap-2.5 rounded-[--radius-sm] border border-primary/30 bg-primary-bg/60 px-3 py-2.5"
              >
                <span
                  aria-hidden
                  className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary text-white"
                >
                  <PencilIcon className="h-3.5 w-3.5" />
                </span>
                <p className="text-sm leading-relaxed text-text-primary">
                  <span className="font-semibold">
                    {fixTarget !== null && activeGroup?.position === fixTarget
                      ? `Tap the line on Problem ${fixTarget} that's wrong, fix it, then confirm.`
                      : "Tap a line to fix it, then confirm."}
                  </span>
                  {totalProblems > 1 && (
                    <span className="text-text-secondary">
                      {" "}Anything else off? Use Next to check.
                    </span>
                  )}
                </p>
              </div>
            )}
            <ProblemPagination
              total={totalProblems}
              active={activeIndex}
              visited={visited}
              panelId={panelId}
              onSelect={goTo}
            />

            {activeGroup && (
              <section
                key={activeGroup.position ?? "other"}
                id={panelId}
                role="tabpanel"
                aria-labelledby={`${panelId}-tab-${activeIndex}`}
                tabIndex={0}
                className="mt-3 rounded-[--radius-md] border border-border-light bg-background p-3 focus:outline-none"
              >
                <h2 className="text-sm font-bold text-text-primary">
                  {activeGroup.position !== null
                    ? `Problem ${activeGroup.position}`
                    : "Other work"}
                </h2>
                <ProblemBlock
                  group={activeGroup}
                  edits={edits}
                  onSaveEdit={saveEdit}
                  onClearEdit={clearEdit}
                  registerPendingCommit={(fn) => {
                    pendingCommitRef.current = fn;
                  }}
                  highlight={fixMode}
                />
              </section>
            )}

            <div className="mt-4 flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => goTo(activeIndex - 1)}
                disabled={activeIndex === 0 || submitting}
                className="inline-flex min-h-[44px] items-center gap-1 rounded-[--radius-sm] border border-border px-3 text-sm text-text-secondary transition-colors hover:border-primary hover:text-text-primary disabled:opacity-30"
              >
                <ChevronRightIcon className="h-4 w-4 rotate-180" /> Previous
              </button>
              <span className="text-xs font-medium text-text-muted">
                Problem {activeIndex + 1} of {totalProblems}
              </span>
              <button
                type="button"
                onClick={() => goTo(activeIndex + 1)}
                disabled={isLast || submitting}
                className="inline-flex min-h-[44px] items-center gap-1 rounded-[--radius-sm] border border-border px-3 text-sm text-text-secondary transition-colors hover:border-primary hover:text-text-primary disabled:opacity-30"
              >
                Next <ChevronRightIcon className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
      )}

      {zoomedFile && (
        <FileZoomModal
          file={zoomedFile}
          onClose={() => setZoomedFile(null)}
        />
      )}

      <Modal
        open={flagStep !== null}
        onClose={() => !submitting && setFlagStep(null)}
        dismissible={!submitting}
        labelledById={flagTitleId}
        className="w-full max-w-md bg-surface p-5 sm:p-6"
      >
        {flagStep === "which" ? (
          <div>
            <h2
              id={flagTitleId}
              ref={stepHeadingRef}
              tabIndex={-1}
              className="font-serif text-2xl leading-tight text-text-primary focus:outline-none"
            >
              Which problem looks wrong?
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-text-secondary">
              Tap it and fix the line yourself. Under each number is the
              answer we read.
            </p>
            {/* One decision: which problem. Fixing it here is the path we
                steer toward, so the tiles are the step. The whole-reading
                flag stays a real, always-visible button below — a student
                whose work truly was misread must find it — just quieter. */}
            <ul
              aria-label="Problems"
              className="mt-5 grid max-h-[46vh] grid-cols-3 gap-2 overflow-y-auto p-0.5 sm:grid-cols-4"
            >
              {groups.map((g, i) => {
                if (g.position === null) return null;
                const answer = firstAnswerPreview(g.finalAnswers);
                if (g.steps.length === 0 && answer === null) return null;
                return (
                  <li key={g.position}>
                    <button
                      type="button"
                      onClick={() => startFixing(i)}
                      aria-label={
                        answer
                          ? `Problem ${g.position}, we read ${answer}. Fix it.`
                          : `Problem ${g.position}. Fix it.`
                      }
                      className="flex min-h-[72px] w-full flex-col items-center justify-center gap-1 rounded-[--radius-md] border border-border bg-surface px-1.5 py-2 transition-colors hover:border-primary hover:bg-primary-bg focus:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 active:bg-primary-bg"
                    >
                      <span className="font-serif text-2xl leading-none text-text-primary">
                        {g.position}
                      </span>
                      <span
                        className={`block max-w-full truncate text-xs tabular-nums ${
                          answer ? "text-text-secondary" : "italic text-text-muted"
                        }`}
                      >
                        {answer ?? "no answer"}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
            <div className="mt-4 flex flex-col items-center">
              <button
                type="button"
                onClick={() => setFlagStep("note")}
                className="inline-flex min-h-[44px] items-center rounded-[--radius-sm] px-3 text-sm font-semibold text-text-secondary underline decoration-border underline-offset-[3px] transition-colors hover:text-text-primary hover:decoration-text-muted focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                The whole reading is wrong
              </button>
              <button
                type="button"
                onClick={() => setFlagStep(null)}
                className="min-h-[44px] rounded-[--radius-sm] px-3 text-xs font-medium text-text-muted transition-colors hover:text-text-secondary focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                Never mind
              </button>
            </div>
          </div>
        ) : flagStep === "note" ? (
          <div>
            <h2
              id={flagTitleId}
              ref={stepHeadingRef}
              tabIndex={-1}
              className="font-serif text-2xl leading-tight text-text-primary focus:outline-none"
            >
              What&rsquo;s wrong with the reading?
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-text-secondary">
              Your teacher will grade this homework from your photos instead,
              so tell them where to look.
            </p>
            {/* One-tap starters: a kid on a phone shouldn't have to type
                from nothing, and each is a real pointer for the teacher. */}
            <div className="mt-4 flex flex-wrap gap-1.5">
              {FLAG_NOTE_STARTERS.map((starter) => (
                <button
                  key={starter}
                  type="button"
                  onClick={() => setNote((n) => withStarter(n, starter))}
                  className="min-h-[36px] rounded-full border border-border bg-surface px-3 text-xs font-medium text-text-secondary transition-colors hover:border-primary hover:text-primary focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                >
                  {starter}
                </button>
              ))}
            </div>
            <label htmlFor={`${flagTitleId}-note`} className="sr-only">
              What&rsquo;s wrong with the reading?
            </label>
            <textarea
              id={`${flagTitleId}-note`}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={FLAG_NOTE_MAX}
              rows={3}
              aria-required
              placeholder="Or say it in your own words, like: it read my 7s as 1s"
              className="mt-2 block w-full rounded-[--radius-sm] border border-border bg-surface px-3 py-2 text-sm text-text-primary placeholder:text-text-muted focus:border-primary focus:outline-none"
            />
            <div className="mt-1 flex items-start justify-between gap-3 text-xs text-text-muted">
              <span>
                {editCount > 0
                  ? `The ${editCount === 1 ? "line" : `${editCount} lines`} you fixed will go too.`
                  : "Your teacher sees this with your photos."}
              </span>
              {note.length > FLAG_NOTE_MAX - 100 && (
                <span className="shrink-0 tabular-nums">
                  {note.length}/{FLAG_NOTE_MAX}
                </span>
              )}
            </div>
            {error && <p className="mt-3 text-sm text-error">{error}</p>}
            <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                onClick={() => (canFixLines ? setFlagStep("which") : setFlagStep(null))}
                disabled={submitting}
                className="min-h-[44px] rounded-[--radius-sm] border border-border px-4 text-sm font-medium text-text-secondary hover:border-text-muted disabled:opacity-50"
              >
                Back
              </button>
              <button
                type="button"
                onClick={handleFlag}
                disabled={submitting || !noteReady}
                className="min-h-[44px] rounded-[--radius-sm] bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:opacity-50"
              >
                {submitting ? "Sending…" : "Send to my teacher"}
              </button>
            </div>
          </div>
        ) : null}
      </Modal>

      {/* "What's next" panel sits right above the buttons so the
          student reads it the moment before they choose. Only when the
          check is on — otherwise confirming is the last step. */}
      {integrityCheckEnabled && (
      <div className="mt-8 rounded-[--radius-md] border border-primary/30 bg-primary-bg/40 px-4 py-3.5">
        <p className="text-sm font-semibold text-text-primary">
          Next: a quick chat about your work
        </p>
        <p className="mt-1 text-sm text-text-secondary">
          {BUDGET_COPY[device]}{" "}Stay in this window and answer in your
          own words — you don&rsquo;t need to look anything up.
        </p>
        {/* The reason to go through with it. This is where students
            drop off in prod (25 of 96 submissions never confirmed), so
            the "your teacher reads it" line lives here too, not only
            inside the chat they haven't reached yet. It never says the
            chat changes the grade: it doesn't. */}
        <p className="mt-2 text-sm font-semibold text-primary-dark">
          Your teacher reads it alongside your work — it&rsquo;s the best
          way to show them what you understand.
        </p>
      </div>
      )}

      {editCount > 0 && (
        <p className="mt-4 text-xs text-text-secondary">
          You edited {editCount} {editCount === 1 ? "row" : "rows"}.
          Your teacher will grade your edited work and can still see
          what we originally read.
        </p>
      )}
      {error && <p className="mt-4 text-sm text-error">{error}</p>}

      <div className="mt-6 flex flex-col items-center gap-3 sm:flex-row sm:justify-end">
        <button
          type="button"
          onClick={openFlagStep}
          disabled={submitting}
          className="min-h-[44px] w-full rounded-[--radius-sm] border border-border px-4 py-3 text-sm font-medium text-text-secondary hover:border-warning hover:text-warning-dark disabled:opacity-50 sm:w-auto sm:py-2"
        >
          Something looks wrong
        </button>
        {/* "Looks good →" advances on non-final problems, terminates
            on the last. Always enabled — the pagination already nudges
            students through; forcing every problem to be visited
            before Confirm felt condescending in review. */}
        {!isLast && totalProblems > 0 ? (
          <button
            type="button"
            onClick={() => goTo(activeIndex + 1)}
            disabled={submitting}
            className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-[--radius-sm] bg-primary px-5 py-3 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:opacity-50 sm:w-auto sm:py-2"
          >
            Looks good <ChevronRightIcon className="h-4 w-4" strokeWidth={2.5} />
          </button>
        ) : (
          <button
            type="button"
            onClick={handleContinue}
            disabled={submitting}
            className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-[--radius-sm] bg-primary px-5 py-3 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:opacity-50 sm:w-auto sm:py-2"
          >
            {submitting ? (
              "Saving…"
            ) : (
              <>
                <CheckIcon className="h-4 w-4" strokeWidth={2.75} /> Confirm — this is my work
              </>
            )}
          </button>
        )}
      </div>
    </div>
  );
}

/** Persistent file panel — sticky vertical strip on desktop, horizontal
 *  scroll on mobile. Each thumbnail opens a zoom modal so the student
 *  can pinch / read fine print without leaving the confirm screen. */
function FileStrip({
  files,
  onZoom,
}: {
  files: SubmissionFile[];
  onZoom: (f: SubmissionFile) => void;
}) {
  return (
    <div className="md:sticky md:top-4 md:max-h-[calc(100vh-2rem)] md:overflow-y-auto">
      <div className="mb-2 text-xs font-bold uppercase tracking-wide text-text-muted">
        Your pages
      </div>
      <div className="flex gap-2 overflow-x-auto md:flex-col md:overflow-x-visible">
        {files.map((f, i) => (
          <FileThumbnail
            key={i}
            file={f}
            index={i}
            onClick={() => onZoom(f)}
          />
        ))}
      </div>
    </div>
  );
}

function FileThumbnail({
  file,
  index,
  onClick,
}: {
  file: SubmissionFile;
  index: number;
  onClick: () => void;
}) {
  const isPdf = file.media_type === "application/pdf";
  const label = file.filename ?? `Page ${index + 1}`;
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`View ${label}`}
      className="shrink-0 w-[120px] overflow-hidden rounded-[--radius-sm] border border-border-light hover:border-primary focus:border-primary focus:outline-none md:w-full"
    >
      {isPdf ? (
        <div className="flex flex-col items-center gap-1 bg-bg-subtle p-3 text-text-secondary">
          <FileTextIcon className="h-8 w-8" />
          <span className="max-w-full truncate text-[10px]">{label}</span>
          <span className="text-[10px] text-text-muted">PDF</span>
        </div>
      ) : (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={file.url}
          alt={label}
          loading="lazy"
          decoding="async"
          onError={() => onPhotoError(file)}
          className="h-[120px] w-full bg-surface object-cover"
        />
      )}
      <div className="bg-bg-subtle px-2 py-0.5 text-center text-[10px] text-text-muted">
        Page {index + 1}
      </div>
    </button>
  );
}

/** Free-navigation problem nav. Dots for ≤7 problems, a thin progress
 *  bar broken into segments for 8+. Visited problems get a ✓; the
 *  active one is highlighted regardless. Tablist semantics so screen
 *  readers can announce "tab 3 of 14, selected". */
function ProblemPagination({
  total,
  active,
  visited,
  panelId,
  onSelect,
}: {
  total: number;
  active: number;
  visited: Set<number>;
  /** ID of the `<section role="tabpanel">` the active tab controls.
   *  Lets screen readers announce "tab 3 of 14, controls Problem 3". */
  panelId: string;
  onSelect: (i: number) => void;
}) {
  if (total <= 1) return null;
  const useDots = total <= 7;
  // ←/→/Home/End move focus and selection between tabs (APG tablist
  // pattern). Wraps at edges so a long list of dots stays navigable.
  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    let next = active;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") next = (active + 1) % total;
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = (active - 1 + total) % total;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = total - 1;
    else return;
    e.preventDefault();
    onSelect(next);
  };
  const tabId = (i: number) => `${panelId}-tab-${i}`;
  if (useDots) {
    return (
      <div
        role="tablist"
        aria-label="Problems"
        onKeyDown={onKeyDown}
        className="flex flex-wrap items-center gap-2"
      >
        {Array.from({ length: total }, (_, i) => {
          const isActive = i === active;
          const wasVisited = visited.has(i);
          return (
            <button
              key={i}
              id={tabId(i)}
              type="button"
              role="tab"
              aria-selected={isActive}
              aria-controls={panelId}
              aria-label={`Problem ${i + 1}${wasVisited ? ", visited" : ""}`}
              tabIndex={isActive ? 0 : -1}
              onClick={() => onSelect(i)}
              className={`inline-flex h-8 w-8 items-center justify-center rounded-full text-xs font-semibold transition-colors hover:ring-2 hover:ring-primary/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
                isActive
                  ? "bg-primary text-white"
                  : wasVisited
                    ? "bg-primary-bg text-primary"
                    : "bg-bg-subtle text-text-muted"
              }`}
            >
              {wasVisited && !isActive ? (
                <CheckIcon className="h-3.5 w-3.5" strokeWidth={3} />
              ) : (
                i + 1
              )}
            </button>
          );
        })}
      </div>
    );
  }
  return (
    <div
      role="tablist"
      aria-label="Problems"
      onKeyDown={onKeyDown}
      className="flex items-center gap-1"
    >
      {Array.from({ length: total }, (_, i) => {
        const isActive = i === active;
        const wasVisited = visited.has(i);
        return (
          <button
            key={i}
            id={tabId(i)}
            type="button"
            role="tab"
            aria-selected={isActive}
            aria-controls={panelId}
            aria-label={`Problem ${i + 1}${wasVisited ? ", visited" : ""}`}
            tabIndex={isActive ? 0 : -1}
            onClick={() => onSelect(i)}
            className={`h-2 flex-1 rounded-full transition-colors hover:ring-2 hover:ring-primary/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
              isActive
                ? "bg-primary"
                : wasVisited
                  ? "bg-primary/50"
                  : "bg-bg-subtle"
            }`}
          />
        );
      })}
    </div>
  );
}

/** One problem's body — extracted from the previous monolithic
 *  per-problem rendering loop, unchanged in semantics. The pagination
 *  passes a single group through; the editing flow per step / final
 *  answer is identical to the all-problems-at-once layout this
 *  component replaced. */
function ProblemBlock({
  group,
  edits,
  onSaveEdit,
  onClearEdit,
  registerPendingCommit,
  highlight,
}: {
  group: ProblemGroup;
  edits: Record<string, string>;
  onSaveEdit: (key: string, text: string) => void;
  onClearEdit: (key: string) => void;
  registerPendingCommit: (fn: (() => void) | null) => void;
  highlight: boolean;
}) {
  return (
    <>
      {group.steps.length === 0 ? (
        <p className="mt-1 text-xs italic text-text-muted">
          No steps extracted for this problem.
        </p>
      ) : (
        <ol className="mt-2 list-decimal space-y-2 pl-5 text-sm text-text-secondary">
          {group.steps.map((s, i) => {
            // "Other work" steps (position=null) can't be edited —
            // there's no problem_position to key the overlay by.
            if (group.position === null) {
              return (
                <li key={`${s.step_num}-${i}`}>
                  <ReadOnlyStepText step={s} />
                </li>
              );
            }
            const key = stepKey(group.position, s.step_num);
            const edited = edits[key] ?? null;
            // Edit the LaTeX source when present (what the student
            // actually wrote on the page), not plain_english (Vision's
            // narration *about* the step).
            const sourceIsLatex = !!(s.latex && s.latex.trim());
            return (
              <li key={`${s.step_num}-${i}`}>
                <EditableRow
                  editKey={key}
                  originalText={sourceIsLatex ? s.latex : s.plain_english}
                  editedText={edited}
                  ariaLabel={`step ${s.step_num} of problem ${group.position}`}
                  onSaveEdit={onSaveEdit}
                  onClearEdit={onClearEdit}
                  registerPendingCommit={registerPendingCommit}
                  highlight={highlight}
                  readOnlyDisplay={
                    edited !== null ? (
                      sourceIsLatex ? (
                        <MathText text={`$$${edited}$$`} />
                      ) : (
                        <span className="font-medium text-text-primary">
                          {edited}
                        </span>
                      )
                    ) : (
                      <ReadOnlyStepText step={s} />
                    )
                  }
                  originalDisplay={<ReadOnlyStepText step={s} />}
                />
              </li>
            );
          })}
        </ol>
      )}
      {group.finalAnswers.map((fa, i) => {
        if (group.position === null) {
          const latex = fa.answer_latex?.trim() ?? "";
          const plain = fa.answer_plain?.trim() ?? "";
          if (!latex && !plain) return null;
          return (
            <div
              key={`fa-${i}`}
              className="mt-2 rounded-[--radius-sm] border border-border-light bg-bg-subtle/50 px-3 py-2"
            >
              <div className="text-[10px] font-bold uppercase tracking-wider text-text-muted">
                Final answer
              </div>
              <div className="mt-1 text-sm text-text-primary">
                <ReadOnlyFinalAnswerText fa={fa} />
              </div>
            </div>
          );
        }
        const key = finalKey(group.position);
        const edited = edits[key] ?? null;
        const latex = fa.answer_latex?.trim() ?? "";
        const plain = fa.answer_plain?.trim() ?? "";
        if (!latex && !plain && edited === null) return null;
        const sourceIsLatex = !!latex;
        return (
          <div
            key={`fa-${i}`}
            className="mt-2 rounded-[--radius-sm] border border-border-light bg-bg-subtle/50 px-3 py-2"
          >
            <div className="text-[10px] font-bold uppercase tracking-wider text-text-muted">
              Final answer
            </div>
            <div className="mt-1 text-sm text-text-primary">
              <EditableRow
                editKey={key}
                originalText={sourceIsLatex ? latex : plain}
                editedText={edited}
                ariaLabel={`final answer for problem ${group.position}`}
                onSaveEdit={onSaveEdit}
                onClearEdit={onClearEdit}
                registerPendingCommit={registerPendingCommit}
                highlight={highlight}
                readOnlyDisplay={
                  edited !== null ? (
                    sourceIsLatex ? (
                      <MathText text={`$$${edited}$$`} />
                    ) : (
                      <span>{edited}</span>
                    )
                  ) : (
                    <ReadOnlyFinalAnswerText fa={fa} />
                  )
                }
                originalDisplay={<ReadOnlyFinalAnswerText fa={fa} />}
              />
            </div>
          </div>
        );
      })}
    </>
  );
}

/** Click-to-zoom modal. Image: object-contain so aspect ratio holds.
 *  PDF: native browser embed at near-fullscreen so the student can
 *  scroll through pages, with an "Open in new tab" fallback for
 *  browsers (mobile Safari, sandboxed iframes) where the embed
 *  renders blank. Uses the shared Modal so Esc, focus trap,
 *  body-scroll-lock, and return-focus are handled. */
function FileZoomModal({
  file,
  onClose,
}: {
  file: SubmissionFile;
  onClose: () => void;
}) {
  const isPdf = file.media_type === "application/pdf";
  const label = file.filename ?? "Submitted page";
  return (
    <Modal
      open
      onClose={onClose}
      className="max-h-[90vh] w-full max-w-5xl bg-surface p-3"
      label={label}
    >
      <div className="flex items-center justify-between pb-2">
        <p className="text-[10px] font-bold uppercase tracking-wider text-text-muted">
          {label}
        </p>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close preview"
          className="inline-flex items-center gap-1.5 rounded-[--radius-md] px-2 py-1 text-xs font-semibold text-text-muted hover:bg-bg-subtle hover:text-text-primary"
        >
          <XIcon className="h-3.5 w-3.5" /> Close
        </button>
      </div>
      <div className="overflow-auto">
        {isPdf ? (
          <>
            <embed
              src={file.url}
              type="application/pdf"
              className="h-[75vh] w-full rounded-[--radius-md] bg-white"
            />
            <a
              href={file.url}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-primary underline-offset-2 hover:underline"
            >
              Open PDF in new tab
            </a>
          </>
        ) : (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={file.url}
            alt={label}
            decoding="async"
            onError={() => onPhotoError(file)}
            className="mx-auto max-h-[80vh] w-auto rounded-[--radius-md] object-contain"
          />
        )}
      </div>
    </Modal>
  );
}
