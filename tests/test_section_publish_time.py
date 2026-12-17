"""AssignmentSection.published_at is when the section got the assignment.

A draft's sections carry no stamp; Publish stamps them; a republish keeps
the first stamp. The real clone → approve → publish path is driven through
the API (generation mocked, no AI calls), and pa1000110's backfill SQL is
run on seeded rows shaped like prod's (Dec 2026 dry run, PR body).
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy import select, text, update

from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, AssignmentSection
from api.models.question_bank import QuestionBankItem
from api.models.section import Section
from tests.conftest import auth_headers as _auth
from tests.test_teacher_clone_practice import _course_id_for, _link_teacher_to_course

_PATH = Path(__file__).resolve().parent.parent / "api/alembic/versions/pa1000110_section_publish_time.py"
_spec = importlib.util.spec_from_file_location("pa1000110", _PATH)
assert _spec and _spec.loader
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


async def _stamps(assignment_id: Any) -> list[datetime | None]:
    async with get_session_factory()() as s:
        return list((await s.execute(
            select(AssignmentSection.published_at)
            .where(AssignmentSection.assignment_id == assignment_id)
            .order_by(AssignmentSection.id)
        )).scalars().all())


async def _clone_draft_practice(client: AsyncClient, world: dict[str, Any]) -> uuid.UUID:
    """Clone the world's homework as practice through the route, then
    approve one version, as the review queue would."""
    course_id = await _course_id_for(world["assignment_id"])
    await _link_teacher_to_course(world["teacher_id"], course_id)
    with patch("api.routes.teacher_assignment_copies.schedule_generation_job"):
        r = await client.post(
            f"/v1/teacher/courses/{course_id}/assignments/{world['assignment_id']}/clone-as-practice",
            headers=_auth(world["teacher_token"]),
        )
    assert r.status_code == 201, r.text
    practice_id = uuid.UUID(r.json()["id"])
    async with get_session_factory()() as s:
        s.add(QuestionBankItem(
            course_id=course_id, unit_id=world["unit_id"], originating_assignment_id=practice_id,
            title="v1", question="Solve x + 1 = 3.", final_answer="$x = 2$",
            solution_steps=[{"title": "Isolate", "description": "Subtract 1."}, {"description": "x = 2"}],
            distractors=["x=1", "x=3", "x=4"], status="approved", source="practice",
            parent_question_id=world["primary_id"],
        ))
        await s.commit()
    return practice_id


async def test_clone_then_publish_stamps_the_publish_time_and_reaches_the_dashboard(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    practice_id = await _clone_draft_practice(client, world)
    # Drafted a month ago: the set is new to students the day it's published.
    async with get_session_factory()() as s:
        await s.execute(
            update(Assignment).where(Assignment.id == practice_id)
            .values(created_at=datetime.now(UTC) - timedelta(days=30))
        )
        await s.commit()
    assert await _stamps(practice_id) == [None]

    before = datetime.now(UTC)
    r = await client.post(f"/v1/teacher/assignments/{practice_id}/publish", headers=_auth(world["teacher_token"]))
    assert r.status_code == 200, r.text
    [stamp] = await _stamps(practice_id)
    assert stamp is not None and stamp >= before - timedelta(seconds=1)

    r = await client.get("/v1/school/student/dashboard", headers=_auth(world["student_token"]))
    assert r.status_code == 200, r.text
    assert str(practice_id) in [p["assignment_id"] for p in r.json()["practice_waiting"]]


async def test_draft_sections_wait_for_publish_and_a_republish_keeps_the_first_stamp(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    practice_id = await _clone_draft_practice(client, world)
    headers = _auth(world["teacher_token"])
    section_id = (await _section_of(world["assignment_id"]))
    async with get_session_factory()() as s:
        period_5 = Section(course_id=await _course_id_in(s, world["assignment_id"]), name="Period 5")
        s.add(period_5)
        await s.commit()
    # The section picker on a draft adds Period 5: attached, not yet live.
    r = await client.post(
        f"/v1/teacher/assignments/{practice_id}/sections", headers=headers,
        json={"section_ids": [str(section_id), str(period_5.id)]},
    )
    assert r.status_code == 200, r.text
    assert await _stamps(practice_id) == [None, None]

    assert (await client.post(f"/v1/teacher/assignments/{practice_id}/publish", headers=headers)).status_code == 200
    first = await _stamps(practice_id)
    assert len(first) == 2 and all(first)
    assert (await client.post(f"/v1/teacher/assignments/{practice_id}/unpublish", headers=headers)).status_code == 200
    assert (await client.post(f"/v1/teacher/assignments/{practice_id}/publish", headers=headers)).status_code == 200
    assert await _stamps(practice_id) == first


async def _section_of(assignment_id: Any) -> uuid.UUID:
    async with get_session_factory()() as s:
        return (await s.execute(
            text("SELECT section_id FROM assignment_sections WHERE assignment_id=:a LIMIT 1"), {"a": assignment_id},
        )).scalar_one()


async def test_backfill_moves_draft_time_stamps_to_the_first_publish(world: dict[str, Any]) -> None:
    """Each case is a prod shape. Run in a transaction that's rolled back,
    so the shared test DB keeps its rows."""
    t0 = datetime(2026, 10, 18, 21, 35, tzinfo=UTC)
    async with get_session_factory()() as s:
        section_id = await _section_of_in(s, world["assignment_id"])

        async def case(status: str, stamp: datetime | None, log: list[tuple[str, datetime]]) -> uuid.UUID:
            a = Assignment(
                course_id=await _course_id_in(s, world["assignment_id"]), teacher_id=world["teacher_id"],
                title="case", type="practice", status=status, unit_ids=[world["unit_id"]],
            )
            s.add(a)
            await s.flush()
            s.add(AssignmentSection(assignment_id=a.id, section_id=section_id, published_at=stamp))
            for action, at in log:
                s.add(ActivityLog(actor_role="teacher", action=action, target_type="assignment",
                                  target_id=a.id, performed_at=at))
            await s.flush()
            return a.id

        pub = t0 + timedelta(days=2, hours=3)
        drafted_then_published = await case("published", t0, [("assignment.publish", pub)])
        cloned_unstamped = await case("published", None, [("assignment.publish", pub)])
        # Fan-out row: stamped at publish, a few ms after the log's transaction start.
        fanned_out = await case("published", pub + timedelta(milliseconds=20), [("assignment.publish", pub)])
        # Live before the log existed: the first logged event is an unpublish.
        live_before_log = await case("published", t0, [
            ("assignment.unpublish", pub), ("assignment.publish", pub + timedelta(seconds=10)),
        ])
        no_log_published = await case("published", t0, [])
        no_log_draft = await case("draft", t0, [])
        once_live_now_draft = await case("draft", t0, [
            ("assignment.publish", pub), ("assignment.unpublish", pub + timedelta(days=1)),
        ])
        # The section picker only edits drafts, so a teacher unpublishes and
        # adds a section seconds later: its attach-time stamp sits just
        # after that unpublish, inside the publish slack.
        unpub = pub + timedelta(days=1)
        added_after_unpublish_republished = await case("published", unpub + timedelta(seconds=5), [
            ("assignment.publish", pub), ("assignment.unpublish", unpub),
            ("assignment.publish", unpub + timedelta(minutes=10)),
        ])
        added_after_unpublish_still_draft = await case("draft", unpub + timedelta(seconds=5), [
            ("assignment.publish", pub), ("assignment.unpublish", unpub),
        ])
        # Published, unpublished 10 s later, a section added 10 s after
        # that: the first publish is inside the slack but didn't stamp it.
        quick_unpublish_then_added = await case("published", pub + timedelta(seconds=20), [
            ("assignment.publish", pub), ("assignment.unpublish", pub + timedelta(seconds=10)),
            ("assignment.publish", pub + timedelta(hours=1)),
        ])

        for sql in mig.UPGRADE_SQL:
            await s.execute(text(sql))

        async def stamp(aid: uuid.UUID) -> datetime | None:
            return (await s.execute(
                select(AssignmentSection.published_at).where(AssignmentSection.assignment_id == aid)
            )).scalar_one()

        assert await stamp(drafted_then_published) == pub
        assert await stamp(cloned_unstamped) == pub
        assert await stamp(fanned_out) == pub
        assert await stamp(live_before_log) == t0
        assert await stamp(no_log_published) == t0
        assert await stamp(no_log_draft) is None
        assert await stamp(once_live_now_draft) == pub
        assert await stamp(added_after_unpublish_republished) == unpub + timedelta(minutes=10)
        assert await stamp(added_after_unpublish_still_draft) is None
        assert await stamp(quick_unpublish_then_added) == pub + timedelta(hours=1)
        await s.rollback()


async def _section_of_in(s: Any, assignment_id: Any) -> uuid.UUID:
    return (await s.execute(
        text("SELECT section_id FROM assignment_sections WHERE assignment_id=:a LIMIT 1"), {"a": assignment_id},
    )).scalar_one()


async def _course_id_in(s: Any, assignment_id: Any) -> uuid.UUID:
    return (await s.execute(text("SELECT course_id FROM assignments WHERE id=:a"), {"a": assignment_id})).scalar_one()
