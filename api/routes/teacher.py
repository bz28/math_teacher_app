"""Teacher routes — aggregator for sub-modules."""

from fastapi import APIRouter

from api.routes.deletion_requests import teacher_router as deletion_requests_router
from api.routes.teacher_assignment_copies import router as assignment_copies_router
from api.routes.teacher_assignment_due_dates import router as assignment_due_dates_router
from api.routes.teacher_assignments import router as assignments_router
from api.routes.teacher_courses import router as courses_router
from api.routes.teacher_documents import router as documents_router
from api.routes.teacher_drafts import router as drafts_router
from api.routes.teacher_grade_publish import router as grade_publish_router
from api.routes.teacher_grades import router as grades_router
from api.routes.teacher_insights import router as insights_router
from api.routes.teacher_practice_activity import router as practice_activity_router
from api.routes.teacher_preview import router as preview_router
from api.routes.teacher_question_bank import router as question_bank_router
from api.routes.teacher_reminders import router as reminders_router
from api.routes.teacher_reports import router as reports_router
from api.routes.teacher_sections import router as sections_router
from api.routes.teacher_student_context import router as student_context_router
from api.routes.teacher_submission_detail import router as submission_detail_router
from api.routes.teacher_submission_list import router as submission_list_router
from api.routes.teacher_submissions_inbox import router as submissions_inbox_router
from api.routes.teacher_units import router as units_router
from api.routes.teacher_visibility import router as visibility_router

router = APIRouter(prefix="/teacher", tags=["teacher"])

router.include_router(courses_router)
router.include_router(drafts_router)
router.include_router(sections_router)
router.include_router(documents_router)
router.include_router(units_router)
router.include_router(assignments_router)
router.include_router(submission_detail_router)
router.include_router(submission_list_router)
router.include_router(grade_publish_router)
router.include_router(reminders_router)
router.include_router(submissions_inbox_router)
router.include_router(assignment_copies_router)
router.include_router(assignment_due_dates_router)
router.include_router(visibility_router)
router.include_router(question_bank_router)
router.include_router(reports_router)
router.include_router(preview_router)
router.include_router(grades_router)
router.include_router(insights_router)
router.include_router(practice_activity_router)
router.include_router(student_context_router)
router.include_router(deletion_requests_router)
