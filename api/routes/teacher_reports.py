"""POST /teacher/reports — a teacher's "Report a problem".

The web dialog sends what the teacher was looking at (ids plus a
snapshot of the AI's grade and their own). This endpoint verifies the
submission is one of theirs, fills in the human-readable snapshot
(names, titles, the problem text) so the report stays legible after
the underlying rows change, stores it, and emails the founders.

Reporting never touches the grade — it's a message, not an action.
"""

from __future__ import annotations

import asyncio
import html
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import settings
from api.core.email import send_email
from api.database import get_db
from api.middleware.auth import CurrentUser, require_teacher
from api.models.assignment import Assignment, Submission
from api.models.course import Course
from api.models.question_bank import QuestionBankItem
from api.models.teacher_report import REPORT_KINDS, TeacherReport
from api.models.unit import Unit
from api.models.user import User
from api.routes.teacher_courses import get_teacher_course
from api.services.bank import problem_ids_in_content
from api.services.workshop_report import workshop_snapshot

logger = logging.getLogger(__name__)

router = APIRouter()

# The email is this feature's only push channel, so the fire-and-forget
# task is pinned here until it finishes — an unreferenced task can be
# garbage-collected mid-flight and the founder never hears about it.
_notify_tasks: set[asyncio.Task[None]] = set()

KIND_LABELS = {
    "wrong_grade": "Grade or reasoning is wrong",
    "misread_work": "Misread the student's handwriting",
    "understanding_check": "Understanding-check issue",
    "broken": "Something's broken",
    "confusing": "Confusing or hard to use",
    "other": "Something else",
}


