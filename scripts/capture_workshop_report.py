"""Seed a Workshop question with a chat like the Dec 2026 report's, file
a real report from the Workshop page, and screenshot every surface it
touches: the Workshop header's report flag, the report dialog, the admin
inbox row, the report case view, and (blast radius) a plain sidebar
report's case view.

Standalone (not a durable test). Drives an already-running LOCAL stack:
    web WEB_BASE (default :3012), dashboard DASH_BASE (default :5183),
    API behind both, all on the same local database as DATABASE_URL.

    .venv/bin/python -m scripts.capture_workshop_report

No AI calls: the chat is seeded, and filing a report makes none.
Writes docs/design/workshop-report-*.png.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import make_url

from api.config import settings
from api.core.auth import create_access_token, create_refresh_token, hash_password
from api.core.geometry.renderer import render_figure_or_none
from api.database import get_session_factory
from api.models.assignment import Assignment
from api.models.course import Course, CourseTeacher
from api.models.question_bank import QuestionBankItem
from api.models.school import SCHOOL_KIND_INSTITUTIONAL, School
from api.models.teacher_report import TeacherReport
from api.models.unit import Unit
from api.models.user import User
from tests.harness.browser import HarnessBrowser

WEB_BASE = os.environ.get("WEB_BASE", "http://localhost:3012").rstrip("/")
DASH_BASE = os.environ.get("DASH_BASE", "http://localhost:5183").rstrip("/")
OUT_DIR = Path(__file__).resolve().parents[1] / "docs" / "design"
ADMIN_KEYS = {"access_key": "admin_access_token", "refresh_key": "admin_refresh_token"}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "db", ""}

SPEC: dict[str, Any] = {
    "type": "geometry", "shape": "construction",
    "points": {"A": [0, 3], "C": [8, -3], "B": [8, 3], "D": [0, -3], "E": [4, 0]},
    "segments": ["AC", "BD"],
    "angle_labels": {"AEB": "7x − 3", "BEC": "4x + 9"},
}


def _proposal(question: str, answer: str, *, svg: str | None = None) -> dict[str, Any]:
    return {
        "question": question,
        "final_answer": answer,
        "solution_steps": [
            {"title": "Linear pair", "description": "The two angles sum to $180^\\circ$."},
            {"title": "Solve", "description": f"So {answer}."},
        ],
        "figure_spec": SPEC,
        **({"figure_svg": svg} if svg else {}),
    }


def chat(svg: str | None) -> list[dict[str, Any]]:
    reply = ("I've rewritten the problem. To make sure the rewrite is correct, the solution steps "
             "and final answer below were re-derived independently rather than written by hand.")
    return [
        {"role": "teacher", "text": "Can you change this so x comes out to an integer?",
         "ts": "2026-12-06T23:36:30Z"},
        {"role": "ai", "text": reply, "ts": "2026-12-06T23:37:40Z", "discarded": True,
         "proposal": _proposal("$m\\angle AEB = (8x - 5)^\\circ$, $m\\angle BEC = (4x + 7)^\\circ$. Find $x$.",
                               "$x = \\dfrac{89}{6}$")},
        {"role": "teacher", "text": "That's still a fraction. I need x to be a whole number.",
         "ts": "2026-12-06T23:54:10Z"},
        {"role": "ai", "text": reply, "ts": "2026-12-06T23:55:12Z", "superseded": True,
         "proposal": _proposal("$m\\angle AEB = (9x + 7)^\\circ$, $m\\angle BEC = (4x + 3)^\\circ$. Find $x$.",
                               "$x = \\dfrac{170}{13}$")},
        {"role": "teacher", "text": "Still a fraction. Please make x an integer.",
         "ts": "2026-12-06T23:57:05Z"},
        {"role": "ai", "text": reply, "ts": "2026-12-06T23:58:08Z",
         "proposal": _proposal("$m\\angle AEB = (7x + 4)^\\circ$, $m\\angle BEC = (4x + 25)^\\circ$. Find $x$.",
                               "$x = \\dfrac{151}{11}$", svg=svg)},
    ]


async def seed() -> dict[str, str]:
    host = (make_url(settings.database_url).host or "").lower()
    if host not in _LOCAL_HOSTS:
        raise SystemExit(f"Refusing to run: DATABASE_URL points at {host!r}, not a local database.")
    svg = render_figure_or_none(SPEC)
    tag = uuid.uuid4().hex[:6]
    async with get_session_factory()() as s:
        school = School(name="Lincoln High", kind=SCHOOL_KIND_INSTITUTIONAL,
                        contact_name="Demo", contact_email=f"wsr_{tag}@s.com")
        s.add(school)
        await s.flush()
        teacher = User(email=f"wsr_t_{tag}@t.com", password_hash=hash_password("x"), grade_level=12,
                       role="teacher", name="Ms. Rivera", school_id=school.id)
        admin = User(email=f"wsr_a_{tag}@t.com", password_hash=hash_password("x"), grade_level=12,
                     role="admin", name="Founder")
        s.add_all([teacher, admin])
        await s.flush()
        course = Course(name="Geometry", subject="math", school_id=school.id)
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        unit = Unit(course_id=course.id, name="Unit 1 · Angles", position=0)
        s.add(unit)
        await s.flush()
        hw = Assignment(course_id=course.id, teacher_id=teacher.id, title="Geometry Unit 1 Quiz",
                        type="homework", status="draft", content={"problem_ids": []}, unit_ids=[unit.id])
        s.add(hw)
        await s.flush()
        item = QuestionBankItem(
            course_id=course.id, unit_id=unit.id, created_by_id=teacher.id, originating_assignment_id=hw.id,
            title="Vertical angles and linear pair — find angle measures",
            question=("$\\overline{AC}$ and $\\overline{BD}$ intersect at $E$. "
                      "$m\\angle AEB = (7x - 3)^\\circ$. $m\\angle BEC = (4x + 9)^\\circ$. "
                      "Find $x$, $m\\angle AEB$, and $m\\angle CED$."),
            solution_steps=[{"title": "Linear pair", "description": "$(7x-3)+(4x+9)=180$"},
                            {"title": "Solve", "description": "$11x = 174$"}],
            final_answer="$x = \\dfrac{174}{11},\\quad m\\angle AEB \\approx 107.7^\\circ$",
            difficulty="medium", status="pending", format="frq",
            figure_spec=SPEC, figure_svg=svg, chat_messages=chat(svg),
        )
        s.add(item)
        await s.flush()
        hw.content = {"problem_ids": [str(item.id)]}
        await s.flush()
        refresh = await create_refresh_token(s, teacher.id)
        await s.commit()
        # A plain sidebar report beside it, to show that view is unchanged.
        side = TeacherReport(teacher_id=teacher.id, teacher_name=teacher.name, teacher_email=teacher.email,
                             school_id=school.id, kind="confusing", note="Couldn't find where to set due dates.",
                             page_url=f"{WEB_BASE}/school/teacher/courses/{course.id}")
        s.add(side)
        await s.commit()
        return {
            "teacher": create_access_token(str(teacher.id), "teacher"), "teacher_refresh": refresh,
            "admin": create_access_token(str(admin.id), "admin"),
            "review_path": f"/school/teacher/courses/{course.id}/homework/{hw.id}/review",
            "sidebar_report_id": str(side.id), "teacher_id": str(teacher.id),
        }


async def _shot(page: Any, name: str, *, full: bool = False) -> None:
    out = OUT_DIR / f"workshop-report-{name}.png"
    await page.screenshot(path=str(out), full_page=full)
    print(f"  -> {out.relative_to(OUT_DIR.parents[1])}")


async def main() -> None:
    w = await seed()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    async with HarnessBrowser(WEB_BASE) as hb:
        async with hb.authed_page(w["teacher"], w["teacher_refresh"]) as page:
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.set_viewport_size({"width": 1440, "height": 1000})
            await page.goto(f"{WEB_BASE}{w['review_path']}", wait_until="networkidle", timeout=90000)
            await page.wait_for_timeout(2500)
            await _shot(page, "workshop-header")
            await page.get_by_role("button", name="Report a problem with this question").click()
            await page.wait_for_timeout(800)
            await _shot(page, "dialog")
            await page.get_by_role("radio", name="Something's broken").check()
            await page.get_by_placeholder("What were you trying to do").fill(
                "I tried to ask AI to change this problem to make the x-value an integer. "
                "I asked 3 times and each time it still gave a fraction.")
            await page.get_by_role("button", name="Send report").click()
            await page.wait_for_timeout(1500)
            await _shot(page, "dialog-sent")
            print(f"  teacher page errors: {errors or 'none'}")
        async with get_session_factory()() as s:
            report = (await s.execute(
                select(TeacherReport).where(TeacherReport.workshop_snapshot.is_not(None))
                .order_by(TeacherReport.created_at.desc()).limit(1)
            )).scalar_one()
            print(f"  filed: problem={report.problem_id} course={report.course_name} "
                  f"hw={report.assignment_title} chat={len(report.workshop_snapshot['chat'])}")
        async with hb.authed_page(w["admin"], w["admin"], **ADMIN_KEYS) as page:
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.set_viewport_size({"width": 1440, "height": 1000})
            await page.goto(f"{DASH_BASE}/reports?status=all", wait_until="networkidle")
            await page.wait_for_timeout(1000)
            await _shot(page, "inbox")
            await page.goto(f"{DASH_BASE}/reports/{report.id}", wait_until="networkidle")
            await page.wait_for_timeout(1500)
            await _shot(page, "case-view", full=True)
            await page.goto(f"{DASH_BASE}/reports/{w['sidebar_report_id']}", wait_until="networkidle")
            await page.wait_for_timeout(1000)
            await _shot(page, "case-view-sidebar-unchanged")
            print(f"  admin page errors: {errors or 'none'}")


if __name__ == "__main__":
    asyncio.run(main())
