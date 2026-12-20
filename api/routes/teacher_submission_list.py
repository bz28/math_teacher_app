"""The teacher's roster for one homework: every student's submission and grade."""

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import Integer, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.audit_log import log_student_record_access
from api.core.confirm_reminders import last_reminded_at, reminders_since_turn_in
from api.core.graph_grading import open_item_count
from api.core.integrity_pipeline import (
    NEXT_STEP_CONFIRM_READING,
    PROBLEM_STATUS_DIAGNOSIS_ONLY,
    finalize_if_abandoned,
    unfinished_check_state,
)
from api.core.integrity_pipeline import (
    STATUS_COMPLETE as INTEGRITY_COMPLETE,
)
from api.core.integrity_pipeline import (
    STATUS_SKIPPED_UNREADABLE as INTEGRITY_SKIPPED,
)
from api.core.late_policy import (
    effective_due_dates,
    lateness_out,
)
from api.core.student_next_steps import next_steps_for
from api.database import get_db
from api.middleware.auth import CurrentUser, require_teacher
from api.models.assignment import (
    StudentDueDate,
    Submission,
    SubmissionGrade,
)
from api.models.course import Course
from api.models.grading_job import GradingJob
from api.models.integrity_check import (
    IntegrityCheckProblem,
    IntegrityCheckSubmission,
)
from api.models.user import User
from api.routes.teacher_assignments import _is_grade_dirty, get_teacher_assignment

router = APIRouter()