class ReportedAiGrade(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    score_status: str = Field(max_length=20)
    percent: float = Field(ge=0, le=100)
    confidence: float | None = Field(default=None, ge=0, le=1)
    reasoning: str = Field(default="", max_length=4000)


class ReportedTeacherGrade(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    score_status: str | None = Field(default=None, max_length=20)
    percent: float | None = Field(default=None, ge=0, le=100)


class CreateReportRequest(BaseModel):
    kind: str
    note: str | None = Field(default=None, max_length=4000)
    # The admin console renders this as a link — only http(s) may land
    # in an href, or a teacher account could plant `javascript:` for an
    # admin to click.
    page_url: str | None = Field(default=None, max_length=2000, pattern=r"^https?://")
    submission_id: uuid.UUID | None = None
    assignment_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    section_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    problem_id: uuid.UUID | None = None
    problem_position: int | None = Field(default=None, ge=1, le=500)
    ai_grade: ReportedAiGrade | None = None
    teacher_grade: ReportedTeacherGrade | None = None


ADMIN_CONSOLE_URL = "https://admin.veradicai.com"
_PRIMARY_LINK_STYLE = (
    "display:inline-block;padding:10px 16px;background:#0E5238;color:#fff;"
    "border-radius:6px;text-decoration:none;font-weight:600"
)
_SECONDARY_LINK_STYLE = (
    "display:inline-block;padding:9px 15px;margin-left:8px;color:#0E5238;"
    "border:1px solid #0E5238;border-radius:6px;text-decoration:none;font-weight:600"
)


def submission_trace_url(report: TeacherReport) -> str | None:
    """Where the reported evidence lives in the admin console: the
    submission trace, scrolled to the reported problem's `#p{n}` anchor.
    None for a report with no submission attached (the sidebar kind)."""
    if not report.submission_id:
        return None
    anchor = f"#p{report.problem_position}" if report.problem_position else ""
    return f"{ADMIN_CONSOLE_URL}/submissions/{report.submission_id}/trace{anchor}"


def _email_links(report: TeacherReport) -> str:
    """The call to action. With a submission attached, the primary link
    goes straight to the student's work at the reported problem — the
    thing the founder opens the email to look at — and the report page
    stays beside it for resolving. Ids only; no names in the URLs."""
    report_link = f"{ADMIN_CONSOLE_URL}/reports/{report.id}"
    trace_link = submission_trace_url(report)
    if trace_link is None:
        return f"<a href=\"{report_link}\" style=\"{_PRIMARY_LINK_STYLE}\">Open in admin console</a>"
    label = (
        f"Open submission at Problem {report.problem_position}"
        if report.problem_position else "Open submission"
    )
    return (
        f"<a href=\"{trace_link}\" style=\"{_PRIMARY_LINK_STYLE}\">{label}</a>"
        f"<a href=\"{report_link}\" style=\"{_SECONDARY_LINK_STYLE}\">Open report</a>"
    )


def _notify(report: TeacherReport) -> None:
    """Email the founders that a report came in, and where to open it.

    Only the kind and the admin console links: the note, the grades, the
    AI's reasoning, the problem, the Workshop item and every name stay in
    the console, which needs a sign-in. Email leaves our systems and sits
    in an inbox indefinitely."""
    if not settings.admin_alert_emails:
        return
    kind = KIND_LABELS.get(report.kind, report.kind)
    subject = f"[Report] {kind}"
    body = (
        f"<h2>{html.escape(kind)}</h2>"
        "<p>A teacher reported a problem. The details are in the admin console.</p>"
        f"<p>{_email_links(report)}</p>"
    )

    async def _send() -> None:
        try:
            await send_email(to=settings.admin_alert_emails, subject=subject, html=body)
        except Exception:  # noqa: BLE001 — never let notification failure surface to the teacher
            logger.exception("teacher report email failed report=%s", report.id)

    task = asyncio.create_task(_send())
    _notify_tasks.add(task)
    task.add_done_callback(_notify_tasks.discard)


async def _attach_workshop_item(
    db: AsyncSession, report: TeacherReport, body: CreateReportRequest, current_user: CurrentUser,
) -> None:
    """A report about a bank item with no submission: one filed from the
    Workshop. Attaches the item, its course and homework, and a copy of
    the question and its AI chat as they are now.

    The item must be on one of the teacher's own courses (404 otherwise,
    the same as a guessed submission id). An item deleted while the
    dialog was open is simply not attached: the report still lands, with
    its note and URL, rather than failing the teacher's message.
    """
    item = (await db.execute(
        select(QuestionBankItem).where(QuestionBankItem.id == body.problem_id)
    )).scalar_one_or_none()
    if not item:
        return
    course = await get_teacher_course(db, item.course_id, current_user.user_id)
    # The page's homework when it is one of this course's (a reused
    # question opened from another homework), else the one the question
    # was written for. Never an id from another course.
    assignment = None
    if body.assignment_id:
        assignment = (await db.execute(
            select(Assignment).where(
                Assignment.id == body.assignment_id, Assignment.course_id == course.id,
            )
        )).scalar_one_or_none()
    if assignment is None:
        assignment = (await db.execute(
            select(Assignment).where(Assignment.id == item.originating_assignment_id)
        )).scalar_one_or_none()
    unit_name = (await db.execute(
        select(Unit.name).where(Unit.id == item.unit_id)
    )).scalar_one_or_none()

    report.problem_id = item.id
    report.problem_question = item.question
    report.course_id = course.id
    report.course_name = course.name
    if assignment is not None:
        report.assignment_id = assignment.id
        report.assignment_title = assignment.title
    report.workshop_snapshot = workshop_snapshot(item, unit_name)


@router.post("/reports", status_code=status.HTTP_201_CREATED)
async def create_report(
    body: CreateReportRequest,
    current_user: CurrentUser = Depends(require_teacher),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    if body.kind not in REPORT_KINDS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown report kind")

    teacher = (await db.execute(select(User).where(User.id == current_user.user_id))).scalar_one()
    report = TeacherReport(
        teacher_id=teacher.id, teacher_name=teacher.name, teacher_email=teacher.email,
        school_id=teacher.school_id, kind=body.kind,
        note=(body.note or "").strip() or None, page_url=body.page_url,
        problem_position=body.problem_position,
        ai_grade=body.ai_grade.model_dump() if body.ai_grade else None,
        teacher_grade=body.teacher_grade.model_dump() if body.teacher_grade else None,
    )

    # A submission-scoped report must be about a submission on one of
    # the teacher's own courses — otherwise the ids are dropped rather
    # than stored, so a guessed id can't be laundered into a report.
    if body.submission_id:
        sub = (await db.execute(
            select(Submission, Assignment, Course)
            .join(Assignment, Assignment.id == Submission.assignment_id)
            .join(Course, Course.id == Assignment.course_id)
            .where(Submission.id == body.submission_id)
        )).first()
        if not sub:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
        submission, assignment, course = sub
        await get_teacher_course(db, course.id, current_user.user_id)
        student = (await db.execute(select(User).where(User.id == submission.student_id))).scalar_one_or_none()
        report.submission_id = submission.id
        report.assignment_id = assignment.id
        report.assignment_title = assignment.title
        report.course_id = course.id
        report.course_name = course.name
        report.section_id = submission.section_id
        report.student_id = submission.student_id
        report.student_name = student.name if student else None
        # The problem must be on THIS assignment — otherwise any bank
        # item's text could be laundered into a report's snapshot.
        if body.problem_id and str(body.problem_id) in problem_ids_in_content(assignment.content):
            item = (await db.execute(
                select(QuestionBankItem).where(QuestionBankItem.id == body.problem_id)
            )).scalar_one_or_none()
            if item:
                report.problem_id = item.id
                report.problem_question = item.question
    elif body.problem_id:
        await _attach_workshop_item(db, report, body, current_user)

    db.add(report)
    await db.commit()
    logger.info(
        "AUDIT: teacher=%s filed report=%s kind=%s submission=%s",
        current_user.user_id, report.id, report.kind, report.submission_id,
    )
    _notify(report)
    return {"id": str(report.id)}
