"""Screenshot the review page for a homework whose only student-flagged
reading has been graded, approved and published.

Before: the settled row still sat under "Needs your eyes · 1", the header
said "1 needs your eyes" and the Flagged chip read 1 — so the review page
kept saying a finished submission needed review (teacher report c5fb1569).
After: the row files with the rest, nothing reads as flagged.

    WEB_BASE=http://localhost:3061 .venv/bin/python -m scripts.capture_reading_flag_settled [--before]

Writes docs/design/reading-flag-settled-{before,after}.png. No AI calls.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from api.core.auth import create_access_token, create_refresh_token, hash_password
from api.database import get_session_factory
from api.models.assignment import Assignment, AssignmentSection, Submission, SubmissionGrade
from api.models.course import Course, CourseTeacher
from api.models.question_bank import QuestionBankItem
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.unit import Unit
from api.models.user import User
from tests.harness.browser import HarnessBrowser

WEB_BASE = os.environ.get("WEB_BASE", "http://localhost:3061").rstrip("/")
OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "design"
STUDENTS = ["Alex Kim", "Jordan Lee", "Riley Park"]


async def seed() -> dict[str, Any]:
    suffix = uuid.uuid4().hex[:6]
    now = datetime.now(UTC)
    async with get_session_factory()() as s:
        school = School(
            name="Lincoln High", kind=SCHOOL_KIND_INDIVIDUAL,
            contact_name="Demo", contact_email=f"rf_{suffix}@t.com",
        )
        s.add(school)
        await s.flush()
        teacher = User(
            email=f"rf_teacher_{suffix}@t.com", password_hash=hash_password("x"),
            grade_level=12, role="teacher", name="Ms. Rivera", school_id=school.id,
        )
        s.add(teacher)
        await s.flush()
        course = Course(name="Geometry", subject="math", school_id=school.id)
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        unit = Unit(course_id=course.id, name="Unit 1", position=0)
        s.add(unit)
        await s.flush()
        section = Section(course_id=course.id, name="Period 2")
        s.add(section)
        await s.flush()
        hw = Assignment(
            course_id=course.id, unit_ids=[unit.id], teacher_id=teacher.id,
            title="Geometry Unit 1 Quiz", type="homework", status="published",
            content={"problem_ids": []}, due_at=now - timedelta(days=2),
            integrity_check_enabled=False, ai_grading_enabled=True,
        )
        s.add(hw)
        await s.flush()
        item = QuestionBankItem(
            course_id=course.id, unit_id=unit.id, originating_assignment_id=hw.id,
            title="P1", question="Find $BC$ if $AB = 9$ and $AC = 26$.", final_answer="$17$",
            difficulty="medium", format="frq", status="approved",
        )
        s.add(item)
        await s.flush()
        hw.content = {"problem_ids": [str(item.id)]}
        s.add(AssignmentSection(assignment_id=hw.id, section_id=section.id, published_at=now))

        ids: dict[str, str] = {}
        for i, name in enumerate(STUDENTS):
            u = User(
                email=f"{name.split()[0].lower()}_{suffix}@school.edu",
                password_hash=hash_password("x"), grade_level=9,
                role="student", name=name, school_id=school.id,
            )
            s.add(u)
            await s.flush()
            s.add(SectionEnrollment(section_id=section.id, course_id=course.id, student_id=u.id))
            sub = Submission(
                assignment_id=hw.id, student_id=u.id, section_id=section.id,
                status="submitted", submitted_at=now - timedelta(days=3),
                extraction={
                    "confidence": 0.9, "visual_work": [],
                    "steps": [{"problem_position": 1, "step_num": 1, "latex": "9 + x = 26", "plain_english": ""}],
                    "final_answers": [{"problem_position": 1, "answer_latex": "BC = 17", "answer_plain": ""}],
                },
                extraction_confirmed_at=None if i == 0 else now - timedelta(days=3),
                # Alex said the reader got their work wrong; the teacher
                # graded it from the photo, approved and published.
                extraction_flagged_at=now - timedelta(days=3) if i == 0 else None,
            )
            s.add(sub)
            await s.flush()
            entry = {"problem_id": str(item.id), "score_status": "full", "percent": 100.0,
                     "confidence": None, "feedback": "", "deductions": []}
            s.add(SubmissionGrade(
                submission_id=sub.id, ai_score=None if i == 0 else 100.0,
                ai_breakdown=None if i == 0 else {"grades": [entry]},
                final_score=100.0, breakdown=[entry],
                graded_at=now - timedelta(days=1), reviewed_at=now - timedelta(days=1),
                reviewed_by=teacher.id, grade_published_at=now - timedelta(hours=20),
                published_final_score=100.0, published_breakdown=[entry],
            ))
            ids[name.split()[0].lower()] = str(u.id)
        teacher_refresh = await create_refresh_token(s, teacher.id)
        await s.commit()
    return {
        "course_id": str(course.id), "hw_id": str(hw.id), "section_id": str(section.id),
        "teacher_access": create_access_token(str(teacher.id), "teacher"),
        "teacher_refresh": teacher_refresh, "students": ids,
    }


async def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    name = "before" if "--before" in sys.argv else "after"
    w = await seed()
    url = (
        f"{WEB_BASE}/school/teacher/courses/{w['course_id']}/homework/{w['hw_id']}"
        f"/sections/{w['section_id']}/review?student={w['students']['jordan']}"
    )
    async with HarnessBrowser(WEB_BASE) as browser:
        async with browser.authed_page(w["teacher_access"], w["teacher_refresh"]) as page:
            await page.set_viewport_size({"width": 1440, "height": 900})
            await page.goto(url, wait_until="networkidle", timeout=60000)
            await page.wait_for_timeout(2000)
            await page.screenshot(path=str(OUT_DIR / f"reading-flag-settled-{name}.png"))
    print(f"wrote reading-flag-settled-{name}.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
