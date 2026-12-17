"""Email reminders for a reading the student never confirmed.

Timing is pinned on the pure functions; who gets one, the cap and the
teacher-nudge interplay through the real sweep against the database,
with Resend stubbed.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from api.core import confirm_reminders as cr
from api.core.auth import create_access_token, hash_password
from api.core.confirm_reminders import (
    fit_to_waking_hours,
    is_due,
    next_auto_at,
    send_due_reminders,
)
from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, AssignmentSection, Submission
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User
from tests.conftest import auth_headers

ET = ZoneInfo("America/New_York")
EXTRACTION = {"confidence": 0.9, "steps": [], "final_answers": []}


def et(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=ET).astimezone(UTC)


# ── Timing ──


def test_first_goes_fifteen_minutes_after_the_reading() -> None:
    ready = et(15, 16)
    assert next_auto_at(ready_at=ready, turned_in_at=ready, due_at=None, auto_at=[]) == et(15, 16, 15)


def test_first_after_ten_pm_waits_for_seven_am() -> None:
    """It can't go before the work was read, so it goes in the morning."""
    ready = et(15, 22, 30)
    assert next_auto_at(ready_at=ready, turned_in_at=ready, due_at=None, auto_at=[]) == et(16, 7)


def test_first_is_never_pulled_into_the_fifteen_minutes() -> None:
    """Read at 9:58pm: 10:13pm is quiet, and 9:59pm would land while they
    may still be on the confirm screen — so 7am."""
    ready = et(15, 21, 58)
    assert next_auto_at(ready_at=ready, turned_in_at=ready, due_at=None, auto_at=[]) == et(16, 7)


def test_second_goes_three_hours_before_the_due_date() -> None:
    got = next_auto_at(
        ready_at=et(15, 16), turned_in_at=et(15, 16), due_at=et(15, 23, 59), auto_at=[et(15, 16, 15)],
    )
    assert got == et(15, 20, 59)


def test_second_in_quiet_hours_goes_at_nine_fifty_nine_before() -> None:
    """Due 1am: 10pm is quiet, so 9:59pm, not after the deadline."""
    got = next_auto_at(
        ready_at=et(15, 16), turned_in_at=et(15, 16), due_at=et(16, 1), auto_at=[et(15, 16, 15)],
    )
    assert got == et(15, 21, 59)


def test_uploaded_after_the_before_due_point_gets_first_plus_three_hours() -> None:
    got = next_auto_at(
        ready_at=et(15, 21), turned_in_at=et(15, 21), due_at=et(15, 23, 59), auto_at=[et(15, 21, 15)],
    )
    # 12:15am is quiet; 9:59pm is under an hour after the first → 7am.
    assert got == et(16, 7)


def test_late_work_gets_first_plus_three_hours() -> None:
    got = next_auto_at(
        ready_at=et(15, 10), turned_in_at=et(15, 10), due_at=et(14, 23, 59), auto_at=[et(15, 10, 15)],
    )
    assert got == et(15, 13, 15)


def test_no_due_date_gets_first_plus_three_hours() -> None:
    got = next_auto_at(
        ready_at=et(15, 10), turned_in_at=et(15, 10), due_at=None, auto_at=[et(15, 10, 15)],
    )
    assert got == et(15, 13, 15)


def test_before_due_point_too_close_to_the_first_falls_back() -> None:
    """Turned in at 8pm for 11:59pm: 8:59pm is only 44 minutes after the
    8:15pm first, so the second waits the three hours instead."""
    got = next_auto_at(
        ready_at=et(15, 20), turned_in_at=et(15, 20), due_at=et(15, 23, 59),
        auto_at=[et(15, 20, 15)],
    )
    # 11:15pm is quiet; 9:59pm is over an hour after 8:15pm.
    assert got == et(15, 21, 59)


def test_two_automatic_reminders_at_most() -> None:
    assert next_auto_at(
        ready_at=et(15, 10), turned_in_at=et(15, 10), due_at=None,
        auto_at=[et(15, 10, 15), et(15, 13, 15)],
    ) is None


