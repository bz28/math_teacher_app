"""Every teacher and admin read is either logged as a student-record access, or says why not.

The access log only answers "who has seen this student's records" if no
read slips past it. Before this registry, the teacher review page and the
admin AI-call browser went unlogged because nothing noticed a
new read. A new GET under /teacher or /admin now fails this test until it
is put in one of the two lists below, which makes whoever adds it decide.

What counts as a student record here: a named student's grades, scores,
teacher notes, handed-in work or photos, understanding-check outcomes or
transcripts, or the text of AI calls made for them. A roster (names,
emails, enrollment) and counts are not logged, the same line the existing
logged reads draw.

`test_record_access_coverage.py` and the per-feature tests check that the
logged routes really write a row.
"""

from api.main import app

LOGGED = {
    "/v1/admin/extraction-quality/{submission_id}",
    "/v1/admin/llm-calls",
    "/v1/admin/reports",
    "/v1/admin/schools/{school_id}",
    "/v1/admin/reports/{report_id}",
    "/v1/admin/students/{student_id}",
    "/v1/admin/students/{student_id}/submissions",
    "/v1/admin/submissions/{submission_id}/case",
    "/v1/admin/users/{teacher_id}/submissions",
    "/v1/teacher/assignments/{assignment_id}/practiced",
    "/v1/teacher/assignments/{assignment_id}/submissions",
    "/v1/teacher/courses/{course_id}/grades",
    "/v1/teacher/courses/{course_id}/grades/export.csv",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/gradebook",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/insights",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/context",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/grades",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/students/{student_id}/practice-activity",
    "/v1/teacher/integrity/submissions/{submission_id}",
    "/v1/teacher/submissions/{submission_id}",
    "/v1/teacher/submissions/{submission_id}/attempts/{number}/files",
}

NOT_A_STUDENT_RECORD = {
    "/v1/admin/activity": "the audit log itself",
    "/v1/admin/audit-logs/timeline": "the audit log itself",
    "/v1/admin/audit-logs/timeline/export.csv": "the audit log itself",
    "/v1/admin/assignments/{assignment_id}": "a homework as the teacher built it; no student work",
    "/v1/admin/blocked-submissions": "failed uploads by student: sizes and reasons, no work or grades",
    "/v1/admin/documents/{document_id}/content": "a teacher's course notes",
    "/v1/admin/extraction-quality": "reading-quality counts and unnamed cases",
    "/v1/admin/generation/jobs": "problem generation runs; teacher content",
    "/v1/admin/generation/jobs/{job_id}": "one generation run; teacher content",
    "/v1/admin/grading-quality": "grading accuracy counts",
    "/v1/admin/grading-quality/overrides": "unnamed AI-vs-teacher score pairs",
    "/v1/admin/llm-calls/attention": "failed-call counts and error messages",
    "/v1/admin/llm-calls/summary": "call counts and cost",
    "/v1/admin/llm-payloads/{payload_id}": "a shared system prompt or tool schema, not one student's",
    "/v1/admin/schools": "school list",
    "/v1/admin/schools/{school_id}/overview": "school usage counts",
    "/v1/admin/spend": "AI spend",
    "/v1/admin/unit-economics": "AI cost per unit",
    "/v1/admin/users": "account list (directory information)",
    "/v1/admin/users/{teacher_id}/assignments": "a teacher's homework list",
    "/v1/admin/users/{teacher_id}/students": "a teacher's roster (directory information)",
    "/v1/admin/users/{user_id}/delete-impact": "counts of what a delete would remove",
    "/v1/billing/teacher-portal": "billing",
    "/v1/billing/teacher-usage": "billing usage counts",
    "/v1/teacher/assignments": "the teacher's homework list",
    "/v1/teacher/assignments/{assignment_id}": "one homework as the teacher built it",
    "/v1/teacher/courses": "the teacher's courses",
    "/v1/teacher/courses/{course_id}": "one course",
    "/v1/teacher/courses/{course_id}/assignments": "a course's homework list",
    "/v1/teacher/courses/{course_id}/documents": "the teacher's notes",
    "/v1/teacher/courses/{course_id}/documents/{document_id}": "one of the teacher's notes",
    "/v1/teacher/courses/{course_id}/question-bank": "the teacher's problems",
    "/v1/teacher/courses/{course_id}/question-bank/generation-jobs/{job_id}": "a generation run",
    "/v1/teacher/courses/{course_id}/rubric": "the class's grading rules",
    "/v1/teacher/courses/{course_id}/sections": "sections and their rosters (directory information)",
    "/v1/teacher/courses/{course_id}/sections/{section_id}": "one section's roster (directory information)",
    "/v1/teacher/courses/{course_id}/sections/{section_id}/invites": "pending invites",
    "/v1/teacher/courses/{course_id}/setup-status": "course setup checklist",
    "/v1/teacher/courses/{course_id}/submissions-inbox": "per-homework counts",
    "/v1/teacher/courses/{course_id}/units": "the course's units",
    "/v1/teacher/courses/{course_id}/visibility": "what students can see",
    "/v1/teacher/drafts": "the teacher's unpublished homework",
    # Ben's call (open): each row names a student and whether their work
    # waits on the teacher, including "the understanding check is worth a
    # look". Not logged for now: it is the home page and carries no grade,
    # work or transcript.
    "/v1/teacher/needs-attention": "the teacher's to-do list: which work waits on them, no grades, work or transcripts",
    "/v1/teacher/rubric-sources": "the teacher's other classes' rules",
}


def _teacher_and_admin_reads() -> set[str]:
    paths = app.openapi()["paths"]
    return {p for p, ops in paths.items() if "get" in ops and ("/admin" in p or "/teacher" in p)}


def test_every_teacher_and_admin_read_is_classified() -> None:
    reads = _teacher_and_admin_reads()
    unclassified = reads - LOGGED - set(NOT_A_STUDENT_RECORD)
    assert not unclassified, (
        "New teacher/admin reads must be classified. If one returns a student's grades, "
        "work, photos, check results or AI call text, log it with log_student_record_access "
        f"and add it to LOGGED; otherwise add it to NOT_A_STUDENT_RECORD with why: {sorted(unclassified)}"
    )


def test_the_lists_name_only_real_routes_and_dont_overlap() -> None:
    reads = _teacher_and_admin_reads()
    assert not (LOGGED & set(NOT_A_STUDENT_RECORD))
    assert (LOGGED | set(NOT_A_STUDENT_RECORD)) <= reads, sorted((LOGGED | set(NOT_A_STUDENT_RECORD)) - reads)
