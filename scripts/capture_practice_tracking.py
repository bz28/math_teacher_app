"""Seed a class's practice funnel and screenshot what reads it.

Standalone, $0 — drives a running local stack and never calls a model:

    WEB_BASE=http://localhost:3411 DASH_BASE=http://localhost:5411 \\
        .venv/bin/python -m scripts.capture_practice_tracking

Builds on `capture_insights_reteach.seed()` (Lincoln High, Ms. Rivera's
Algebra I). Period 1 is sent "[Practice] Solving by Substitution": 19 of
25 open it, 14 start, 11 finish; 3 leave after one problem. The next
homework on the unit, "Elimination Method", is graded and approved; 7
of the finishers practiced before turning it in. A second set, sent
yesterday, has no homework after it yet.

Then, live in the browser, a student who only opened the set starts a
run, answers one problem and leaves — and the script checks the row and
the start event landed without a finish, which is the drop-off the
change exists to see.

Shots land in docs/design/practice-tracking-<shot>.png:
  admin    — the dashboard's Practice page
  teacher  — the live set's "Who practiced" panel (counts unchanged in kind)
  runner   — the student mid-run, right after answering problem 1
  history  — that student's practice history after leaving
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.engine import make_url

from api.config import settings
from api.core.auth import create_access_token, create_refresh_token, hash_password
from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, AssignmentSection
from api.models.course import Course
from api.models.practice_activity import PracticeActivity
from api.models.question_bank import QuestionBankItem
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User
from scripts.capture_insights_reteach import seed
from tests.harness.browser import HarnessBrowser

WEB_BASE = os.environ.get("WEB_BASE", "http://localhost:3411").rstrip("/")
DASH_BASE = os.environ.get("DASH_BASE", "http://localhost:5411").rstrip("/")
OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "design"


def _assert_local() -> None:
    host = (make_url(settings.database_url).host or "").lower()
    if host not in {"localhost", "127.0.0.1", "::1", ""}:
        raise SystemExit(f"Refusing to run: DATABASE_URL points at {host!r}, not a local database.")


async def _funnel(w: dict[str, str]) -> dict[str, str]:
    now = datetime.now(UTC)
    live = uuid.UUID(w["live"])
    async with get_session_factory()() as s:
        course = (await s.execute(select(Course).where(Course.id == uuid.UUID(w["course"])))).scalar_one()
        p1 = uuid.UUID(w["p1"])
        roster = list((await s.execute(
            select(User).join(SectionEnrollment, SectionEnrollment.student_id == User.id)
            .where(SectionEnrollment.section_id == p1).order_by(User.email)
        )).scalars().all())
        # Seeded order: the first 11 practiced (insights seed).
        roster.sort(key=lambda u: int(u.email.split("_")[0][1:]))
        items = list((await s.execute(
            select(QuestionBankItem).where(QuestionBankItem.originating_assignment_id == live)
            .order_by(QuestionBankItem.created_at)
        )).scalars().all())
        answers = [("(9, 5)", ["(5, 9)", "(10, 4)", "(7, 7)"]), ("(2, 6)", ["(6, 2)", "(2, 4)", "(3, 5)"]),
                   ("(4, 1)", ["(1, 4)", "(4, -1)", "(3, 2)"])]
        for it, (a, ds) in zip(items, answers, strict=False):
            it.final_answer, it.distractors = a, ds
            it.solution_steps = [{"title": "Substitute", "description": "Replace one variable."}]

        def log(u: User, action: str, at: datetime, meta: dict[str, object]) -> None:
            s.add(ActivityLog(actor_user_id=u.id, actor_role="student", school_id=course.school_id,
                              action=action, target_type="assignment", target_id=live,
                              action_metadata={**meta, "is_preview": False}, performed_at=at))

        # The 11 finishers: one run each. 7 practiced before Elimination was
        # turned in (3 days ago), 4 after.
        for i, u in enumerate(roster[:11]):
            at = now - timedelta(days=3, hours=12) if i < 7 else now - timedelta(days=1)
            run = uuid.uuid4()
            await s.execute(update(PracticeActivity).where(
                PracticeActivity.student_id == u.id, PracticeActivity.practice_assignment_id == live,
            ).values(run_id=run, created_at=at))
            n = len(items)
            log(u, "practice.open", at - timedelta(minutes=2), {})
            log(u, "practice.start", at - timedelta(minutes=1), {"mode": "practice", "run_id": str(run),
                                                                  "problem_count": n, "section_id": str(p1)})
            log(u, "practice.finish", at, {"mode": "practice", "run_id": str(run),
                                          "problem_count": n, "section_id": str(p1)})
        # 3 who left after the first problem.
        for u in roster[11:14]:
            at, run = now - timedelta(days=2), uuid.uuid4()
            s.add(PracticeActivity(student_id=u.id, section_id=p1, practice_assignment_id=live,
                                   bank_item_id=items[0].id, run_id=run, mode="practice",
                                   outcome="revealed", created_at=at))
            log(u, "practice.open", at - timedelta(minutes=2), {})
            log(u, "practice.start", at - timedelta(minutes=1), {"mode": "practice", "run_id": str(run),
                                                                  "problem_count": len(items),
                                                                  "section_id": str(p1)})
        # 5 who only opened it; the first of them drives the browser below.
        for u in roster[14:19]:
            log(u, "practice.open", now - timedelta(days=2), {})

        # A second set, sent yesterday: nothing on the unit is due after it.
        src = (await s.execute(select(Assignment).where(Assignment.id == uuid.UUID(w["elim"])))).scalar_one()
        fresh = Assignment(course_id=src.course_id, unit_ids=list(src.unit_ids), teacher_id=src.teacher_id,
                           title="[Practice] Elimination Method", type="practice", status="published",
                           source_homework_id=src.id, content={"problem_ids": []})
        s.add(fresh)
        await s.flush()
        s.add(AssignmentSection(assignment_id=fresh.id, section_id=p1, published_at=now - timedelta(days=1)))
        s.add(QuestionBankItem(course_id=src.course_id, unit_id=src.unit_ids[0], originating_assignment_id=fresh.id,
                               title="Elimination", question="Solve by elimination: $x + y = 10$, $x - y = 2$.",
                               final_answer="(6, 4)", distractors=["(4, 6)", "(5, 5)", "(8, 2)"],
                               status="approved", source="practice"))
        for u in roster[:4]:
            s.add(ActivityLog(actor_user_id=u.id, actor_role="student", school_id=course.school_id,
                              action="practice.open", target_type="assignment", target_id=fresh.id,
                              action_metadata={"is_preview": False}, performed_at=now - timedelta(hours=20)))

        admin = User(email=f"ops_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                     grade_level=12, role="admin", name="Ops")
        s.add(admin)
        await s.flush()
        driver = roster[14]
        student_refresh = await create_refresh_token(s, driver.id)
        await s.commit()
        return {
            "admin": create_access_token(str(admin.id), "admin"),
            "student_id": str(driver.id),
            "student_access": create_access_token(str(driver.id), "student"),
            "student_refresh": student_refresh,
        }


async def _student_trace(student_id: str, live: str) -> tuple[int, list[str]]:
    async with get_session_factory()() as s:
        rows = (await s.execute(select(PracticeActivity).where(
            PracticeActivity.student_id == uuid.UUID(student_id),
            PracticeActivity.practice_assignment_id == uuid.UUID(live),
        ))).scalars().all()
        actions = (await s.execute(select(ActivityLog.action).where(
            ActivityLog.actor_user_id == uuid.UUID(student_id), ActivityLog.target_id == uuid.UUID(live),
        ).order_by(ActivityLog.performed_at))).scalars().all()
    return len(rows), list(actions)


async def main() -> int:
    _assert_local()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    w = await seed()
    t = await _funnel(w)
    errors: list[str] = []

    async with HarnessBrowser(DASH_BASE) as hb:
        async with hb.authed_page(t["admin"], t["admin"], access_key="admin_access_token",
                                  refresh_key="admin_refresh_token") as page:
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.set_viewport_size({"width": 1440, "height": 900})
            await page.goto(f"{DASH_BASE}/practice", wait_until="networkidle")
            await page.wait_for_selector(".prx-funnel", timeout=30000)
            await page.screenshot(path=str(OUT_DIR / "practice-tracking-admin.png"), full_page=True)

    async with HarnessBrowser(WEB_BASE) as browser:
        async with browser.authed_page(w["access"], w["refresh"]) as page:
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.set_viewport_size({"width": 1440, "height": 900})
            await page.goto(f"{WEB_BASE}/school/teacher/courses/{w['course']}/homework/{w['live']}",
                            wait_until="networkidle", timeout=90000)
            panel = page.locator('section[aria-label="Who practiced"]')
            await panel.wait_for(timeout=30000)
            await panel.screenshot(path=str(OUT_DIR / "practice-tracking-teacher.png"))

        async with browser.authed_page(t["student_access"], t["student_refresh"]) as page:
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.set_viewport_size({"width": 1280, "height": 860})
            await page.goto(f"{WEB_BASE}/school/student/courses/{w['course']}/practice/{w['live']}",
                            wait_until="networkidle", timeout=90000)
            await page.get_by_role("button", name="Practice", exact=False).first.click()
            await page.get_by_text("(5, 9)").first.click()  # wrong
            await page.wait_for_timeout(400)
            await page.get_by_text("(9, 5)").first.click()  # then right: a retry
            await page.wait_for_timeout(1500)
            await page.screenshot(path=str(OUT_DIR / "practice-tracking-runner.png"), full_page=True)
            mid = await _student_trace(t["student_id"], w["live"])
            print(f"  mid-run: {mid[0]} practice row(s); log: {mid[1]}")
            # ...and the student leaves without finishing.
            await page.goto(f"{WEB_BASE}/school/student/practice-history", wait_until="networkidle", timeout=90000)
            await page.wait_for_timeout(1500)
            await page.screenshot(path=str(OUT_DIR / "practice-tracking-history.png"), full_page=True)

    rows, actions = await _student_trace(t["student_id"], w["live"])
    print(f"  after leaving: {rows} practice row(s); log: {actions}")
    ok = rows == 1 and actions.count("practice.start") == 1 and "practice.finish" not in actions
    for e in errors:
        print(f"  page error: {e}")
    print("✓ abandoned run recorded" if ok else "✗ abandoned run NOT recorded as expected")
    return 0 if ok and not errors else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