def test_quiet_hour_after_midnight_moves_to_the_evening_before() -> None:
    assert fit_to_waking_hours(et(16, 2), not_before=et(15, 12)) == et(15, 21, 59)


def test_is_due_never_in_quiet_hours_past_the_grace() -> None:
    at = et(15, 21, 59)
    assert not is_due(at, et(15, 21, 55))
    assert is_due(at, et(15, 22, 10))  # the cron ran late
    assert not is_due(at, et(15, 23))
    assert is_due(et(15, 16), et(15, 17))


# ── The sweep ──

NOW = et(15, 15)


@pytest.fixture(autouse=True)
def _no_spacing() -> Iterator[None]:
    with patch.object(cr, "SEND_SPACING_SECONDS", 0):
        yield


@pytest.fixture
def sent() -> Iterator[AsyncMock]:
    with patch.object(cr, "deliver_email", AsyncMock(return_value=True)) as m:
        yield m


async def _submission(world: dict[str, Any], *, turned_in: datetime, **kw: Any) -> uuid.UUID:
    async with get_session_factory()() as s:
        section_id = (await s.execute(
            select(AssignmentSection.section_id)
            .where(AssignmentSection.assignment_id == world["assignment_id"])
        )).scalar_one()
        sub = Submission(
            assignment_id=world["assignment_id"], student_id=world["student_id"],
            section_id=section_id, status="submitted", submitted_at=turned_in,
            extraction=EXTRACTION, **kw,
        )
        s.add(sub)
        await s.commit()
        return sub.id


async def _reminders(sub_id: uuid.UUID) -> list[dict[str, Any]]:
    async with get_session_factory()() as s:
        rows = (await s.execute(
            select(ActivityLog).where(ActivityLog.target_id == sub_id)
            .order_by(ActivityLog.performed_at)
        )).scalars().all()
        return [r.action_metadata or {} for r in rows if r.action == "submission.reminder"]


async def test_sends_once_and_records_it(world: dict[str, Any], sent: AsyncMock) -> None:
    sub_id = await _submission(world, turned_in=NOW - timedelta(minutes=20))
    assert (await send_due_reminders(now=NOW))["reminders_sent"] == 1
    assert (await send_due_reminders(now=NOW + timedelta(minutes=5)))["reminders_sent"] == 0
    assert sent.await_count == 1
    kwargs = sent.await_args.kwargs
    assert kwargs["subject"] == "One more step on HW 1"
    assert f"/homework/{world['assignment_id']}" in kwargs["html"]
    assert "asked us to remind you" not in kwargs["html"]
    [meta] = await _reminders(sub_id)
    assert meta["kind"] == "auto" and meta["delivered"] is True


async def test_not_before_fifteen_minutes(world: dict[str, Any], sent: AsyncMock) -> None:
    await _submission(world, turned_in=NOW - timedelta(minutes=10))
    await send_due_reminders(now=NOW)
    assert sent.await_count == 0


@pytest.mark.parametrize("field", ["extraction_confirmed_at", "extraction_flagged_at"])
async def test_confirmed_or_flagged_gets_none(
    world: dict[str, Any], sent: AsyncMock, field: str,
) -> None:
    await _submission(world, turned_in=NOW - timedelta(hours=1), **{field: NOW})
    await send_due_reminders(now=NOW)
    assert sent.await_count == 0


async def test_preview_student_gets_none(world: dict[str, Any], sent: AsyncMock) -> None:
    await _submission(world, turned_in=NOW - timedelta(hours=1))
    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world["student_id"]).values(is_preview=True))
        await s.commit()
    await send_due_reminders(now=NOW)
    assert sent.await_count == 0


async def test_student_who_left_the_class_gets_none(world: dict[str, Any], sent: AsyncMock) -> None:
    await _submission(world, turned_in=NOW - timedelta(hours=1))
    async with get_session_factory()() as s:
        enrollment = (await s.execute(
            select(SectionEnrollment).where(SectionEnrollment.student_id == world["student_id"])
        )).scalar_one()
        await s.delete(enrollment)
        await s.commit()
    await send_due_reminders(now=NOW)
    assert sent.await_count == 0


