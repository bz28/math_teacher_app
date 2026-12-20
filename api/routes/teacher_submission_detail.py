"""Teacher submission detail: one student's work, photos and grade for the review page."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from api.core import photo_store
from api.core.answer_units import units_not_in_work
from api.core.audit_log import log_student_record_access, school_of_submission
from api.core.extraction_edits import apply_extraction_edits
from api.core.homework_points import (
    assignment_points,
)
from api.core.integrity_ai import UNREADABLE_THRESHOLD
from api.core.late_policy import (
    effective_due_at,
    lateness_out,
)
from api.database import get_db
from api.middleware.auth import CurrentUser, require_teacher
from api.models.assignment import (
    Submission,
    SubmissionAttempt,
    SubmissionGrade,
)
from api.models.question_bank import QuestionBankItem
from api.routes.teacher_assignments import _graph_out, _is_grade_dirty, get_teacher_assignment
from api.routes.teacher_submission_detail_models import (
    TeacherAttemptFiles,
    TeacherSubmissionAttempt,
    TeacherSubmissionDetail,
    TeacherSubmissionDetailProblem,
    TeacherSubmissionDrawing,
    TeacherSubmissionStep,
)
from api.services.bank import (
    problem_ids_in_content,
)

router = APIRouter()


@router.get("/submissions/{submission_id}/attempts/{number}/files")
async def get_attempt_files(
    submission_id: uuid.UUID,
    number: int,
    request: Request,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> TeacherAttemptFiles:
    """The photos of an earlier turn-in — opened from the review page's
    "View original photos". Ownership is checked first, the same rule as
    the detail, so another teacher can't tell from the status whether a
    submission has earlier attempts. 404 when there's no such attempt."""
    found = (await db.execute(
        select(Submission.assignment_id, Submission.student_id).where(Submission.id == submission_id)
    )).one_or_none()
    if found is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    assignment_id, student_id = found
    await get_teacher_assignment(db, assignment_id, current_user.user_id)
    row = (await db.execute(
        select(SubmissionAttempt.files).where(
            SubmissionAttempt.submission_id == submission_id,
            SubmissionAttempt.number == number,
        )
    )).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="No such attempt")
    out = TeacherAttemptFiles(files=photo_store.pages_out(row[0] or []) or [])
    # FERPA: photos of one student's own handwriting. Logged last, once
    # the response is built (see `admin_students._log_read` on order).
    await log_student_record_access(
        db,
        accessor_user_id=current_user.user_id,
        accessor_role=current_user.role,
        target_student_id=student_id,
        record_type="submission_photos",
        school_id=await school_of_submission(db, submission_id),
        record_id=submission_id,
        request=request,
    )
    return out