@router.get("/assignments/{assignment_id}/submissions")
async def list_submissions(
    assignment_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from api.core.grading_queue import ai_grade_block

    a = await get_teacher_assignment(db, assignment_id, current_user.user_id)

    # Include preview submissions so teachers can verify their own
    # "View as Student" tests; the is_preview flag is surfaced on each
    # row so the UI can distinguish them. Aggregate stats elsewhere
    # still filter preview out.
    #
    # The grading-job status rides in the same SELECT as the grade, not a
    # follow-up query. Each statement reads its own snapshot, so two
    # queries could straddle the grader's commit and return "no score,
    # job done" — which the review page's poll reads as "settled without
    # a grade": it stops watching and re-offers "Grade with AI" on work
    # that was just graded.
    rows = (await db.execute(
        select(
            Submission, SubmissionGrade, User.name, User.email, User.is_preview,
            GradingJob.status,
        )
        .outerjoin(SubmissionGrade, SubmissionGrade.submission_id == Submission.id)
        .outerjoin(GradingJob, GradingJob.submission_id == Submission.id)
        .join(User, User.id == Submission.student_id)
        .where(Submission.assignment_id == a.id)
        .order_by(Submission.submitted_at.desc())
    )).all()

    # Batch-load integrity checks for all submissions in one query so
    # the list page doesn't N+1. The submission row itself carries
    # disposition + overall_status so no second query is needed.
    sub_ids = [sub.id for sub, *_ in rows]
    check_rows = (await db.execute(
        select(IntegrityCheckSubmission)
        .where(IntegrityCheckSubmission.submission_id.in_(sub_ids))
    )).scalars().all() if sub_ids else []

    # On-read finalization: the cron sweep normally closes an abandoned
    # interview first (see ABANDONED_INTERVIEW_DEADLINE), but if this read
    # beats it, close any check past the deadline here so the roster
    # says "Didn't finish the check" rather than showing it still open.
    finalized_any = False
    for c in check_rows:
        if await finalize_if_abandoned(c, db):
            finalized_any = True
    if finalized_any:
        await db.commit()

    check_by_sub: dict[uuid.UUID, IntegrityCheckSubmission] = {
        c.submission_id: c for c in check_rows
    }

    # For in-progress checks, we also want to show progress — how
    # many sampled problems have received a verdict. One grouped
    # query gives us that. A problem has a verdict when its rubric is
    # populated (or it's been dismissed/skipped — any terminal status).
    # diagnosis_only rows are excluded: they're silent per-wrong-problem
    # diagnoses (never get a rubric, never represent a chat verdict),
    # so counting them would inflate the denominator and show e.g.
    # "1 of 8 verdicts" on a fully-complete check.
    problem_count_by_check: dict[uuid.UUID, tuple[int, int]] = {}
    if check_rows:
        done_expr = func.sum(
            case((IntegrityCheckProblem.rubric.isnot(None), 1), else_=0),
        ).cast(Integer)
        counts = (await db.execute(
            select(
                IntegrityCheckProblem.integrity_check_submission_id,
                func.count(IntegrityCheckProblem.id),
                done_expr,
            )
            .where(
                IntegrityCheckProblem.integrity_check_submission_id.in_(
                    [c.id for c in check_rows],
                ),
                IntegrityCheckProblem.status != PROBLEM_STATUS_DIAGNOSIS_ONLY,
            )
            .group_by(IntegrityCheckProblem.integrity_check_submission_id)
        )).all()
        for cid, total, done in counts:
            problem_count_by_check[cid] = (int(total), int(done or 0))

    now = datetime.now(UTC)
    due_by_student = await effective_due_dates(db, a, {sub.student_id for sub, *_ in rows})
    reminders = await reminders_since_turn_in(db, {sub.id: sub.submitted_at for sub, *_ in rows})
    steps = await next_steps_for(db, [sub.id for sub, *_ in rows])
    submissions = []
    for sub, grade, student_name, student_email, is_preview, job_status in rows:
        check = check_by_sub.get(sub.id)
        if check is None:
            integrity_overview = None
        else:
            total, done = problem_count_by_check.get(check.id, (0, 0))
            terminal = check.status in (INTEGRITY_COMPLETE, INTEGRITY_SKIPPED)
            # Pull notable_count (the number of notable turns) out of
            # the precomputed activity_summary blob so the queue row's
            # Activity pill can render the count directly ("Activity:
            # 3 notable moments"). Full totals + per-turn detail is
            # loaded by the detail endpoint when the teacher opens a
            # submission. Keeps list payloads compact across many rows.
            activity_summary = check.activity_summary or None
            notable_turns = (
                activity_summary.get("notable_turns")
                if isinstance(activity_summary, dict)
                else None
            )
            notable_count = (
                len(notable_turns) if isinstance(notable_turns, list) else None
            )
            integrity_overview = {
                "overall_status": "complete" if terminal else "in_progress",
                "disposition": check.disposition if terminal else None,
                "problem_count": total,
                "complete_count": done,
                "notable_count": notable_count if terminal else None,
                # Why a complete check has no disposition (not_started /
                # left_partway / turn_cap), plus "unreadable" for a
                # skipped check — the roster's Flagged filter needs to
                # tell those apart, and they all read complete + null.
                "incomplete_reason": (
                    "unreadable" if check.status == INTEGRITY_SKIPPED
                    else check.incomplete_reason
                ),
                # Teacher-action layer: lets the roster's client-side
                # flagged filter drop a check the teacher has reviewed.
                # unresolved / cleared / confirmed_concern / contacted.
                "resolution": check.resolution,
            }

        submissions.append({
            "id": str(sub.id),
            "section_id": str(sub.section_id),
            "student_id": str(sub.student_id),
            "student_name": student_name or "",
            "student_email": student_email,
            "is_preview": bool(is_preview),
            "status": sub.status,
            "submitted_at": sub.submitted_at.isoformat() if sub.submitted_at else None,
            "is_late": sub.is_late,
            # How late, and what the late policy takes off for it.
            **lateness_out(a, sub, due_by_student[sub.student_id], grade),
            # Reopened for this student and not turned in again yet
            # (Submission.reopened_at); `due_at` above is their date.
            "reopened_at": sub.reopened_at.isoformat() if sub.reopened_at else None,
            "ai_score": grade.ai_score if grade else None,
            "ai_breakdown": grade.ai_breakdown if grade else None,
            "teacher_score": grade.teacher_score if grade else None,
            "teacher_notes": grade.teacher_notes if grade else None,
            "final_score": grade.final_score if grade else None,
            "breakdown": grade.breakdown if grade else None,
            # Non-score grading disposition. "skipped_unreadable" means
            # the photo was too low-confidence to auto-grade — teacher
            # grades manually. Null on the normal path.
            "ai_grading_status": grade.ai_grading_status if grade else None,
            # Frozen rubric the AI grader applied for this submission.
            # Frontend compares against the assignment's live rubric to
            # decide whether to surface the regrade CTA.
            "rubric_snapshot": grade.rubric_snapshot if grade else None,
            "grade_published_at": (
                grade.grade_published_at.isoformat()
                if grade and grade.grade_published_at else None
            ),
            "grade_dirty": _is_grade_dirty(grade),
            "reviewed_at": grade.reviewed_at.isoformat() if grade and grade.reviewed_at else None,
            "integrity_overview": integrity_overview,
            # "Didn't finish the check": never_confirmed / not_started /
            # left_partway, or null. Its own roster pill and review
            # banner — never counted as flagged.
            "unfinished_check": unfinished_check_state(
                sub, check, integrity_enabled=a.integrity_check_enabled, now=now,
            ),
            # Student flagged "reader got something wrong" on the
            # post-submit confirm screen. When set, no AI grading or
            # integrity has run — teacher grades manually.
            "extraction_flagged_at": (
                sub.extraction_flagged_at.isoformat()
                if sub.extraction_flagged_at else None
            ),
            # Null when "Grade with AI" can act on this submission;
            # otherwise why not (ai_disabled / graded / extracting /
            # no_extraction / unreadable / awaiting_confirmation). The page shows the button and counts
            # "Grade N ungraded" from this, so both agree with what the
            # grade-now / grade-pending endpoints will actually do.
            "ai_grade_block": ai_grade_block(sub, grade, a),
            # Graph checklist items the drawing check couldn't decide, so
            # the roster can file this student under "needs your eyes".
            "graph_items_open": open_item_count(grade.graph_checks if grade else None),
            # Grading-queue state, so the review page can show a grade in
            # flight instead of offering the button again, and stop polling
            # once a job has settled without a grade (failed, skipped).
            "grading_job_status": job_status,
            # The student still owes "Looks right" / "Something's wrong" on
            # the AI's reading — the rule the reminders and Nudge use
            # (student_next_step), which ai_grade_block can't stand in
            # for: it says "ai_disabled" or "graded" first.
            "owes_confirm": steps.get(sub.id) == NEXT_STEP_CONFIRM_READING,
            # The last "confirm your reading" email that reached the
            # student on this turn-in (automatic or a teacher's nudge).
            "last_reminded_at": (
                last.isoformat() if (last := last_reminded_at(reminders[sub.id])) else None
            ),
        })

    # Every personal due date on this homework (reopens), so the roster
    # can show one on a student who hasn't turned anything in too.
    personal_due_dates = {
        str(student_id): due_at.isoformat()
        for student_id, due_at in (await db.execute(
            select(StudentDueDate.student_id, StudentDueDate.due_at)
            .where(StudentDueDate.assignment_id == a.id)
        )).all()
    }
    # FERPA: the roster discloses every student's grade, notes and check
    # outcome on this homework at once, like the gradebook: one access
    # row for the homework. Logged last (see `admin_students._log_read`).
    await log_student_record_access(
        db,
        accessor_user_id=current_user.user_id,
        accessor_role=current_user.role,
        target_student_id=None,
        record_type="submission_list",
        school_id=(await db.execute(
            select(Course.school_id).where(Course.id == a.course_id)
        )).scalar_one_or_none(),
        record_id=assignment_id,
        request=request,
    )
    return {"submissions": submissions, "personal_due_dates": personal_due_dates}