async def test_old_turn_ins_get_no_automatic_reminder(world: dict[str, Any], sent: AsyncMock) -> None:
    await _submission(world, turned_in=NOW - timedelta(days=8))
    await send_due_reminders(now=NOW)
    assert sent.await_count == 0


async def test_unpublished_homework_gets_none(world: dict[str, Any], sent: AsyncMock) -> None:
    await _submission(world, turned_in=NOW - timedelta(hours=1))
    async with get_session_factory()() as s:
        await s.execute(update(Assignment).where(Assignment.id == world["assignment_id"]).values(
            status="draft",
        ))
        await s.commit()
    await send_due_reminders(now=NOW)
    assert sent.await_count == 0


async def test_early_turn_in_still_gets_its_before_due_reminder(
    world: dict[str, Any], sent: AsyncMock,
) -> None:
    """Turned in ten days ahead: the first goes at once, the second the
    evening it's due — past the window that only guards the first."""
    due = NOW + timedelta(days=10)
    async with get_session_factory()() as s:
        await s.execute(update(Assignment).where(Assignment.id == world["assignment_id"]).values(due_at=due))
        await s.execute(update(AssignmentSection).where(
            AssignmentSection.assignment_id == world["assignment_id"],
        ).values(due_at=due))
        await s.commit()
    await _submission(world, turned_in=NOW - timedelta(minutes=20))
    await send_due_reminders(now=NOW)
    await send_due_reminders(now=due - timedelta(hours=3))
    assert sent.await_count == 2


@pytest.mark.parametrize("integrity,ai_grading", [(True, False), (False, True)])
async def test_either_ai_toggle_on_still_sends(
    world: dict[str, Any], sent: AsyncMock, integrity: bool, ai_grading: bool,
) -> None:
    await _submission(world, turned_in=NOW - timedelta(hours=1))
    async with get_session_factory()() as s:
        await s.execute(update(Assignment).where(Assignment.id == world["assignment_id"]).values(
            integrity_check_enabled=integrity, ai_grading_enabled=ai_grading,
        ))
        await s.commit()
    await send_due_reminders(now=NOW)
    assert sent.await_count == 1


async def test_sweep_stops_at_its_time_budget(world: dict[str, Any], sent: AsyncMock) -> None:
    await _submission(world, turned_in=NOW - timedelta(hours=1))
    with patch.object(cr, "SWEEP_BUDGET_SECONDS", -1):
        await send_due_reminders(now=NOW)
    assert sent.await_count == 0


async def test_both_ai_toggles_off_gets_none(world: dict[str, Any], sent: AsyncMock) -> None:
    await _submission(world, turned_in=NOW - timedelta(hours=1))
    async with get_session_factory()() as s:
        await s.execute(update(Assignment).where(Assignment.id == world["assignment_id"]).values(
            integrity_check_enabled=False, ai_grading_enabled=False,
        ))
        await s.commit()
    await send_due_reminders(now=NOW)
    assert sent.await_count == 0


async def test_second_before_due_then_no_more(world: dict[str, Any], sent: AsyncMock) -> None:
    due = et(15, 23, 59)
    async with get_session_factory()() as s:
        await s.execute(update(Assignment).where(Assignment.id == world["assignment_id"]).values(due_at=due))
        await s.execute(update(AssignmentSection).where(
            AssignmentSection.assignment_id == world["assignment_id"],
        ).values(due_at=due))
        await s.commit()
    sub_id = await _submission(world, turned_in=NOW - timedelta(minutes=20))
    await send_due_reminders(now=NOW)
    await send_due_reminders(now=et(15, 20, 55))
    assert sent.await_count == 1
    await send_due_reminders(now=et(15, 21))
    assert sent.await_count == 2
    await send_due_reminders(now=et(16, 12))
    assert sent.await_count == 2
    assert [m["kind"] for m in await _reminders(sub_id)] == ["auto", "auto"]