@router.get("/submissions/{submission_id}")
async def get_submission_detail(
    submission_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> TeacherSubmissionDetail:
    """Full per-submission detail for the teacher view: image + per-
    problem typed answers shown alongside the original problem text
    and the answer key. No grading or annotations in this PR."""
    from api.models.user import User as UserModel

    sub = (await db.execute(
        select(Submission).where(Submission.id == submission_id)
        .options(undefer(Submission.files))
    )).scalar_one_or_none()
    if sub is None:
        raise HTTPException(status_code=404, detail="Submission not found")

    # Ownership check via the assignment
    assignment = await get_teacher_assignment(db, sub.assignment_id, current_user.user_id)

    student = (await db.execute(
        select(UserModel).where(UserModel.id == sub.student_id)
    )).scalar_one_or_none()
    if student is None:
        raise HTTPException(status_code=404, detail="Student not found")

    # Reuse the same hydration approach as the student-side detail
    primary_ids = problem_ids_in_content(assignment.content)
    items_by_id: dict[str, QuestionBankItem] = {}
    if primary_ids:
        primary_uuids = [uuid.UUID(p) for p in primary_ids]
        items = (await db.execute(
            select(QuestionBankItem).where(QuestionBankItem.id.in_(primary_uuids))
        )).scalars().all()
        items_by_id = {str(it.id): it for it in items}

    grade = (await db.execute(
        select(SubmissionGrade).where(SubmissionGrade.submission_id == sub.id)
    )).scalar_one_or_none()

    # The callout's facts only, the page count taken in SQL, so earlier
    # pages never leave the database on a detail load (they can be
    # megabytes, and the review page re-fetches detail often).
    att = SubmissionAttempt
    attempts = [
        TeacherSubmissionAttempt(
            number=a.number,
            reason=a.reason,
            file_count=a.file_count or 0,
            submitted_at=a.submitted_at,
            is_late=a.is_late,
            extraction_flagged_at=a.extraction_flagged_at,
            extraction_flag_note=a.extraction_flag_note,
            replaced_at=a.replaced_at,
            final_score=(a.grade or {}).get("final_score"),
            grade_published=bool((a.grade or {}).get("grade_published_at")),
        )
        for a in (await db.execute(
            select(
                att.number, att.reason, att.submitted_at, att.is_late,
                att.extraction_flagged_at, att.extraction_flag_note, att.replaced_at, att.grade,
                # json_array_length raises on a non-array (JSON null).
                case(
                    (func.json_typeof(att.files) == "array", func.json_array_length(att.files)),
                    else_=0,
                ).label("file_count"),
            )
            .where(att.submission_id == sub.id)
            .order_by(att.number)
        )).all()
    ]

    # Build a lookup of AI-extracted student answers by problem_id.
    # The AI grading step writes `student_answer` into each breakdown
    # entry — this is what the LLM extracted from the handwriting.
    ai_answers: dict[str, str] = {}
    if grade and grade.breakdown:
        for entry in grade.breakdown:
            pid = entry.get("problem_id")
            sa = entry.get("student_answer")
            if pid and sa:
                ai_answers[pid] = sa

    answers_map = sub.final_answers or {}
    # Per-problem final answers the extractor read off the page, with the
    # student's confirm-screen corrections overlaid — the same view the
    # grader consumes (`grading_ai._build_user_message`) and the same one
    # the student was shown on their confirm screen. Without this the
    # teacher is the only party who can't see an answer the product
    # already read: AI grading is deferred to the due date
    # (`grading_queue.enqueue_for_submission`), so between submit and then
    # — and permanently on a HW with no due date or with grading off —
    # `ai_answers` is empty and the review page falls to its "no answer
    # extracted" warning while the answer sits in `Submission.extraction`.
    #
    # Gated on the unreadable threshold: below it the read is
    # untrustworthy by definition (it is what makes the pipeline skip
    # auto-grading and stamp `skipped_unreadable`), so surfacing it would
    # replace an honest warning with confident nonsense on exactly the
    # submission where the teacher most depends on the photo.
    # Pages seen per problem. Range-checked against the real file count:
    # `page_index` is model output, and a hallucinated 7 on a 3-page
    # submission must produce NO marker rather than a link to a page that
    # doesn't exist. Sorted on the way out, so insertion order doesn't
    # matter.
    page_count = len(sub.files or [])
    pages_by_position: dict[int, list[int]] = {}

    def _record_page(position: int, raw: dict[str, Any]) -> None:
        raw_page = raw.get("page_index")
        if not isinstance(raw_page, int) or isinstance(raw_page, bool):
            return
        if not (1 <= raw_page <= page_count):
            return
        seen = pages_by_position.setdefault(position, [])
        if raw_page not in seen:
            seen.append(raw_page)

    extraction_finals: dict[int, str] = {}
    # How many non-empty reads each position has: with exactly one, the
    # teacher is shown that read (see the priority order below).
    extraction_reads: dict[int, int] = {}
    overlaid = apply_extraction_edits(sub.extraction, sub.extraction_edits)
    # The extraction blob is model output persisted verbatim, so treat its
    # confidence as untrusted input rather than a guaranteed float. The
    # equivalent gates in `grading_queue` and the submit pipeline can
    # afford a bare comparison because they run inside background tasks
    # that swallow exceptions; this one is in a request handler with no
    # such net, and a TypeError here would 500 the teacher's grading page
    # for that student with no way out of it from the UI.
    raw_confidence = overlaid.get("confidence") if overlaid else None
    readable = (
        isinstance(raw_confidence, (int, float))
        and not isinstance(raw_confidence, bool)
        and raw_confidence >= UNREADABLE_THRESHOLD
    )
    if overlaid and readable:
        for fa in overlaid.get("final_answers") or []:
            fa_pos = fa.get("problem_position")
            if not isinstance(fa_pos, int) or isinstance(fa_pos, bool):
                continue
            # `answer_latex` is raw LaTeX by contract — the extractor is
            # asked for "the LaTeX representation", not for delimited
            # math — so it has to be wrapped before it reaches a field the
            # teacher view renders through MathText, which only treats
            # `$...$` as math and prints anything else as source. This
            # mirrors the canonical renderer of the same field pair,
            # `extraction-view.tsx:140-146`: wrap the latex, take
            # `answer_plain` bare because it is prose.
            answer_latex = (fa.get("answer_latex") or "").strip()
            answer_plain = (fa.get("answer_plain") or "").strip()
            # Page before the dedupe below, and gated only on there being
            # something to point AT. Which read fills the single answer
            # cell is a display choice; where the work sits is a fact
            # about the paper, and `pages` is every page the problem's
            # work is on — the step path records all of them, so a second
            # read of the same answer on a later page has to count too.
            # An entry with both fields empty is a read that produced
            # nothing and points nowhere.
            if answer_latex or answer_plain:
                _record_page(fa_pos, fa)
                extraction_reads[fa_pos] = extraction_reads.get(fa_pos, 0) + 1
            # The tool schema doesn't enforce one entry per position, so
            # duplicates are possible. The grader renders every candidate;
            # the teacher's cell is a single line, so the first non-empty
            # read wins rather than concatenating them into noise.
            if fa_pos in extraction_finals:
                continue
            if answer_latex:
                extraction_finals[fa_pos] = f"${answer_latex}$"
            elif answer_plain:
                extraction_finals[fa_pos] = answer_plain

    # Group the Vision extraction's per-line steps by problem_position
    # once, so each problem's slice is an O(1) dict lookup below
    # rather than a re-scan. None = extraction never ran (pipeline off
    # or failed); empty buckets are normal for blank problems and the
    # response carries an empty list for them.
    #
    # Apply any student-supplied corrections from the post-submit
    # confirm screen on top of the Vision read. The teacher grading
    # row should reflect what the AI graded against (the overlaid
    # view); the original Vision read travels alongside as
    # `original_*` so the UI can surface a "view original AI read"
    # disclosure on edited steps.
    #
    # This hand-rolls the overlay rather than reusing `overlaid` above:
    # `apply_extraction_edits` returns only the merged view and discards
    # what was replaced, and the `original_*` disclosure needs both
    # sides. Keep the two in step if the overlay rules ever change.
    edits = sub.extraction_edits or {}

    def _overlaid_step(
        raw: dict[str, Any], position: int | None
    ) -> TeacherSubmissionStep | None:
        """One extracted line as the teacher should see it, or None when
        the student deleted it.

        Applies the confirm-screen edit on top of the Vision read so the
        teacher sees what the AI actually graded, and carries the Vision
        read alongside on `original_*` for the "view original" disclosure
        — which is why this can't just reuse `apply_extraction_edits`
        above: that returns the merged view and discards what it
        replaced, and the disclosure needs both sides.

        `position` may be one that isn't on this assignment. That still
        gets the overlay: the confirm screen keys edits purely by
        position and only makes a group read-only when the position is
        NULL, so a student can and does edit a step whose stale tag no
        longer resolves. Skipping the overlay there would show the
        teacher the pre-correction text under copy promising it is what
        the AI saw.
        """
        step_num = raw.get("step_num")
        edit_key = (
            f"{position}:{step_num}"
            if position is not None
            and isinstance(step_num, int)
            and not isinstance(step_num, bool)
            else None
        )
        original_latex = raw.get("latex") or ""
        original_plain = raw.get("plain_english") or ""
        edited_text = (
            edits.get(edit_key, "").strip() if edit_key and edit_key in edits else None
        )
        if edited_text == "":
            # Student cleared the row — drop it entirely so the grader's
            # view and the teacher's view stay in sync.
            return None
        if edited_text is not None:
            # Route the edit to the field that carried the original work:
            # math steps stay math (latex), text steps stay text. Mirrors
            # `apply_extraction_edits` so the teacher view renders with
            # the same fidelity the grader saw.
            if original_latex:
                return TeacherSubmissionStep(
                    latex=edited_text,
                    plain_english="",
                    edited=True,
                    original_latex=original_latex,
                    original_plain_english=original_plain,
                )
            return TeacherSubmissionStep(
                latex="",
                plain_english=edited_text,
                edited=True,
                original_latex=original_latex,
                original_plain_english=original_plain,
            )
        if not original_latex and not original_plain:
            return None
        return TeacherSubmissionStep(
            latex=original_latex, plain_english=original_plain
        )

    steps_by_position: dict[int, list[TeacherSubmissionStep]] = {}
    drawings_by_position: dict[int, list[TeacherSubmissionDrawing]] = {}
    other_drawings: list[TeacherSubmissionDrawing] = []
    # Work the extractor couldn't tie to a problem on this assignment.
    # These used to be dropped here, which put the teacher behind the
    # grader: `grading_ai._build_user_message` hands the model the exact
    # same lines under "Other work" and tells it to use them as context,
    # so a grade could rest on evidence invisible on the page where it is
    # reviewed. Two ways in — a null `problem_position` (scratchwork,
    # cross-problem setup) and a position that isn't on this assignment,
    # which is how a stale tag reads after an unpublish → edit problems →
    # republish cycle shifts positions. Both are bucketed the same way by
    # the grader, so both are surfaced the same way here.
    other_work: list[TeacherSubmissionStep] = []
    # Positions the problem list below will actually render, so an
    # out-of-range tag lands in `other_work` rather than nowhere.
    valid_positions = {
        pos
        for pos, pid in enumerate(primary_ids, start=1)
        if items_by_id.get(str(pid))
    }

    def _real_position(value: Any) -> int | None:
        """The step's position, or None when it isn't a usable one.
        Excludes bools explicitly: `True` is an `int` and `True in {1, …}`
        is True, so without this a step tagged `problem_position: true`
        would render under problem 1 — where `grading_ai` would have put
        it in "Other work"."""
        if not isinstance(value, int) or isinstance(value, bool):
            return None
        return value

    if sub.extraction:
        for step in sub.extraction.get("steps", []) or []:
            position = _real_position(step.get("problem_position"))
            if position is None or position not in valid_positions:
                built = _overlaid_step(step, position)
                if built is not None:
                    other_work.append(built)
                continue
            built = _overlaid_step(step, position)
            if built is not None:
                # After the overlay on purpose: a step the student
                # cleared contributes no page, so a problem whose only
                # work was deleted doesn't advertise a page holding work
                # the teacher's own view says isn't there.
                #
                # Gated on `readable` for the same reason the final
                # answers are: under the threshold the extraction is what
                # triggered the unreadable skip, so its page index is a
                # guess. The row already shows the warning; adding a
                # confident-looking "p. 3" to it would be the one thing
                # worse than no attribution.
                if readable:
                    _record_page(position, step)
                steps_by_position.setdefault(position, []).append(built)

        # Drawings, bucketed the way the grader buckets them — a position
        # on this assignment goes per-problem; anything else lands in
        # Other work, exactly as the grader receives it.
        for v in sub.extraction.get("visual_work") or []:
            if not isinstance(v, dict):
                continue
            position = _real_position(v.get("problem_position"))
            points = v.get("labeled_points") or []
            elements = v.get("plotted_elements") or []
            bucket = (
                drawings_by_position.setdefault(position, [])
                if position is not None and position in valid_positions
                else other_drawings
            )
            bucket.append(TeacherSubmissionDrawing(
                kind=str(v.get("kind") or "drawing"),
                present=bool(v.get("present", True)),
                description=str(v.get("description") or ""),
                plotted_elements=[str(e) for e in elements if isinstance(e, str)],
                verified=bool(v.get("verified", False)),
                unconfirmed=bool(v.get("unconfirmed", False)),
                unconfirmed_reason=(
                    str(v["unconfirmed_reason"]) if v.get("unconfirmed_reason") else None
                ),
                zoomed_labeled_points=[
                    str(pt) for pt in (v.get("zoomed_labeled_points") or []) if isinstance(pt, str)
                ],
                labeled_points=[str(pt) for pt in points if isinstance(pt, str)],
                answer_on_drawing=str(v["answer_on_drawing"]) if v.get("answer_on_drawing") else None,
            ))

        # Final answers the extractor couldn't place either. The grader
        # buckets these into the SAME "Other work" block as the steps
        # above (`grading_ai._build_user_message`), so surfacing only the
        # steps would leave the asymmetry half-closed — an answer read
        # off the page, handed to the model, and still invisible here.
        # Duplicate entries are possible — the tool schema doesn't enforce
        # one per position — so drop repeats of the same VALUE. Not of the
        # same position: `grading_ai._build_user_message` renders every
        # candidate it was given ("rather than silently losing all but the
        # last"), and this block exists to show the teacher what the
        # grader saw. Two different answers tagged 99 are two things the
        # model read; only the literal repeat is noise.
        seen_unplaced: set[tuple[str, str, bool]] = set()
        for fa in sub.extraction.get("final_answers", []) or []:
            fa_position = _real_position(fa.get("problem_position"))
            if fa_position is not None and fa_position in valid_positions:
                continue
            # These are editable for exactly the reason the steps are:
            # the confirm screen keys `{position}:final` off any integer
            # position and only locks a group when the position is NULL.
            # So a student can clear or correct one whose stale tag no
            # longer resolves, and the grader consumes that edit. Without
            # the overlay this block would list a phantom line the model
            # never received, under copy saying it is what the AI saw.
            fa_edit_key = f"{fa_position}:final" if fa_position is not None else None
            fa_edited = (
                edits.get(fa_edit_key, "").strip()
                if fa_edit_key and fa_edit_key in edits
                else None
            )
            if fa_edited == "":
                continue
            fa_latex = (fa.get("answer_latex") or "").strip()
            fa_plain = (fa.get("answer_plain") or "").strip()
            if fa_edited is not None:
                # Route the edit to the field that carried the original,
                # matching `_overlaid_step` and `apply_extraction_edits`.
                row = TeacherSubmissionStep(
                    latex=fa_edited if fa_latex else "",
                    plain_english="" if fa_latex else fa_edited,
                    edited=True,
                    original_latex=fa_latex,
                    original_plain_english=fa_plain,
                )
                # Keyed on the edit TEXT, not on the row's field routing.
                # One `{position}:final` edit is one student correction,
                # however many raw entries carry that position — and the
                # routing follows each entry's own latex-ness, so keying
                # on it would hash the same correction twice, once as
                # math and once as prose, with two different originals.
                row_key = (fa_edited, "", True)
            elif not fa_latex and not fa_plain:
                continue
            else:
                # Raw and UNDELIMITED. `StudentStepRow` renders a step's
                # latex as `$${latex}$$`, so wrapping here would emit
                # `$$$x$$$` and KaTeX would render an error glyph. Every
                # other `TeacherSubmissionStep.latex` this route emits is
                # raw too.
                row = TeacherSubmissionStep(
                    latex=fa_latex,
                    plain_english="" if fa_latex else fa_plain,
                )
                # Keyed on the EMITTED row, not the raw pair.
                # `answer_plain` is discarded whenever `answer_latex` is
                # set, so keying on the raw pair let two reads that render
                # identically hash differently and show up as two
                # identical lines.
                row_key = (row.latex, row.plain_english, False)
            # The trailing flag keeps the two branches in one namespace
            # without letting them collide: an edited row and a raw row
            # carrying the same text are genuinely different rows and both
            # still emit.
            if row_key in seen_unplaced:
                continue
            seen_unplaced.add(row_key)
            other_work.append(row)

    problems: list[TeacherSubmissionDetailProblem] = []
    points = assignment_points(assignment)
    for pos, pid in enumerate(primary_ids, start=1):
        item = items_by_id.get(str(pid))
        if not item:
            continue
        # Priority order for the answer the teacher sees:
        #   1. The student's confirm-screen edit — a human claim about
        #      what they wrote, so it outranks any machine read and is
        #      honored even when Vision's confidence was too low for (2) and (4).
        #   2. The extractor's final answer when it read exactly one
        #      for the problem: what the student wrote, word for word.
        #   3. The AI grader's echo from `grade.breakdown`. Post-grading
        #      only, and null whenever the model declined to restate the
        #      answer. It paraphrases, and fills in what the key has and
        #      the student didn't write (units like "rad/min"), so it is
        #      used only to settle two or more reads.
        #   4. The extractor's first read, readable-confidence only.
        #      Present from confirm time, which is what makes an answer
        #      visible in the window before grading runs.
        #   5. The student's typed answer at submit. The endpoint that
        #      wrote this column was removed the same day it shipped
        #      (0967e198 → 2f0e4867, 2026-04-08, ~45 minutes apart) when
        #      typed answers gave way to required photos, so it is empty
        #      on effectively every row. Kept because it costs one `or`
        #      and can only fire when every other source is empty —
        #      cheaper than being wrong about whether a submission
        #      exists from that window.
        #
        # (3) stays above (4) because, with duplicate reads for one
        # position, the echo says which one the grade was computed
        # against; the first read might not be it.
        edited_final = (edits.get(f"{pos}:final") or "").strip()
        student_answer = (
            edited_final
            or (extraction_finals.get(pos) if extraction_reads.get(pos) == 1 else None)
            or ai_answers.get(str(pid))
            or extraction_finals.get(pos)
            or answers_map.get(str(pid))
            or None
        )
        problems.append(TeacherSubmissionDetailProblem(
            bank_item_id=str(item.id),
            position=pos,
            question=item.question,
            final_answer=item.final_answer,
            student_answer=student_answer,
            student_steps=steps_by_position.get(pos, []),
            requires_drawing=bool(item.requires_drawing),
            points=points.get(str(pid), 0),
            graph=_graph_out(((grade.graph_checks if grade else None) or {}).get(str(pid))),
            drawings=drawings_by_position.get(pos, []),
            pages=sorted(pages_by_position.get(pos, [])),
            # Checked against the answer the teacher is shown, so the note
            # always names a unit that is on screen.
            units_not_in_work=units_not_in_work(
                student_answer or "",
                [s.model_dump() for s in steps_by_position.get(pos, [])],
            ),
        ))

    # Surface ai_breakdown's grades array for the frontend to show
    # "AI" badges and per-problem reasoning tooltips.
    ai_breakdown_grades = None
    if grade and grade.ai_breakdown:
        ai_breakdown_grades = grade.ai_breakdown.get("grades")

    detail = TeacherSubmissionDetail(
        extraction_confidence=(
            float(raw_confidence)
            if isinstance(raw_confidence, (int, float)) and not isinstance(raw_confidence, bool)
            else None
        ),
        extraction_confirmed_at=sub.extraction_confirmed_at,
        extraction_flagged_at=sub.extraction_flagged_at,
        extraction_flag_note=sub.extraction_flag_note,
        extraction_edit_count=len(sub.extraction_edits or {}),
        retaken_at=sub.retaken_at,
        attempts=attempts,
        reopened_at=sub.reopened_at,
        submission_id=str(sub.id),
        assignment_id=str(assignment.id),
        assignment_title=assignment.title,
        student_id=str(student.id),
        student_name=student.name or student.email,
        student_email=student.email,
        submitted_at=sub.submitted_at,
        is_late=sub.is_late,
        **lateness_out(assignment, sub, await effective_due_at(db, assignment, sub.student_id), grade),
        files=photo_store.pages_out(sub.files),
        problems=problems,
        other_work=other_work,
        other_drawings=other_drawings,
        drawings_inventoried=isinstance(sub.extraction, dict) and "visual_work" in sub.extraction,
        breakdown=grade.breakdown if grade else None,
        ai_breakdown=ai_breakdown_grades,
        final_score=grade.final_score if grade else None,
        teacher_notes=grade.teacher_notes if grade else None,
        grade_published_at=grade.grade_published_at if grade else None,
        grade_dirty=_is_grade_dirty(grade),
        ai_grading_status=grade.ai_grading_status if grade else None,
        reviewed_at=grade.reviewed_at if grade else None,
    )
    # FERPA: one student's work, photos, grade and teacher notes. Logged
    # last, once every ORM attribute is copied into `detail`: the helper
    # recovers from a failed insert with a rollback, which expires the
    # identity map (see `admin_students._log_read`).
    await log_student_record_access(
        db,
        accessor_user_id=current_user.user_id,
        accessor_role=current_user.role,
        target_student_id=detail.student_id,
        record_type="submission",
        school_id=await school_of_submission(db, submission_id),
        record_id=submission_id,
        request=request,
    )
    return detail


