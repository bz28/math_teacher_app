"""Screenshot the review page's "haven't finished submitting" card.

Seeds a Period with five students: three whose reading is waiting on
them (two never reminded, one reminded 2 hours ago), one confirmed, one
not turned in. Standalone (not a durable test) — drives a
running stack:

    DATABASE_URL=... NEXT_PUBLIC_API_URL=http://localhost:8023/v1 \
    WEB_BASE=http://localhost:3123 .venv/bin/python -m scripts.capture_confirm_reminders

Writes docs/design/confirm-reminders-<SHOT_LABEL>.png, then presses
Nudge on the first student and writes ...-<SHOT_LABEL>-nudged.png.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from api.core.auth import create_access_token, create_refresh_token, hash_password
from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, AssignmentSection, Submission
from api.models.course import Course, CourseTeacher
from api.models.question_bank import QuestionBankItem
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.unit import Unit
from api.models.user import User
from tests.harness.browser import HarnessBrowser

WEB_BASE = os.environ.get("WEB_BASE", "http://localhost:3123").rstrip("/")
OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "design"
LABEL = os.environ.get("SHOT_LABEL", "after")


async def seed() -> dict[str, str]:
    now = datetime.now(UTC)
    async with get_session_factory()() as s:
        suffix = uuid.uuid4().hex[:6]
        school = School(
            name="Lincoln High", kind=SCHOOL_KIND_INDIVIDUAL,
            contact_name="Demo", contact_email=f"cr_{suffix}@t.com",
        )
        s.add(school)
        await s.flush()
        teacher = User(
            email=f"cr_teacher_{suffix}@t.com", password_hash=hash_password("x"),
            grade_level=12, role="teacher", name="Ms. Rivera", school_id=school.id,
        )
        s.add(teacher)
        await s.flush()
        course = Course(name="Algebra 1", subject="math", school_id=school.id)
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        unit = Unit(course_id=course.id, name="Linear equations", position=0)
        s.add(unit)
        section = Section(course_id=course.id, name="Period 2")
        s.add(section)
        await s.flush()
        assignment = Assignment(
            course_id=course.id, unit_ids=[unit.id], teacher_id=teacher.id,
            title="Two-step equations", type="homework", status="published",
            content={"problem_ids": []}, due_at=now + timedelta(days=1),
        )
        s.add(assignment)
        await s.flush()
        item = QuestionBankItem(
            course_id=course.id, unit_id=unit.id, originating_assignment_id=assignment.id,
            title="P1", question="Solve $2x + 3 = 11$", final_answer="$x = 4$",
            difficulty="medium", format="frq", status="approved",
        )
        s.add(item)
        await s.flush()
        assignment.content = {"problem_ids": [str(item.id)]}
        s.add(AssignmentSection(
            assignment_id=assignment.id, section_id=section.id,
            published_at=now, due_at=now + timedelta(days=1),
        ))
        students = {}
        for name in ["Avery Chen", "Maya Brooks", "Jordan Lee", "Sam Patel", "Riley Ortiz"]:
            u = User(
                email=f"cr_{name.split()[0].lower()}_{suffix}@school.edu",
                password_hash=hash_password("x"), grade_level=9, role="student", name=name,
            )
            s.add(u)
            await s.flush()
            s.add(SectionEnrollment(section_id=section.id, course_id=course.id, student_id=u.id))
            students[name] = u
        reading = {"confidence": 0.9, "steps": [], "final_answers": []}
        subs = {}
        for name, confirmed in [("Avery Chen", False), ("Maya Brooks", False), ("Jordan Lee", False), ("Sam Patel", True)]:
            sub = Submission(
                assignment_id=assignment.id, student_id=students[name].id,
                section_id=section.id, status="submitted", extraction=reading,
                submitted_at=now - timedelta(hours=3),
                extraction_confirmed_at=now - timedelta(hours=2) if confirmed else None,
            )
            s.add(sub)
            await s.flush()
            subs[name] = sub
        s.add(ActivityLog(
            actor_role="system", school_id=school.id, action="submission.reminder",
            target_type="submission", target_id=subs["Jordan Lee"].id,
            action_metadata={"kind": "auto", "delivered": True},
            performed_at=now - timedelta(hours=2),
        ))
        refresh = await create_refresh_token(s, teacher.id)
        await s.commit()
        return {
            "course_id": str(course.id),
            "assignment_id": str(assignment.id),
            "section_id": str(section.id),
            "access": create_access_token(str(teacher.id), "teacher"),
            "refresh": refresh,
        }


async def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    w = await seed()
    url = (
        f"{WEB_BASE}/school/teacher/courses/{w['course_id']}"
        f"/homework/{w['assignment_id']}/sections/{w['section_id']}/review"
    )
    print(f"URL: {url}")
    async with HarnessBrowser(WEB_BASE) as browser:
        async with browser.authed_page(w["access"], w["refresh"]) as page:
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.set_viewport_size({"width": 1440, "height": 900})
            await page.goto(url, wait_until="networkidle", timeout=90000)
            await page.get_by_text("finished submitting").wait_for(timeout=30000)
            await page.wait_for_timeout(1000)
            out = OUT_DIR / f"confirm-reminders-{LABEL}.png"
            await page.screenshot(path=str(out))
            print(f"  -> {out}")
            await page.get_by_role("button", name="Nudge", exact=True).first.click()
            await page.wait_for_timeout(2000)
            out = OUT_DIR / f"confirm-reminders-{LABEL}-nudged.png"
            await page.screenshot(path=str(out))
            print(f"  -> {out}")
            print(f"console errors: {errors}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