async def test_recent_teacher_nudge_skips_the_automatic_one(
    world: dict[str, Any], sent: AsyncMock,
) -> None:
    sub_id = await _submission(world, turned_in=NOW - timedelta(hours=1))
    async with get_session_factory()() as s:
        s.add(ActivityLog(
            actor_user_id=world["teacher_id"], actor_role="teacher",
            action="submission.reminder", target_type="submission", target_id=sub_id,
            action_metadata={"kind": "teacher", "delivered": True},
            performed_at=NOW - timedelta(minutes=30),
        ))
        await s.commit()
    counts = await send_due_reminders(now=NOW)
    assert counts["reminders_skipped"] == 1 and sent.await_count == 0
    assert (await _reminders(sub_id))[-1]["skipped"] == "recent_teacher_nudge"


async def test_a_retake_starts_the_count_over(world: dict[str, Any], sent: AsyncMock) -> None:
    sub_id = await _submission(world, turned_in=NOW - timedelta(hours=8))
    await send_due_reminders(now=NOW - timedelta(hours=7))
    await send_due_reminders(now=NOW - timedelta(hours=4))
    assert sent.await_count == 2
    async with get_session_factory()() as s:
        # What POST /retake writes: a new turn-in time (and retaken_at).
        await s.execute(update(Submission).where(Submission.id == sub_id).values(
            submitted_at=NOW - timedelta(minutes=20), retaken_at=NOW - timedelta(minutes=20),
        ))
        await s.commit()
    await send_due_reminders(now=NOW)
    assert sent.await_count == 3


async def test_failed_send_is_recorded_not_retried(world: dict[str, Any]) -> None:
    sub_id = await _submission(world, turned_in=NOW - timedelta(minutes=20))
    with patch.object(cr, "deliver_email", AsyncMock(return_value=False)) as m:
        assert (await send_due_reminders(now=NOW))["reminders_failed"] == 1
        await send_due_reminders(now=NOW + timedelta(minutes=5))
    assert m.await_count == 1
    assert (await _reminders(sub_id))[0]["delivered"] is False


# ── The teacher's nudge ──


async def _nudge(client: Any, world: dict[str, Any], ids: list[uuid.UUID]) -> Any:
    return await client.post(
        f"/v1/teacher/assignments/{world['assignment_id']}/reminders",
        json={"submission_ids": [str(i) for i in ids]},
        headers=auth_headers(world["teacher_token"]),
    )


async def test_nudge_names_the_teacher_and_shows_on_the_roster(
    client: Any, world: dict[str, Any], sent: AsyncMock,
) -> None:
    sub_id = await _submission(world, turned_in=datetime.now(UTC) - timedelta(minutes=5))
    r = await _nudge(client, world, [sub_id])
    assert r.status_code == 200, r.text
    [res] = r.json()
    assert res["outcome"] == "sent" and res["last_reminded_at"]
    assert "T asked us to remind you." in sent.await_args.kwargs["html"]
    [meta] = await _reminders(sub_id)
    assert meta["kind"] == "teacher"
    roster = (await client.get(
        f"/v1/teacher/assignments/{world['assignment_id']}/submissions",
        headers=auth_headers(world["teacher_token"]),
    )).json()["submissions"]
    assert roster[0]["last_reminded_at"] is not None
    assert roster[0]["owes_confirm"] is True


async def test_second_nudge_within_twelve_hours_is_refused(
    client: Any, world: dict[str, Any], sent: AsyncMock,
) -> None:
    sub_id = await _submission(world, turned_in=datetime.now(UTC) - timedelta(minutes=5))
    await _nudge(client, world, [sub_id])
    [res] = (await _nudge(client, world, [sub_id])).json()
    assert res["outcome"] == "recently_reminded"
    assert sent.await_count == 1


