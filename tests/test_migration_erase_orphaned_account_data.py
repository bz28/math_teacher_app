"""dm1000109 finishes deletions done before erase_user_content existed:
orphaned sessions go, their AI calls lose text and links, and nothing
that still belongs to a living account is touched."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select

from api.database import get_engine, get_session_factory
from api.models.llm_call import LLMCall
from api.models.session import Session

_PATH = Path(__file__).resolve().parent.parent / "api/alembic/versions/dm1000109_erase_orphaned_account_data.py"
_spec = importlib.util.spec_from_file_location("dm1000109", _PATH)
assert _spec and _spec.loader
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


async def _run(step: str) -> None:
    def go(sync_conn: Any) -> None:
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(mig, step)()

    async with get_engine().begin() as conn:
        await conn.run_sync(go)


def _call(**links: Any) -> LLMCall:
    return LLMCall(function="step_chat", model="m", input_tokens=1, output_tokens=1,
                   latency_ms=1.0, cost_usd=0.2, input_text="Ava wrote x=1", output_text="ok", **links)


async def test_orphaned_sessions_and_their_calls_are_erased(world: dict[str, Any]) -> None:
    async with get_session_factory()() as s:
        orphan = Session(user_id=None, problem="p", problem_type="t", exchanges=[{"text": "Ava"}])
        living = Session(user_id=world["student_id"], problem="p", problem_type="t", exchanges=[])
        s.add_all([orphan, living])
        await s.flush()
        orphan_call, living_call, userless_call = (
            _call(session_id=orphan.id), _call(session_id=living.id, user_id=world["student_id"]), _call(),
        )
        s.add_all([orphan_call, living_call, userless_call])
        await s.commit()
        ids = {k: v.id for k, v in [("orphan", orphan), ("living", living), ("orphan_call", orphan_call),
                                    ("living_call", living_call), ("userless_call", userless_call)]}

    await _run("upgrade")
    await _run("downgrade")  # a no-op: deleted data can't come back

    async with get_session_factory()() as s:
        assert await s.get(Session, ids["orphan"]) is None
        assert await s.get(Session, ids["living"]) is not None
        gone = (await s.execute(select(LLMCall).where(LLMCall.id == ids["orphan_call"]))).scalar_one()
        assert gone.input_text is None and gone.output_text is None and gone.session_id is None
        assert gone.deidentified_at is not None and gone.cost_usd == 0.2
        kept = (await s.execute(select(LLMCall).where(LLMCall.id == ids["living_call"]))).scalar_one()
        assert kept.input_text == "Ava wrote x=1" and kept.session_id == ids["living"]
        # A call that never had a user or session (e.g. a system task) is left alone.
        other = (await s.execute(select(LLMCall).where(LLMCall.id == ids["userless_call"]))).scalar_one()
        assert other.input_text == "Ava wrote x=1"


async def test_calls_and_reports_left_by_deleted_people_are_cleaned(world: dict[str, Any]) -> None:
    from datetime import UTC, datetime

    from api.models.school import School
    from api.models.teacher_report import TeacherReport

    async with get_session_factory()() as s:
        school = School(name="Radnor High", contact_name="C", contact_email="c@school.com")
        s.add(school)
        await s.flush()
        after_stamping = datetime(2026, 10, 1, tzinfo=UTC)
        calls = {
            # The student who made it was deleted: a school, no user.
            "deleted_person": _call(school_id=school.id),
            # Grading on a submission that was deleted, run for a living teacher.
            "deleted_submission": LLMCall(
                function="ai_grading", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0,
                cost_usd=0.3, input_text="Ava's work", output_text="ok", created_at=after_stamping,
                user_id=world["teacher_id"], school_id=school.id),
            # Still linked to a living student: untouched.
            "living": _call(school_id=school.id, user_id=world["student_id"]),
            # A grading call the daily job already de-identified (its
            # submission_id went to the strip, not a delete): left as it is.
            "already_done": LLMCall(
                function="ai_grading", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0,
                cost_usd=0.2, input_text="Ava wrote x=1", output_text="ok", created_at=after_stamping,
                school_id=school.id, deidentified_at=after_stamping),
            # Grading before submission_id was recorded: NULL means "never stamped".
            "before_stamping": LLMCall(
                function="ai_grading", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0,
                cost_usd=0.3, input_text="Ava's work", output_text="ok",
                created_at=datetime(2026, 9, 1, tzinfo=UTC), user_id=world["teacher_id"], school_id=school.id),
            # Not a submission-pipeline call: no submission is ever expected.
            "not_pipeline": LLMCall(
                function="generate_questions", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0,
                cost_usd=0.3, input_text="make 5 questions", output_text="ok", created_at=after_stamping,
                user_id=world["teacher_id"], school_id=school.id),
        }
        reports = {
            "student_gone": TeacherReport(kind="wrong_grade", teacher_id=world["teacher_id"],
                                          teacher_name="Ms T", student_name="Ava Thompson",
                                          note="Ava's answer was right; ask THOMPSON"),
            "teacher_gone": TeacherReport(kind="broken", teacher_name="Mr Gone", teacher_email="g@s.com",
                                          student_id=world["student_id"], student_name="Sam"),
        }
        s.add_all([*calls.values(), *reports.values()])
        await s.commit()
        call_ids = {k: v.id for k, v in calls.items()}
        report_ids = {k: v.id for k, v in reports.items()}

    await _run("upgrade")

    async with get_session_factory()() as s:
        gone = await s.get(LLMCall, call_ids["deleted_person"])
        assert gone is not None and gone.input_text is None and gone.deidentified_at is not None
        assert gone.cost_usd == 0.2 and gone.school_id is not None
        work = await s.get(LLMCall, call_ids["deleted_submission"])
        assert work is not None and work.input_text is None and work.output_text is None
        assert work.user_id == world["teacher_id"]  # the living teacher's link stays
        living = await s.get(LLMCall, call_ids["living"])
        assert living is not None and living.input_text == "Ava wrote x=1"
        done = await s.get(LLMCall, call_ids["already_done"])
        assert done is not None and done.input_text == "Ava wrote x=1" and done.deidentified_at == after_stamping
        for key in ("before_stamping", "not_pipeline"):
            kept = await s.get(LLMCall, call_ids[key])
            assert kept is not None and kept.input_text is not None and kept.user_id == world["teacher_id"], key

        student_gone = await s.get(TeacherReport, report_ids["student_gone"])
        assert student_gone is not None and student_gone.student_name is None
        assert student_gone.note == "[name]'s answer was right; ask [name]"
        assert student_gone.teacher_name == "Ms T"
        teacher_gone = await s.get(TeacherReport, report_ids["teacher_gone"])
        assert teacher_gone is not None and teacher_gone.teacher_name is None and teacher_gone.teacher_email is None
        assert teacher_gone.student_name == "Sam"
