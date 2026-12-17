"""Screenshot the student practice surfaces, end to end on the real web app.

Seeds one student in one class with three published practice sets: one
untouched (New), one with walkthroughs only (Try the problems), and one
practiced (Done, 4 of 5 first try). No AI calls: activity rows are written
straight to practice_activity. Then drives the app at desktop and phone
widths:

  dashboard            the Today dashboard (Practice card)
  course-practice      the course page on its Practice tab (tab count, chips)
  course-homework      the course page's Homework tab (blast radius)
  wrong                a practice run after one wrong pick
  wrong-hint           the same, with "See how to start" opened
  correct              a correct pick (choices stay, ✓ on the pick)
  learn                Learn mode on a set (blast radius, unchanged)

    WEB_BASE=http://localhost:3061 .venv/bin/python -m scripts.capture_student_practice [prefix]

Writes docs/design/<prefix>-*.png (prefix default: student-practice).
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from api.core.auth import create_access_token, create_refresh_token, hash_password
from api.database import get_session_factory
from api.models.assignment import Assignment, AssignmentSection
from api.models.course import Course, CourseTeacher
from api.models.practice_activity import PracticeActivity
from api.models.question_bank import QuestionBankItem
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.unit import Unit
from api.models.user import User
from tests.harness.browser import HarnessBrowser

WEB = os.environ.get("WEB_BASE", "http://localhost:3061")
PREFIX = sys.argv[1] if len(sys.argv) > 1 else "student-practice"
OUT = Path("docs/design")

SPECS = [
    ("Lines $\\ell_1: y = 2x + 3$ and $\\ell_2$ are parallel. Which equation could be $\\ell_2$?",
     "$y = 2x - 5$", ["$y = -2x + 3$", "$y = -\\tfrac12 x + 1$", "$y = \\tfrac12 x - 5$"]),
    ("Find the slope of a line perpendicular to $3x - 4y = 12$.",
     "$-\\tfrac43$", ["$\\tfrac34$", "$-\\tfrac34$", "$\\tfrac43$"]),
    ("Find the distance between the parallel lines $3x - 4y = 6$ and $3x - 4y = -9$.",
     "$3$", ["$15$", "$\\tfrac{3}{5}$", "$5$"]),
    ("Write the equation of the line through $(2, -1)$ perpendicular to $y = \\tfrac12 x + 4$.",
     "$y = -2x + 3$", ["$y = 2x - 5$", "$y = -2x - 5$", "$y = \\tfrac12 x - 2$"]),
    ("Are the lines $y = 3x + 1$ and $6x - 2y = 4$ parallel, perpendicular, or neither?",
     "Parallel", ["Perpendicular", "Neither", "The same line"]),
]
STEPS = [
    {"title": "Identify the slope", "description": "Parallel lines share a slope. $\\ell_1$ has slope $m = 2$."},
    {"title": "Check each option",
     "description": "Only an equation with slope $2$ and a different intercept is parallel (not the same line)."},
    {"title": "Answer", "description": "$y = 2x - 5$ has slope $2$ and intercept $-5 \\ne 3$, so it is parallel."},
]


async def seed() -> tuple[uuid.UUID, uuid.UUID, str, str]:
    sfx = uuid.uuid4().hex[:6]
    now = datetime.now(UTC)
    async with get_session_factory()() as s:
        school = School(name="Lincoln High", kind=SCHOOL_KIND_INDIVIDUAL,
                        contact_name="Demo", contact_email=f"pr_{sfx}@t.com")
        s.add(school)
        await s.flush()
        teacher = User(email=f"pr_t_{sfx}@t.com", password_hash=hash_password("x"), grade_level=12,
                       role="teacher", name="Ms. Rivera", school_id=school.id)
        # tours_seen keeps the first-run tour from covering the dashboard.
        student = User(email=f"pr_s_{sfx}@t.com", password_hash=hash_password("x"), grade_level=10,
                       role="student", name="Alex Kim", school_id=school.id, tours_seen=["student"])
        s.add_all([teacher, student])
        await s.flush()
        course = Course(name="Geometry Honors", subject="math", school_id=school.id)
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        unit = Unit(course_id=course.id, name="Parallel & Perpendicular Lines", position=0)
        section = Section(course_id=course.id, name="Section 1")
        s.add_all([unit, section])
        await s.flush()
        s.add(SectionEnrollment(section_id=section.id, course_id=course.id, student_id=student.id))

        sets = (
            ("Parallel & Perpendicular Lines", 5, "practiced", 6),
            ("Angle Pairs Practice", 4, "learned", 3),
            ("Unit 6 Practice", 4, "new", 1),
        )
        new_id = None
        for title, n, state, days_ago in sets:
            a = Assignment(course_id=course.id, unit_ids=[unit.id], teacher_id=teacher.id, title=title,
                           type="practice", status="published", content={"problem_ids": []})
            s.add(a)
            await s.flush()
            items = []
            for i, (q, ans, d) in enumerate(SPECS[:n]):
                it = QuestionBankItem(course_id=course.id, unit_id=unit.id, originating_assignment_id=a.id,
                                      title=f"P{i + 1}", question=q, final_answer=ans, distractors=d,
                                      solution_steps=STEPS, difficulty="medium", format="mcq", status="approved")
                s.add(it)
                items.append(it)
            await s.flush()
            a.content = {"problem_ids": [str(it.id) for it in items]}
            s.add(AssignmentSection(assignment_id=a.id, section_id=section.id,
                                    published_at=now - timedelta(days=days_ago)))
            if state == "practiced":
                for i, it in enumerate(items):
                    s.add(PracticeActivity(student_id=student.id, section_id=section.id, practice_assignment_id=a.id,
                                           bank_item_id=it.id, mode="practice",
                                           outcome="first_try" if i != 2 else "retry",
                                           tutor_message_count=0, created_at=now - timedelta(days=1)))
            elif state == "learned":
                s.add(PracticeActivity(student_id=student.id, section_id=section.id, practice_assignment_id=a.id,
                                       bank_item_id=items[0].id, mode="learn", outcome="completed",
                                       tutor_message_count=0, created_at=now - timedelta(hours=20)))
            else:
                new_id = a.id
        rt = await create_refresh_token(s, student.id)
        await s.commit()
        assert new_id is not None
        return course.id, new_id, create_access_token(str(student.id), "student"), rt


async def pick(page, fragment: str) -> None:  # type: ignore[no-untyped-def]
    """Click the choice whose text contains `fragment` (spaces ignored)."""
    choices = page.locator("main button")
    for i in range(await choices.count()):
        t = (await choices.nth(i).inner_text()).replace(" ", "").replace("−", "-")
        if fragment in t:
            await choices.nth(i).click()
            return
    raise RuntimeError(f"no choice with {fragment!r}")


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cid, pid, tok, rt = await seed()
    set_url = f"/school/student/courses/{cid}/practice/{pid}"
    async with HarnessBrowser(WEB) as b:
        for vp, w, h in (("desktop", 1440, 900), ("phone", 390, 844)):
            async with b.authed_page(tok, rt) as page:
                await page.set_viewport_size({"width": w, "height": h})

                async def shot(name: str) -> None:
                    p = OUT / f"{PREFIX}-{name}-{vp}.png"
                    await page.screenshot(path=str(p), full_page=True)
                    print(p)

                await page.goto(WEB + "/school/student")
                await page.wait_for_timeout(3000)
                await shot("dashboard")
                await page.goto(WEB + f"/school/student/courses/{cid}?tab=practice")
                await page.wait_for_timeout(2500)
                await shot("course-practice")
                await page.goto(WEB + f"/school/student/courses/{cid}")
                await page.wait_for_timeout(2000)
                await shot("course-homework")

                await page.goto(WEB + set_url)
                await page.wait_for_timeout(2500)
                await page.get_by_role("button", name="Practice").first.click()
                await page.wait_for_timeout(1200)
                await pick(page, "-2x+3")
                await page.wait_for_timeout(800)
                await shot("wrong")
                hint = page.get_by_role("button", name="See how to start")
                if await hint.count():
                    await hint.click()
                    await page.wait_for_timeout(600)
                    await shot("wrong-hint")
                await pick(page, "2x-5")
                await page.wait_for_timeout(800)
                await shot("correct")

                await page.goto(WEB + set_url)
                await page.wait_for_timeout(2500)
                await page.get_by_role("button", name="Learn").first.click()
                await page.wait_for_timeout(1500)
                await shot("learn")


if __name__ == "__main__":
    asyncio.run(main())
