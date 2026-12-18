"use client";

import { use, useCallback, useEffect, useRef, useState } from "react";
import { courseTabHref } from "./_lib/course-tab-href";
import { useRouter } from "next/navigation";
import { teacher, type BankItem } from "@/lib/api";
import { pointsRange } from "@/lib/points";
import { useAsyncAction } from "@/components/school/shared/use-async-action";
import { GenerateQuestionsModal } from "@/components/school/teacher/question-bank/generate-questions-modal";
import { AddFromBankDialog } from "@/components/school/teacher/question-bank/add-from-bank-dialog";
import { WorkshopModal } from "@/components/school/teacher/workshop-modal";
import { Skeleton } from "@/components/ui/skeleton";
import type { AssignmentProblem, HomeworkDetail, RequirementsPatch } from "./_lib/types";
import { useGenerationJobs } from "./_lib/use-generation-jobs";
import { useInlineConfig } from "./_lib/use-inline-config";
import {
  useCourseSections,
  useHomeworkInbox,
  usePendingProblems,
} from "./_lib/use-homework-loads";
import { usePreviewAsStudent } from "./_lib/use-preview-as-student";
import { useSetPracticed } from "./_lib/use-set-practiced";
import { ActionBar } from "./_components/action-bar";
import { CollapsibleSection, ConfigBlock, configSummary } from "./_components/config-block";
import { DeleteHomework } from "./_components/delete-homework";
import { DueDatesDialog } from "@/components/school/teacher/_pieces/due-dates-dialog";
import { datesDiffer } from "@/components/school/teacher/_pieces/due-dates";
import { HomeworkHeader } from "./_components/homework-header";
import { InstructionsBlock } from "./_components/instructions-block";
import {
  GenerationBanner,
  GenerationStalledBanner,
  PendingReviewLink,
} from "./_components/problems-heroes";
import { ProblemsSection } from "./_components/problems-section";
import { RemoveProblemsView } from "./_components/remove-problems-view";
import { SubmissionStrip } from "./_components/submission-strip";
import { SectionReviewBand, hasTurnedInWork } from "./_components/section-review-band";
import {
  missingForPublishOf,
  publishChecks,
  publishWarning,
  type PublishWarnings,
} from "./_lib/publish-readiness";
import { WhoPracticed } from "./_components/who-practiced";

/**
 * Full-page detail for a single homework. Handles all lifecycle
 * config (units, due date, late policy, sections, rubric) inline
 * with optimistic save, plus the problems list, publish/unpublish,
 * and Submissions drawer.
 *
 * Route: /school/teacher/courses/[id]/homework/[hwId]
 *
 * Navigating away (back link, delete) returns to the course HW tab.
 * The list over there self-refreshes on mount via its useEffect, so
 * edits made here are reflected when the teacher returns.
 */
