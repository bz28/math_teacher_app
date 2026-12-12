"""A student's progress on practice sets: the course Practice list's
badges and the dashboard's "Practice waiting" card.

Pure fold (`summarize`) tested directly; the two endpoints end-to-end on
the shared `world` fixture.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select, update

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.assignment import AssignmentSection
from api.models.question_bank import QuestionBankItem
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User
from api.services.student_practice_progress import summarize
from tests.conftest import auth_headers as _auth
from tests.test_school_student_practice_tab import _publish_linked_practice

# ── summarize (pure) ──

A, B, C = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
T1 = datetime(2026, 12, 1, 12, tzinfo=UTC)
T2 = T1 + timedelta(hours=1)


def test_a_set_with_no_activity_is_new() -> None:
    assert summarize([A], [])[A].status == "new"


def test_walkthroughs_only_is_learned_not_practiced() -> None:
    p = summarize([A], [(A, "learn", "completed", T1)])[A]
    assert p.status == "learned"
    assert p.last_run_total is None


def test_the_latest_run_is_the_one_counted() -> None:
    rows = [
        # Run 1: 0 of 2 first try.
        (A, "practice", "retry", T1), (A, "practice", "revealed", T1),
        # Run 2, an hour later: 2 of 2.
        (A, "practice", "first_try", T2), (A, "practice", "first_try", T2),
        (A, "learn", "completed", T2),
    ]
    p = summarize([A], rows)[A]
    assert (p.status, p.last_run_first_try, p.last_run_total) == ("practiced", 2, 2)


def test_each_set_is_summarized_on_its_own() -> None:
    rows = [(A, "practice", "first_try", T1), (B, "learn", None, T1)]
    out = summarize([A, B, C], rows)
    assert [out[x].status for x in (A, B, C)] == ["practiced", "learned", "new"]


# ── endpoints ──

async def _post(client: AsyncClient, world: dict[str, Any], p: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    r = await client.post(
        f"/v1/school/student/practice/{p['practice_id']}/activity",
        json=rows, headers=_auth(world["student_token"]),
    )
    assert r.status_code == 200, r.text


async def _list(client: AsyncClient, world: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
    r = await client.get(
        f"/v1/school/student/courses/{p['course_id']}/practice",
        headers=_auth(world["student_token"]),
    )
    assert r.status_code == 200, r.text
    (row,) = r.json()
    return row


async def _waiting(client: AsyncClient, world: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get("/v1/school/student/dashboard", headers=_auth(world["student_token"]))
    assert r.status_code == 200, r.text
    return r.json()["practice_waiting"]


async def test_practice_list_reports_new_then_learned_then_the_last_run(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    p = await _publish_linked_practice(world)
    item = str(p["variation_id"])

    row = await _list(client, world, p)
    assert (row["status"], row["last_run_first_try"], row["last_run_total"]) == ("new", None, None)

    await _post(client, world, p, [{"bank_item_id": item, "mode": "learn", "outcome": "completed"}])
    assert (await _list(client, world, p))["status"] == "learned"

    await _post(client, world, p, [{"bank_item_id": item, "mode": "practice", "outcome": "revealed"}])
    await _post(client, world, p, [{"bank_item_id": item, "mode": "practice", "outcome": "first_try"}])
    row = await _list(client, world, p)
    assert (row["status"], row["last_run_first_try"], row["last_run_total"]) == ("practiced", 1, 1)


async def test_dashboard_lists_waiting_practice_until_it_is_practiced(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    p = await _publish_linked_practice(world)
    waiting = await _waiting(client, world)
    assert [w["assignment_id"] for w in waiting] == [str(p["practice_id"])]
    w = waiting[0]
    assert w["status"] == "new"
    assert w["problem_count"] == 1
    assert w["course_id"] == str(p["course_id"])
    assert w["title"] == p["practice_title"]

    # Reading the walkthroughs isn't practicing: it stays, marked learned.
    await _post(client, world, p, [{"bank_item_id": str(p["variation_id"]), "mode": "learn", "outcome": "completed"}])
    assert [w["status"] for w in await _waiting(client, world)] == ["learned"]

    await _post(client, world, p, [{"bank_item_id": str(p["variation_id"]), "mode": "practice", "outcome": "retry"}])
    assert await _waiting(client, world) == []


async def test_dashboard_skips_old_drafted_unassigned_and_empty_sets(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    old = await _publish_linked_practice(world)
    async with get_session_factory()() as s:
        await s.execute(
            update(AssignmentSection)
            .where(AssignmentSection.assignment_id == old["practice_id"])
            .values(published_at=datetime.now(UTC) - timedelta(days=30))
        )
        await s.commit()
    await _publish_linked_practice(world, status_value="draft")
    await _publish_linked_practice(world, attach_to_section=False)
    empty = await _publish_linked_practice(world)
    async with get_session_factory()() as s:
        await s.execute(
            update(QuestionBankItem)
            .where(QuestionBankItem.id == empty["variation_id"])
            .values(status="pending")
        )
        await s.commit()

    assert await _waiting(client, world) == []


async def test_another_students_activity_doesnt_count(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """Progress is the caller's own: a classmate's finished run doesn't
    mark the set practiced for this student."""
    p = await _publish_linked_practice(world)
    async with get_session_factory()() as s:
        section_id = (await s.execute(
            select(AssignmentSection.section_id)
            .where(AssignmentSection.assignment_id == p["practice_id"])
        )).scalar_one()
        mate = User(email=f"mate_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                    grade_level=8, role="student", name="Mate")
        s.add(mate)
        await s.flush()
        s.add(SectionEnrollment(section_id=section_id, course_id=p["course_id"], student_id=mate.id))
        await s.commit()
    r = await client.post(
        f"/v1/school/student/practice/{p['practice_id']}/activity",
        json=[{"bank_item_id": str(p["variation_id"]), "mode": "practice", "outcome": "first_try"}],
        headers=_auth(create_access_token(str(mate.id), "student")),
    )
    assert r.status_code == 200, r.text

    assert (await _list(client, world, p))["status"] == "new"
    assert [w["status"] for w in await _waiting(client, world)] == ["new"]
