"""The practice funnel: open → start → per-problem rows → finish, and the
admin Practice view built on it.

  GET  /v1/school/student/practice/{id}           (logs practice.open)
  POST /v1/school/student/practice/{id}/events    (practice.start / .finish)
  POST /v1/school/student/practice/{id}/activity  (one row per answered problem)
  GET  /v1/admin/practice

The point of the change is that a run abandoned halfway is visible, and
that recording per problem can never count a problem twice: a retried
row, a repeated event and a reload are all no-ops. The teacher's "who
practiced" read and the student's history must come out the same as
they did when a finished run posted its rows in one batch.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import func, select

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.activity_log import ActivityLog
from api.models.assignment import Assignment, AssignmentSection, Submission, SubmissionGrade
from api.models.practice_activity import PracticeActivity
from api.models.user import User
from tests.conftest import auth_headers as _auth
from tests.test_practice_activity import _enrolled, _seed_practice


def _row(item: uuid.UUID, run: str, outcome: str = "first_try", mode: str = "practice") -> dict[str, Any]:
    return {"bank_item_id": str(item), "run_id": run, "mode": mode, "outcome": outcome}


async def _post_rows(client: AsyncClient, p: dict[str, Any], token: str, rows: list[dict[str, Any]]) -> Any:
    return await client.post(
        f"/v1/school/student/practice/{p['practice_id']}/activity", json=rows, headers=_auth(token),
    )


async def _event(
    client: AsyncClient, p: dict[str, Any], token: str, event: str, run: str,
    mode: str = "practice", n: int = 2,
) -> Any:
    return await client.post(
        f"/v1/school/student/practice/{p['practice_id']}/events",
        json={"event": event, "mode": mode, "run_id": run, "problem_count": n},
        headers=_auth(token),
    )


async def _log(student_id: Any, action: str) -> list[ActivityLog]:
    async with get_session_factory()() as s:
        return list((await s.execute(
            select(ActivityLog).where(ActivityLog.actor_user_id == student_id, ActivityLog.action == action)
        )).scalars().all())


async def _activity_count(student_id: Any) -> int:
    async with get_session_factory()() as s:
        return (await s.execute(
            select(func.count()).select_from(PracticeActivity).where(PracticeActivity.student_id == student_id)
        )).scalar_one()


# ── Per-problem rows ──


async def test_a_resent_row_is_not_counted_twice(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    run = str(uuid.uuid4())
    first = await _post_rows(client, p, world["student_token"], [_row(p["item_ids"][0], run)])
    again = await _post_rows(client, p, world["student_token"], [_row(p["item_ids"][0], run)])
    assert (first.json()["recorded"], again.json()["recorded"]) == (1, 0)
    assert await _activity_count(world["student_id"]) == 1


async def test_the_same_problem_in_a_second_run_counts_again(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    for run in (str(uuid.uuid4()), str(uuid.uuid4())):
        r = await _post_rows(client, p, world["student_token"], [_row(p["item_ids"][0], run)])
        assert r.json()["recorded"] == 1
    assert await _activity_count(world["student_id"]) == 2


async def test_a_pre_deploy_client_without_run_ids_still_records(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """A tab still on the previous runner posts a finished run in one
    request with no run_id. Its answers land, as one run; posting the
    same batch again ("Practice again" on that runner) is a second run,
    exactly as it always counted."""
    p = await _seed_practice(world)
    batch = [
        {"bank_item_id": str(p["item_ids"][0]), "mode": "practice", "outcome": "first_try"},
        {"bank_item_id": str(p["item_ids"][1]), "mode": "practice", "outcome": "retry"},
    ]
    for _ in range(2):
        r = await _post_rows(client, p, world["student_token"], batch)
        assert r.status_code == 200, r.text
        assert r.json()["recorded"] == 2
    async with get_session_factory()() as s:
        runs = (await s.execute(
            select(PracticeActivity.run_id, func.count()).where(PracticeActivity.student_id == world["student_id"])
            .group_by(PracticeActivity.run_id)
        )).all()
    assert sorted(n for _run, n in runs) == [2, 2]


async def test_per_problem_rows_count_like_a_finished_batch(client: AsyncClient, world: dict[str, Any]) -> None:
    """One problem at a time (plus a retried post) reads exactly as the old
    one-batch-at-the-end did, for the student's history and the teacher's
    who-practiced view."""
    p = await _seed_practice(world)
    run = str(uuid.uuid4())
    tok = world["student_token"]
    await _post_rows(client, p, tok, [_row(p["item_ids"][0], run, "first_try")])
    await _post_rows(client, p, tok, [_row(p["item_ids"][1], run, "retry")])
    await _post_rows(client, p, tok, [_row(p["item_ids"][1], run, "retry")])  # retried POST

    mine = (await client.get("/v1/school/student/practice/activity", headers=_auth(tok))).json()
    assert (mine["problems_practiced"], mine["first_try_rate"]) == (2, 0.5)
    assert mine["sets"][0]["problems_practiced"] == 2

    who = (await client.get(
        f"/v1/teacher/assignments/{p['practice_id']}/practiced", headers=_auth(world["teacher_token"]),
    )).json()
    assert who["sections"][0]["practiced"] == 1
    assert who["problems"] == {str(p["item_ids"][0]): 1, str(p["item_ids"][1]): 1}


async def test_an_abandoned_run_keeps_what_was_answered(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    run = str(uuid.uuid4())
    await _event(client, p, world["student_token"], "started", run)
    await _post_rows(client, p, world["student_token"], [_row(p["item_ids"][0], run)])
    # ...and the student leaves: no second problem, no finish.
    assert await _activity_count(world["student_id"]) == 1
    assert len(await _log(world["student_id"], "practice.start")) == 1
    assert await _log(world["student_id"], "practice.finish") == []


# ── Start / finish events ──


async def test_start_and_finish_are_logged_once_per_run(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    run = str(uuid.uuid4())
    tok = world["student_token"]
    assert (await _event(client, p, tok, "started", run)).json() == {"recorded": True}
    assert (await _event(client, p, tok, "started", run)).json() == {"recorded": False}
    assert (await _event(client, p, tok, "finished", run)).json() == {"recorded": True}
    assert (await _event(client, p, tok, "finished", run)).json() == {"recorded": False}
    # A new run is a new start.
    assert (await _event(client, p, tok, "started", str(uuid.uuid4()))).json() == {"recorded": True}

    (start, *_rest) = await _log(world["student_id"], "practice.start")
    assert start.target_id == p["practice_id"]
    meta = start.action_metadata or {}
    assert meta["mode"] == "practice" and meta["problem_count"] == 2 and meta["is_preview"] is False
    assert meta["section_id"] == str(p["section_id"])
    assert len(await _log(world["student_id"], "practice.finish")) == 1


async def test_an_outsider_cannot_log_events(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    r = await _event(client, p, world["outsider_token"], "started", str(uuid.uuid4()))
    assert r.status_code == 403, r.text
    assert await _log(world["outsider_id"], "practice.start") == []


# ── Open ──


async def test_opening_a_set_is_logged_once_per_visit(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    tok = world["student_token"]
    for _ in range(2):
        r = await client.get(f"/v1/school/student/practice/{p['practice_id']}", headers=_auth(tok))
        assert r.status_code == 200, r.text
    opens = await _log(world["student_id"], "practice.open")
    assert len(opens) == 1 and opens[0].target_id == p["practice_id"]

    # Past the window it's a new visit.
    async with get_session_factory()() as s:
        row = await s.get(ActivityLog, opens[0].id)
        assert row is not None
        row.performed_at = datetime.now(UTC) - timedelta(hours=1)
        await s.commit()
    await client.get(f"/v1/school/student/practice/{p['practice_id']}", headers=_auth(tok))
    assert len(await _log(world["student_id"], "practice.open")) == 2


async def test_a_failed_open_write_never_breaks_the_page(
    client: AsyncClient, world: dict[str, Any], monkeypatch: Any,
) -> None:
    """The open log's commit fails in the database (a NOT NULL violation).
    The detail read still answers 200, including the query it runs after
    the open (the source homework's title) — the failure stayed out of
    the request's own session."""
    p = await _seed_practice(world)

    async def bad_record(db: Any, *_a: Any, **_k: Any) -> None:
        db.add(ActivityLog(actor_role=None, action="practice.open", target_type="assignment"))

    monkeypatch.setattr("api.routes.school_student_practice_activity.record_student_activity", bad_record)
    r = await client.get(f"/v1/school/student/practice/{p['practice_id']}", headers=_auth(world["student_token"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source_homework_title"] is not None
    assert len(body["problems"]) == 2
    assert await _log(world["student_id"], "practice.open") == []


# ── Admin view ──


async def _admin_token() -> str:
    async with get_session_factory()() as s:
        admin = User(email=f"adm_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                     grade_level=12, role="admin", name="Admin")
        s.add(admin)
        await s.commit()
        return create_access_token(str(admin.id), "admin")


async def _set_row(client: AsyncClient, p: dict[str, Any]) -> dict[str, Any]:
    r = await client.get("/v1/admin/practice", headers=_auth(await _admin_token()))
    assert r.status_code == 200, r.text
    (row,) = [s for s in r.json()["sets"] if s["practice_id"] == str(p["practice_id"])]
    return row


async def test_admin_funnel_counts_distinct_real_students(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    s1, s2 = world["student_token"], p["student2_token"]
    preview = await _enrolled(p, "Preview", preview=True)
    preview_tok = create_access_token(str(preview), "student")

    # Student 1: opens, finishes one run, abandons a second.
    await client.get(f"/v1/school/student/practice/{p['practice_id']}", headers=_auth(s1))
    done, left = str(uuid.uuid4()), str(uuid.uuid4())
    await _event(client, p, s1, "started", done)
    await _post_rows(client, p, s1, [_row(p["item_ids"][0], done), _row(p["item_ids"][1], done)])
    await _event(client, p, s1, "finished", done)
    await _event(client, p, s1, "started", left)
    # Student 2: opens only. Preview: does everything, counted nowhere.
    await client.get(f"/v1/school/student/practice/{p['practice_id']}", headers=_auth(s2))
    prun = str(uuid.uuid4())
    await client.get(f"/v1/school/student/practice/{p['practice_id']}", headers=_auth(preview_tok))
    await _event(client, p, preview_tok, "started", prun)
    await _event(client, p, preview_tok, "finished", prun)

    row = await _set_row(client, p)
    assert row["funnel"] == {"enrolled": 2, "opened": 2, "started": 1, "finished": 1}
    assert row["practice_runs"] == {"started": 2, "finished": 1}
    assert row["learn_runs"] == {"started": 0, "finished": 0}
    assert row["problem_count"] == 2


async def test_admin_next_homework_splits_scores_by_practice_before_turning_in(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    p = await _seed_practice(world)
    s1_id, s2_id = world["student_id"], p["student2_id"]
    run = str(uuid.uuid4())
    await _post_rows(client, p, world["student_token"], [_row(p["item_ids"][0], run)])

    async with get_session_factory()() as s:
        practice = await s.get(Assignment, p["practice_id"])
        assert practice is not None
        hw = Assignment(
            course_id=practice.course_id, unit_ids=list(practice.unit_ids or []),
            teacher_id=world["teacher_id"], title="Next HW", type="homework", status="published",
            due_at=datetime.now(UTC) + timedelta(days=3), content=None,
        )
        s.add(hw)
        await s.flush()
        s.add(AssignmentSection(assignment_id=hw.id, section_id=p["section_id"], published_at=datetime.now(UTC)))
        later = datetime.now(UTC) + timedelta(minutes=5)
        for sid, score in ((s1_id, 90.0), (s2_id, 70.0)):
            sub = Submission(assignment_id=hw.id, student_id=sid, section_id=p["section_id"],
                             status="submitted", submitted_at=later)
            s.add(sub)
            await s.flush()
            s.add(SubmissionGrade(submission_id=sub.id, final_score=score, reviewed_at=later))
        await s.commit()

    nh = (await _set_row(client, p))["next_homework"]
    assert nh["title"] == "Next HW"
    assert nh["practiced"] == {"n": 1, "mean": 90.0}
    assert nh["not_practiced"] == {"n": 1, "mean": 70.0}


async def test_admin_practice_is_admin_only(client: AsyncClient, world: dict[str, Any]) -> None:
    r = await client.get("/v1/admin/practice", headers=_auth(world["teacher_token"]))
    assert r.status_code == 403, r.text


# ── Next homework: which homework, and whose scores ──
#
# The set in `_seed_practice` goes out now, on the world HW's unit. Each
# test adds a decoy the rule must skip next to a homework it must pick.


async def _homework(
    p: dict[str, Any], world: dict[str, Any], title: str, *, due_in: timedelta, unit: uuid.UUID | None = None,
) -> uuid.UUID:
    async with get_session_factory()() as s:
        practice = await s.get(Assignment, p["practice_id"])
        assert practice is not None
        hw = Assignment(
            course_id=practice.course_id, unit_ids=[unit] if unit else list(practice.unit_ids or []),
            teacher_id=world["teacher_id"], title=title, type="homework", status="published",
            due_at=datetime.now(UTC) + due_in, content=None,
        )
        s.add(hw)
        await s.flush()
        s.add(AssignmentSection(assignment_id=hw.id, section_id=p["section_id"], published_at=datetime.now(UTC)))
        await s.commit()
        return hw.id


async def _graded(
    p: dict[str, Any], hw: uuid.UUID, student: Any, score: float, *, reviewed: bool = True,
) -> None:
    later = datetime.now(UTC) + timedelta(minutes=5)
    async with get_session_factory()() as s:
        sub = Submission(assignment_id=hw, student_id=student, section_id=p["section_id"],
                         status="submitted", submitted_at=later)
        s.add(sub)
        await s.flush()
        s.add(SubmissionGrade(submission_id=sub.id, final_score=score, ai_score=score,
                              reviewed_at=later if reviewed else None))
        await s.commit()


async def test_next_homework_is_on_the_sets_unit(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    await _homework(p, world, "Other unit", due_in=timedelta(days=1), unit=uuid.uuid4())
    await _homework(p, world, "Same unit", due_in=timedelta(days=3))
    assert (await _set_row(client, p))["next_homework"]["title"] == "Same unit"


async def test_next_homework_is_due_after_the_set_went_out(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    await _homework(p, world, "Already due", due_in=-timedelta(days=1))
    await _homework(p, world, "Due after", due_in=timedelta(days=3))
    assert (await _set_row(client, p))["next_homework"]["title"] == "Due after"


async def test_next_homework_counts_only_approved_grades(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    hw = await _homework(p, world, "Next", due_in=timedelta(days=3))
    await _graded(p, hw, world["student_id"], 90.0)
    await _graded(p, hw, p["student2_id"], 10.0, reviewed=False)  # an AI draft: not a score yet
    nh = (await _set_row(client, p))["next_homework"]
    assert nh["not_practiced"] == {"n": 1, "mean": 90.0}
    assert nh["practiced"] == {"n": 0, "mean": None}


async def test_next_homework_leaves_out_preview_students(client: AsyncClient, world: dict[str, Any]) -> None:
    p = await _seed_practice(world)
    preview = await _enrolled(p, "Preview", preview=True)
    hw = await _homework(p, world, "Next", due_in=timedelta(days=3))
    run = str(uuid.uuid4())
    for sid, tok in ((world["student_id"], world["student_token"]),
                     (preview, create_access_token(str(preview), "student"))):
        await _post_rows(client, p, tok, [_row(p["item_ids"][0], run)])
        await _graded(p, hw, sid, 80.0 if sid == world["student_id"] else 20.0)
    row = await _set_row(client, p)
    assert row["next_homework"]["practiced"] == {"n": 1, "mean": 80.0}
    assert row["funnel"]["enrolled"] == 2  # world student + student2, not the preview