export default function HomeworkDetailPage({
  params,
}: {
  params: Promise<{ id: string; hwId: string }>;
}) {
  const { id: courseId, hwId: assignmentId } = use(params);
  const router = useRouter();

  const [hw, setHw] = useState<HomeworkDetail | null>(null);
  const [showDueDates, setShowDueDates] = useState(false);
  const [loading, setLoading] = useState(true);
  // Back up to whichever tab the assignment is listed on.
  const backHref = courseTabHref(courseId, hw?.type);
  const goBack = () => router.push(backHref);
  const [editingProblems, setEditingProblems] = useState(false);
  // Soft confirm on Publish, for things that are usually mistakes but
  // can be meant: no due date (in-class, untimed work), or graph
  // checklists the teacher hasn't checked. It warns; it never blocks.
  const [confirmingPublish, setConfirmingPublish] = useState(false);
  // Set to open one problem's Grading ▾ and bring it into view ("Review
  // them" on the publish confirm); `n` makes a repeat request fire again.
  const [reveal, setReveal] = useState<{ bankItemId: string; n: number } | null>(null);
  const dueDateInputRef = useRef<HTMLInputElement>(null);
  const { busy, error, setError, run } = useAsyncAction();
  const { pending, reloadPending } = usePendingProblems(courseId, assignmentId);
  const inboxRows = useHomeworkInbox(hw?.status, courseId, assignmentId);
  const setPracticed = useSetPracticed(assignmentId, hw?.type, hw?.status);
  const courseSections = useCourseSections(courseId);
  const {
    startJob,
    activeGenerating,
    aggregateRequested,
    aggregateProduced,
    readingUpload,
    stalledShortfall,
    generationStalled,
    notices,
  } = useGenerationJobs(courseId, assignmentId, reloadPending);
  const { previewLoading, onPreviewAsStudent } = usePreviewAsStudent(
    courseId,
    assignmentId,
    run,
  );

  const [showGenerate, setShowGenerate] = useState(false);
  const [showBank, setShowBank] = useState(false);
  // Click-to-edit on an approved problem opens the workshop (single
  // mode) so the teacher can edit the question / chat with AI /
  // regenerate / make similar variations — all the affordances the
  // old Question Bank tab provided. Null = workshop closed.
  const [workshopItem, setWorkshopItem] = useState<BankItem | null>(null);
  const [workshopError, setWorkshopError] = useState<string | null>(null);

  const reviewHref = `/school/teacher/courses/${courseId}/homework/${assignmentId}/review`;

  const openWorkshopForProblem = async (bankItemId: string) => {
    setWorkshopError(null);
    try {
      // Pull the full BankItem from the per-HW pool so the workshop
      // has the chat thread, variations, etc. — the HW's content
      // snapshot only carries the visible fields.
      const res = await teacher.bank(courseId, { assignment_id: assignmentId });
      const item = res.items.find((i) => i.id === bankItemId);
      if (!item) {
        setWorkshopError("Couldn't load the problem. Try again.");
        return;
      }
      setWorkshopItem(item);
    } catch (e) {
      setWorkshopError(e instanceof Error ? e.message : "Failed to load problem");
    }
  };

  const reload = async () => {
    setLoading(true);
    try {
      const a = await teacher.assignment(assignmentId);
      setHw(a);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load homework");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assignmentId]);

  // A checklist changed (saved, rewritten, written in the background
  // since approving, or resized by a points or rules change): re-read
  // only the checklists, so a refetch can't undo another field's
  // optimistic edit that is still saving. Throws when the read fails.
  const refreshChecklists = useCallback(async () => {
    const fresh = await teacher.assignment(assignmentId);
    setHw((h) => (h ? { ...h, graph_checklists: fresh.graph_checklists } : h));
  }, [assignmentId]);

  // Just approved: a checklist is written in the background in a few
  // seconds. Look once more for the whole page (not once per problem)
  // before the panels offer to write one by hand.
  const [checklistsLookedAgain, setChecklistsLookedAgain] = useState(false);
  const checklistPending = Object.values(hw?.graph_checklists ?? {}).some(
    (e) => !e.checklist && e.can_write,
  );
  useEffect(() => {
    if (!checklistPending || checklistsLookedAgain) return;
    const t = setTimeout(() => {
      setChecklistsLookedAgain(true);
      refreshChecklists().catch(() => undefined);
    }, 8000);
    return () => clearTimeout(t);
  }, [checklistPending, checklistsLookedAgain, refreshChecklists]);

  // A problem's chips (drawing flag, method tags) save straight to its
  // bank item, published or not, and patch the row in place: a full
  // reload would flash the page. The drawing flag decides which problems
  // have a graph checklist, so a flip re-reads those too.
  const onChangeRequirements = async (bankItemId: string, patch: RequirementsPatch) => {
    const item = await teacher.updateBankItem(bankItemId, patch);
    setHw((h) => {
      if (!h || !h.content || typeof h.content !== "object" || !("problems" in h.content)) return h;
      const content = h.content as { problems: AssignmentProblem[] };
      return {
        ...h,
        content: {
          ...content,
          problems: content.problems.map((p) =>
            p.bank_item_id === bankItemId
              ? { ...p, requires_drawing: item.requires_drawing, method_requirements: item.method_requirements }
              : p,
          ),
        },
      };
    });
    if ("requires_drawing" in patch) await refreshChecklists().catch(() => undefined);
  };

  const problems: AssignmentProblem[] =
    hw?.content && typeof hw.content === "object" && "problems" in hw.content
      ? ((hw.content as { problems: AssignmentProblem[] }).problems ?? [])
      : [];

  const isPublished = hw?.status === "published";
  // Homework is graded; practice isn't, so it has no points or rubric.
  const graded = hw !== null && hw.type !== "practice";

  const {
    saveStates,
    saveErrors,
    onChangeUnits,
    onChangeDueAt,
    onChangeLatePolicy,
    onChangeSections,
    onChangeDescription,
    onChangeRubric,
    onChangePoints,
    onChangeProblemPoints,
  } = useInlineConfig({ hw, setHw, assignmentId, courseSections, problems, refreshChecklists });

  const saveTitle = (draft: string, done: () => void) =>
    run(async () => {
      const t = draft.trim();
      if (!t) {
        setError("Title cannot be empty");
        return;
      }
      if (t === hw?.title) {
        done();
        return;
      }
      await teacher.updateAssignment(assignmentId, { title: t });
      done();
      await reload();
    });

  const saveProblems = (newPicked: string[]) =>
    run(async () => {
      if (newPicked.length === 0) {
        setError("Pick at least one question");
        return;
      }
      await teacher.updateAssignment(assignmentId, { bank_item_ids: newPicked });
      setEditingProblems(false);
      await reload();
    });

  const remove = () =>
    run(async () => {
      await teacher.deleteAssignment(assignmentId);
      goBack();
    });

  const publish = () =>
    run(async () => {
      await teacher.publishAssignment(assignmentId);
      setConfirmingPublish(false);
      await reload();
    });

  // Click handler for the Publish button. If the HW has no due date, or
  // graph checklists the teacher hasn't checked, intercept and show a
  // soft confirm — both are usually mistakes, but publishing anyway IS
  // a valid choice. Practice has no due date and no checklists, so it
  // publishes directly.
  const { noDueDate, uncheckedChecklists, missingChecklists, anyPublishWarning } =
    publishChecks(hw, problems);
  const publishWarnings: PublishWarnings = {
    noDueDate,
    uncheckedChecklists: uncheckedChecklists.length,
    missingChecklists: missingChecklists.length,
    checklistsLookedAgain,
  };
  // The confirm reads the warnings live; once the teacher has dealt with
  // every one (checked the last checklist from the open bar), close it
  // rather than fall through to a warning that doesn't apply.
  if (confirmingPublish && !anyPublishWarning) setConfirmingPublish(false);
  const handlePublishClick = () => {
    if (anyPublishWarning) {
      setConfirmingPublish(true);
      return;
    }
    publish();
  };

  const unpublish = () =>
    run(async () => {
      await teacher.unpublishAssignment(assignmentId);
      await reload();
    });

  // Publish gating — list of missing requirements with concrete fixes.
  // Sections are NOT required: the backend fans out to every section
  // in the course when the teacher publishes with an empty list. The
  // picker is for exclusions ("Period 5 doesn't get this yet"), not
  // the happy path.
  const missingForPublish = missingForPublishOf(hw, problems);
  const canPublish = !isPublished && missingForPublish.length === 0;

  return (
    <>
    {workshopItem && (
      <WorkshopModal
        item={workshopItem}
        onClose={() => setWorkshopItem(null)}
        onChanged={() => {
          // Live edits to a bank item propagate to the HW's rendered
          // content because the HW stores IDs and re-fetches the
          // item's text on load. Refetch the HW here so deletions
          // and status changes (unlikely but possible) are
          // reflected immediately.
          void reload();
        }}
      />
    )}
    {showDueDates && hw && (
        <DueDatesDialog
          assignmentId={assignmentId}
          title={hw.title}
          onSaved={reload}
          onClose={() => setShowDueDates(false)}
        />
      )}
      {showBank && hw && (
      <AddFromBankDialog
        courseId={courseId}
        homeworkUnitIds={hw.unit_ids ?? []}
        existingIds={problems.map((p) => p.bank_item_id)}
        onAdd={async (ids) => {
          await teacher.updateAssignment(assignmentId, { bank_item_ids: ids });
          await reload();
        }}
        onClose={() => setShowBank(false)}
      />
    )}
    {showGenerate && (
      <GenerateQuestionsModal
        courseId={courseId}
        assignmentId={assignmentId}
        onClose={() => setShowGenerate(false)}
        onStarted={(job) => {
          // Tracked beside any still running (clone-as-practice fans out
          // several) and remembered across leaving the page.
          startJob(job);
          setShowGenerate(false);
        }}
      />
    )}
    <div className="mx-auto max-w-4xl px-4 pb-32">
      <HomeworkHeader
        courseId={courseId}
        hw={hw}
        backHref={backHref}
        problemCount={problems.length}
        courseSections={courseSections}
        loading={loading}
        busy={busy}
        onSaveTitle={saveTitle}
        onChangeDueDates={() => setShowDueDates(true)}
      />

      {/* Once work comes in, what's waiting on the teacher leads the
          page: one row per section, straight into its review. The
          editor below is still here, but it's no longer the job. */}
      {!editingProblems && isPublished && hasTurnedInWork(inboxRows) && (
        <SectionReviewBand
          courseId={courseId}
          assignmentId={assignmentId}
          rows={inboxRows!}
        />
      )}

      {/* Instructions students will see (e.g. "Show all work, no
          calculators"). Editable inline; lives just below the title so
          teachers see it as a first-class part of the HW, not buried in
          a settings page. Editable while published — instructions
          don't change which problems students see. Practice has no
          student-visible page yet, so we hide the field there. */}
      {!editingProblems && hw && hw.type !== "practice" && (
        <InstructionsBlock
          value={hw.description}
          saveState={saveStates.description}
          saveError={saveErrors.description}
          onChange={onChangeDescription}
        />
      )}


      {/* Loading / editing-problems states short-circuit the page */}
      {(loading || !hw) ? (
        <div
          className="mt-6 space-y-3 rounded-[--radius-xl] border border-border-light bg-surface p-8 shadow-sm"
          aria-busy="true"
          aria-live="polite"
        >
          {/* Mirror the problem-list silhouette so the editor settles in
              place rather than blanking to "Loading…". */}
          {Array.from({ length: 3 }).map((_, i) => (
            <div
              key={i}
              className="space-y-2 border-b border-border-light pb-4 last:border-0 last:pb-0"
            >
              <Skeleton className="h-3 w-16" />
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          ))}
        </div>
      ) : editingProblems ? (
        <div className="mt-6 rounded-[--radius-xl] border border-border-light bg-surface p-6 shadow-sm">
          <RemoveProblemsView
            problems={problems}
            onCancel={() => setEditingProblems(false)}
            onSave={saveProblems}
            busy={busy}
          />
        </div>
      ) : (
        <>
          {isPublished && (
            <div className="mt-4 rounded-[--radius-md] border border-primary/20 bg-primary-bg/30 p-3 text-xs text-text-secondary">
              {graded
                ? "Published — students can see this. Points, grading rules, instructions and the due date stay editable; unpublish to change the problem list, title, or sections."
                : `Live for ${hw.section_names.join(", ") || "its periods"}. Unpublish to change the problems or the periods.`}
            </div>
          )}

          {setPracticed && <WhoPracticed sections={setPracticed.sections} />}

          {/* Submission summary before any work is in ("Waiting for
              first submission"). Once there is, the review band at the
              top of the page takes over. */}
          {isPublished && inboxRows && inboxRows.length > 0 && !hasTurnedInWork(inboxRows) && (
            <SubmissionStrip
              courseId={courseId}
              assignmentId={assignmentId}
              rows={inboxRows}
            />
          )}

          {/* Generation-stalled banner — persistent surfacing of a
              failed gen job so a zero-produced (or short) run doesn't
              vanish into the empty hero. Sits above the pending banner
              so its "safe in Pending review" note points right at it. */}
          {notices.map((n) => (
            <p
              key={n.id}
              role="status"
              className="mt-4 rounded-[--radius-md] border border-border-light bg-surface px-4 py-2 text-sm text-text-secondary"
            >
              {n.text}
            </p>
          ))}

          {generationStalled && (
            <GenerationStalledBanner
              shortfall={stalledShortfall}
              savedCount={pending.length}
              disabled={isPublished}
              onRetry={() => setShowGenerate(true)}
            />
          )}

          {activeGenerating ? (
            <GenerationBanner
              requested={aggregateRequested}
              produced={aggregateProduced}
              reading={readingUpload}
              more={problems.length > 0}
              pendingCount={pending.length}
              reviewHref={reviewHref}
            />
          ) : (
            pending.length > 0 && <PendingReviewLink count={pending.length} href={reviewHref} />
          )}

          <ProblemsSection
            hw={hw}
            problems={problems}
            courseId={courseId}
            assignmentId={assignmentId}
            graded={graded}
            isPublished={isPublished}
            practiced={setPracticed?.problems}
            awaitingProblems={activeGenerating || pending.length > 0}
            saveStates={saveStates}
            saveErrors={saveErrors}
            onChangePoints={onChangePoints}
            onChangeProblemPoints={onChangeProblemPoints}
            onChangeRubric={onChangeRubric}
            onGenerate={() => setShowGenerate(true)}
            onAddFromBank={graded ? () => setShowBank(true) : undefined}
            onRemoveProblems={
              graded
                ? () => {
                    // Drop any in-flight publish soft-confirm so the
                    // teacher doesn't return from removal mode to a
                    // stale "Publish anyway?" bar from before.
                    setConfirmingPublish(false);
                    setEditingProblems(true);
                  }
                : undefined
            }
            onEditProblem={(id) => void openWorkshopForProblem(id)}
            onChangeRequirements={onChangeRequirements}
            checklistsLookedAgain={checklistsLookedAgain}
            onChecklistChanged={refreshChecklists}
            reveal={reveal}
          />

          {/* Configuration — collapsed accordion. Auto-expands on a
              fresh HW with no problems OR when a required field is
              missing, so teachers can't accidentally collapse the only
              way to fix what's blocking publish. Collapses once
              everything's set. For practice we hide the due date + late
              policy inputs (neither applies) but keep units + sections
              since they still drive visibility. */}
          <div className="mt-4">
            <CollapsibleSection
              label="Configuration"
              summary={configSummary(hw, courseSections?.length ?? null, datesDiffer(hw.section_due_dates))}
              defaultOpen={problems.length === 0 || hw.unit_ids.length === 0}
            >
              <ConfigBlock
                hw={hw}
                dueBySection={!!hw.due_at && datesDiffer(hw.section_due_dates)}
                onOpenDueDates={() => setShowDueDates(true)}
                courseId={courseId}
                courseSections={courseSections}
                disabled={isPublished}
                saveStates={saveStates}
                saveErrors={saveErrors}
                dueDateInputRef={dueDateInputRef}
                onChangeUnits={onChangeUnits}
                onChangeDueAt={onChangeDueAt}
                onChangeLatePolicy={onChangeLatePolicy}
                onChangeSections={onChangeSections}
              />
            </CollapsibleSection>
          </div>

          {error && <p className="mt-4 text-xs text-[color:var(--color-error)]">{error}</p>}
          {workshopError && (
            <p className="mt-4 text-xs text-[color:var(--color-error)]">{workshopError}</p>
          )}

          <DeleteHomework
            noun={graded ? "homework" : "practice set"}
            disabled={isPublished}
            busy={busy}
            onDelete={remove}
          />
        </>
      )}
    </div>
    {/* Sticky action bar — pins Publish + Preview-as-student to the
        viewport bottom so they're always reachable, no matter how far
        the teacher has scrolled. Hidden during the in-place "edit
        problems" sub-view because that mode has its own footer. */}
    {hw && !editingProblems && !loading && (
      <ActionBar
        isPublished={isPublished}
        canPublish={canPublish}
        missingForPublish={missingForPublish}
        pointsSummary={
          graded && problems.length > 0
            ? `${hw.points.total} points · ${problems.length} problem${problems.length === 1 ? "" : "s"}, ${pointsRange(Object.values(hw.points.by_problem))}`
            : null
        }
        busy={busy}
        previewLoading={previewLoading}
        onPublish={handlePublishClick}
        onUnpublish={unpublish}
        onPreviewAsStudent={onPreviewAsStudent}
        confirming={
          confirmingPublish && anyPublishWarning
            ? {
                warning: publishWarning(publishWarnings),
                checklists: publishWarnings.uncheckedChecklists + publishWarnings.missingChecklists,
                noDueDate,
              }
            : null
        }
        onReviewChecklists={() => {
          setConfirmingPublish(false);
          const first = uncheckedChecklists[0] ?? missingChecklists[0];
          if (first) setReveal((r) => ({ bankItemId: first.bank_item_id, n: (r?.n ?? 0) + 1 }));
        }}
        onAddDueDate={() => {
          setConfirmingPublish(false);
          // Best-effort scroll to the due-date input if it's currently
          // mounted (i.e. the Configuration accordion is expanded).
          // When collapsed, the ref is null — the teacher needs to
          // expand Configuration manually. Documenting that here so a
          // future PR can auto-expand on this path.
          setTimeout(() => {
            dueDateInputRef.current?.focus();
            dueDateInputRef.current?.scrollIntoView({
              behavior: "smooth",
              block: "center",
            });
          }, 0);
        }}
        onConfirmPublish={publish}
      />
    )}
    </>
  );
}