async def test_automatic_reminder_counts_toward_the_nudge_limit(
    client: Any, world: dict[str, Any], sent: AsyncMock,
) -> None:
    now = datetime.now(UTC)
    sub_id = await _submission(world, turned_in=now - timedelta(hours=2))
    async with get_session_factory()() as s:
        s.add(ActivityLog(
            actor_role="system", action="submission.reminder", target_type="submission",
            target_id=sub_id, action_metadata={"kind": "auto", "delivered": True},
            performed_at=now - timedelta(hours=1),
        ))
        await s.commit()
    [res] = (await _nudge(client, world, [sub_id])).json()
    assert res["outcome"] == "recently_reminded"
    assert sent.await_count == 0


async def test_a_reminder_on_an_earlier_turn_in_does_not_count(
    client: Any, world: dict[str, Any], sent: AsyncMock,
) -> None:
    now = datetime.now(UTC)
    sub_id = await _submission(world, turned_in=now - timedelta(minutes=5))
    async with get_session_factory()() as s:
        s.add(ActivityLog(
            actor_role="system", action="submission.reminder", target_type="submission",
            target_id=sub_id, action_metadata={"kind": "auto", "delivered": True},
            performed_at=now - timedelta(hours=1),
        ))
        await s.commit()
    [res] = (await _nudge(client, world, [sub_id])).json()
    assert res["outcome"] == "sent"


async def test_nudge_leaves_confirmed_work_alone(
    client: Any, world: dict[str, Any], sent: AsyncMock,
) -> None:
    sub_id = await _submission(
        world, turned_in=datetime.now(UTC) - timedelta(minutes=5),
        extraction_confirmed_at=datetime.now(UTC),
    )
    [res] = (await _nudge(client, world, [sub_id])).json()
    assert res["outcome"] == "nothing_to_confirm"
    assert sent.await_count == 0


async def test_nudge_refuses_another_teachers_homework(
    client: Any, world: dict[str, Any], sent: AsyncMock,
) -> None:
    sub_id = await _submission(world, turned_in=datetime.now(UTC) - timedelta(minutes=5))
    async with get_session_factory()() as s:
        other = User(
            email=f"other_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
            grade_level=12, role="teacher", name="Other",
        )
        s.add(other)
        await s.commit()
        token = create_access_token(str(other.id), "teacher")
    r = await client.post(
        f"/v1/teacher/assignments/{world['assignment_id']}/reminders",
        json={"submission_ids": [str(sub_id)]}, headers=auth_headers(token),
    )
    assert r.status_code == 403
    assert sent.await_count == 0


async def test_roster_flags_an_owed_confirm_with_ai_grading_off(
    client: Any, world: dict[str, Any],
) -> None:
    """Check on, AI grading off: ai_grade_block says ai_disabled, but the
    student still owes the confirm, gets the emails, and can be nudged."""
    await _submission(world, turned_in=datetime.now(UTC) - timedelta(minutes=5))
    async with get_session_factory()() as s:
        await s.execute(update(Assignment).where(Assignment.id == world["assignment_id"]).values(
            integrity_check_enabled=True, ai_grading_enabled=False,
        ))
        await s.commit()
    [row] = (await client.get(
        f"/v1/teacher/assignments/{world['assignment_id']}/submissions",
        headers=auth_headers(world["teacher_token"]),
    )).json()["submissions"]
    assert row["ai_grade_block"] == "ai_disabled"
    assert row["owes_confirm"] is True


async def test_failed_nudge_says_so_and_can_be_retried(
    client: Any, world: dict[str, Any],
) -> None:
    sub_id = await _submission(world, turned_in=datetime.now(UTC) - timedelta(minutes=5))
    with patch.object(cr, "deliver_email", AsyncMock(return_value=False)):
        [res] = (await _nudge(client, world, [sub_id])).json()
    assert res["outcome"] == "failed"
    assert (await _reminders(sub_id))[0]["delivered"] is False
    with patch.object(cr, "deliver_email", AsyncMock(return_value=True)):
        [res] = (await _nudge(client, world, [sub_id])).json()
    assert res["outcome"] == "sent"
