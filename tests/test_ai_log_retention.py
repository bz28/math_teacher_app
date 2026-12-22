"""The daily AI-log retention pass (api/core/ai_log_retention.py).

What it must do: de-identify internal AI call log entries older than 60
days, and delete log text for schools that opted in. What it must never
do: touch anything a teacher or student sees (submissions, grades,
teacher comments, tutoring chats), however old.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from api.config import settings
from api.core.ai_log_retention import run_retention
from api.core.deidentify import NAME_PLACEHOLDER
from api.database import get_session_factory
from api.models.assignment import Submission, SubmissionGrade
from api.models.llm_call import LLMCall
from api.models.school import School
from api.models.section import Section
from api.models.session import Session
from api.models.user import User

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(days=61)
RECENT = NOW - timedelta(days=59)


def _call(created_at: datetime, text: str, **links: Any) -> LLMCall:
    return LLMCall(function="ai_grading", model="m", input_tokens=100, output_tokens=50,
                   latency_ms=1.0, cost_usd=0.25, input_text=text, output_text=f"re: {text}",
                   created_at=created_at, **links)


async def _seed(world: dict[str, Any]) -> dict[str, Any]:
    """A school with the world's teacher and student (renamed "Ava Thompson"),
    old product data the job must leave alone, and calls of every kind."""
    async with get_session_factory()() as s:
        school = School(name="Radnor High", contact_name="C", contact_email="c@school.com")
        s.add(school)
        await s.flush()
        await s.execute(update(User).where(User.id.in_([world["teacher_id"], world["student_id"]]))
                        .values(school_id=school.id))
        await s.execute(update(User).where(User.id == world["student_id"]).values(name="Ava Thompson"))
        await s.execute(update(User).where(User.id == world["outsider_id"]).values(name="Omar Diaz"))
        section_id = (await s.execute(select(Section.id))).scalars().first()

        chat = Session(user_id=world["student_id"], problem="x+1=2", problem_type="linear",
                       exchanges=[{"role": "student", "text": "I'm Ava"}], created_at=OLD)
        sub = Submission(assignment_id=world["assignment_id"], student_id=world["student_id"],
                         section_id=section_id)
        s.add_all([chat, sub])
        await s.flush()
        grade = SubmissionGrade(submission_id=sub.id, teacher_notes="Great work, Ava!", final_score=9.0)
        s.add(grade)

        calls = {
            # a teacher's call that names a student, with no link to her
            "teacher_old": _call(OLD, "Grade Ava Thompson's quiz", user_id=world["teacher_id"],
                                 school_id=school.id),
            "student_old": _call(OLD, "Ava says x=1", user_id=world["student_id"], school_id=school.id,
                                 session_id=chat.id, submission_id=sub.id),
            "student_recent": _call(RECENT, "Ava says x=2", user_id=world["student_id"],
                                    school_id=school.id),
            # no school: scrubbed by the linked person's own name
            "outsider_old": _call(OLD, "Omar Diaz wrote this", user_id=world["outsider_id"]),
        }
        s.add_all(calls.values())
        await s.commit()
        return {"school_id": school.id, "chat": chat.id, "submission": sub.id, "grade": grade.id,
                **{k: c.id for k, c in calls.items()}}


async def _call_row(call_id: uuid.UUID) -> LLMCall:
    async with get_session_factory()() as s:
        return (await s.execute(select(LLMCall).where(LLMCall.id == call_id))).scalar_one()


async def test_old_calls_deidentified_recent_ones_untouched(world: dict[str, Any]) -> None:
    ids = await _seed(world)
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["deidentified"] == 3

    student_old = await _call_row(ids["student_old"])
    teacher_old = await _call_row(ids["teacher_old"])
    # De-identified for evals: no student, teacher, class or school left.
    for c in (student_old, teacher_old):
        assert (c.user_id, c.session_id, c.submission_id, c.school_id) == (None, None, None, None)
        assert "Ava" not in c.input_text and "Thompson" not in c.input_text
        assert NAME_PLACEHOLDER in c.input_text
        assert c.deidentified_at is not None and c.cost_usd == 0.25  # cost kept

    outsider = await _call_row(ids["outsider_old"])
    assert outsider.user_id is None and "Omar" not in outsider.input_text

    recent = await _call_row(ids["student_recent"])
    assert recent.user_id == world["student_id"] and recent.input_text == "Ava says x=2"
    assert recent.deidentified_at is None


async def test_never_touches_what_teachers_and_students_see(world: dict[str, Any]) -> None:
    ids = await _seed(world)
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    async with get_session_factory()() as s:
        chat = await s.get(Session, ids["chat"])
        assert chat is not None and chat.exchanges == [{"role": "student", "text": "I'm Ava"}]
        assert chat.user_id == world["student_id"]
        sub = await s.get(Submission, ids["submission"])
        assert sub is not None and sub.student_id == world["student_id"]
        grade = await s.get(SubmissionGrade, ids["grade"])
        assert grade is not None and grade.teacher_notes == "Great work, Ava!" and grade.final_score == 9.0
        student = await s.get(User, world["student_id"])
        assert student is not None and student.name == "Ava Thompson"


async def test_second_pass_has_nothing_to_do(world: dict[str, Any]) -> None:
    await _seed(world)
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    async with get_session_factory()() as s:
        assert await run_retention(s, now=NOW) == {
            "rolled_up": 0, "deidentified": 0, "text_deleted": 0, "prompts_deidentified": 0,
        }


async def test_opted_in_school_loses_log_text_after_its_window(world: dict[str, Any]) -> None:
    ids = await _seed(world)
    async with get_session_factory()() as s:
        await s.execute(update(School).where(School.id == ids["school_id"]).values(ai_log_retention_days=30))
        await s.commit()
        counts = await run_retention(s, now=NOW)
    # 61- and 59-day-old calls are both past a 30-day window; the
    # school-less call isn't this school's.
    assert counts["text_deleted"] == 3
    for key in ("teacher_old", "student_old", "student_recent"):
        c = await _call_row(ids[key])
        assert c.input_text is None and c.output_text is None
        assert c.cost_usd == 0.25  # row kept for spend reporting
    assert (await _call_row(ids["outsider_old"])).input_text is not None


@pytest.fixture
def _token(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(settings, "grading_drain_token", "tok")
    return "tok"


async def test_endpoint_requires_the_operator_token(client: AsyncClient, _token: str) -> None:
    url = "/v1/internal/privacy/retention"
    assert (await client.post(url)).status_code == 401
    assert (await client.post(url, headers={"X-Grading-Token": "wrong"})).status_code == 401
    r = await client.post(url, headers={"X-Grading-Token": _token})
    assert r.status_code == 200
    assert set(r.json()) == {"rolled_up", "deidentified", "text_deleted", "prompts_deidentified"}


async def test_endpoint_unconfigured_is_503(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "grading_drain_token", "")
    assert (await client.post("/v1/internal/privacy/retention")).status_code == 503


async def test_admin_sets_and_clears_the_school_setting(client: AsyncClient, world: dict[str, Any]) -> None:
    from api.core.auth import create_access_token, hash_password

    ids = await _seed(world)
    async with get_session_factory()() as s:
        admin = User(email=f"adm_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                     grade_level=99, role="admin", name="Admin")
        s.add(admin)
        await s.commit()
        headers = {"Authorization": f"Bearer {create_access_token(str(admin.id), 'admin')}"}
    url = f"/v1/admin/schools/{ids['school_id']}"

    assert (await client.patch(url, headers=headers, json={"ai_log_retention_days": 0})).status_code == 422
    assert (await client.patch(url, headers=headers, json={"ai_log_retention_days": 365})).status_code == 200
    assert (await client.get(url, headers=headers)).json()["ai_log_retention_days"] == 365
    # Editing another field leaves it alone; an explicit null turns it off.
    assert (await client.patch(url, headers=headers, json={"notes": "x"})).status_code == 200
    assert (await client.get(url, headers=headers)).json()["ai_log_retention_days"] == 365
    assert (await client.patch(url, headers=headers, json={"ai_log_retention_days": None})).status_code == 200
    assert (await client.get(url, headers=headers)).json()["ai_log_retention_days"] is None


async def test_a_3000_student_school_is_scrubbed(world: dict[str, Any]) -> None:
    # One regex over a whole roster this size fails in Postgres ("invalid
    # memory alloc request"); the names go in batches instead.
    from sqlalchemy import insert

    async with get_session_factory()() as s:
        school = School(name="Big High", contact_name="C", contact_email="c@big.org")
        s.add(school)
        await s.flush()
        await s.execute(insert(User), [
            {"email": f"kid{i}@big.org", "password_hash": "x", "grade_level": 9, "role": "student",
             "name": f"Kid{i:04d} Family{i:04d}", "school_id": school.id}
            for i in range(3000)
        ])
        from api.models.llm_payload import LLMPayload
        prompt = LLMPayload(sha256="b" * 64, text="Rubric: Kid2999 Family2999 drops signs", char_len=38,
                            kind="system_prompt", function="ai_grading")
        s.add(prompt)
        await s.flush()
        prompt_id = prompt.id
        call = _call(OLD, "Kid0000 and Kid2999 Family2999 (kid1500@big.org) swapped work",
                     user_id=world["teacher_id"], school_id=school.id, system_prompt_id=prompt.id)
        s.add(call)
        await s.commit()
        call_id = call.id

    await run_retention_now()
    row = await _call_row(call_id)
    assert row.input_text == f"{NAME_PLACEHOLDER} and {NAME_PLACEHOLDER} ({NAME_PLACEHOLDER}) swapped work"
    assert row.deidentified_at is not None
    # The prompt's scrub runs 6,000 names in several statements.
    assert (await _payload(prompt_id)).text == f"Rubric: {NAME_PLACEHOLDER} drops signs"


async def run_retention_now() -> dict[str, int]:
    async with get_session_factory()() as s:
        return await run_retention(s, now=NOW)


async def test_eval_copy_keeps_the_work_and_drops_every_identifier(world: dict[str, Any]) -> None:
    """What stays is what evals need (the problem, the work, the AI's
    output); what goes is anything that leads back to someone: links in
    call_metadata, the generation job, emails and phone numbers even
    without a roster, and the school's teachers' names."""
    ids = await _seed(world)
    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world["teacher_id"]).values(name="Grace Okafor"))
        call = _call(OLD, "Solve 2x+3=7. Ms Okafor says call 610-555-0142 or mail kid@home.net; x=2",
                     user_id=world["teacher_id"], school_id=ids["school_id"],
                     call_metadata={"check_id": "c1", "student_id": "s1", "phase": "grade", "problem_id": "p1"})
        s.add(call)
        await s.commit()
        call_id = call.id
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    row = await _call_row(call_id)
    assert row.input_text == (
        f"Solve 2x+3=7. Ms {NAME_PLACEHOLDER} says call {NAME_PLACEHOLDER} or mail {NAME_PLACEHOLDER}; x=2"
    )
    assert row.call_metadata == {"phase": "grade", "problem_id": "p1"}
    assert row.school_id is None and row.user_id is None


async def test_an_opted_in_school_with_a_long_window_loses_text_at_60_days(world: dict[str, Any]) -> None:
    ids = await _seed(world)
    async with get_session_factory()() as s:
        await s.execute(update(School).where(School.id == ids["school_id"]).values(ai_log_retention_days=90))
        await s.commit()
        await run_retention(s, now=NOW)
    # Past 60 days the call loses its school, so its text can't wait for 90.
    old = await _call_row(ids["student_old"])
    assert old.input_text is None and old.school_id is None
    assert (await _call_row(ids["student_recent"])).input_text == "Ava says x=2"


async def test_calls_an_account_delete_already_scrubbed_still_get_the_60_day_pass(world: dict[str, Any]) -> None:
    """Account deletion de-identifies a person's calls but keeps their school
    for cost reporting; at 60 days they get the full pass like any other."""
    from api.models.course import Course

    ids = await _seed(world)
    async with get_session_factory()() as s:
        s.add(Course(name="Lincoln HS Algebra P3", subject="math", school_id=ids["school_id"]))
        call = _call(OLD, "Ava's note: ask lee.ava@lincolnsd.org, see Lincoln HS Algebra P3",
                     school_id=ids["school_id"], deidentified_at=OLD,
                     call_metadata={"check_id": "c1", "generation_job_id": "j1", "phase": "grade"})
        s.add(call)
        await s.commit()
        call_id = call.id
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    row = await _call_row(call_id)
    assert row.school_id is None and row.call_metadata == {"phase": "grade"}
    assert row.input_text == f"{NAME_PLACEHOLDER}'s note: ask {NAME_PLACEHOLDER}, see {NAME_PLACEHOLDER}"
    async with get_session_factory()() as s:
        assert (await run_retention(s, now=NOW))["deidentified"] == 0


async def _prompt(text: str) -> Any:
    from api.models.llm_payload import LLMPayload

    async with get_session_factory()() as s:
        p = LLMPayload(sha256=uuid.uuid4().hex + uuid.uuid4().hex, text=text, char_len=len(text),
                       kind="system_prompt", function="ai_grading")
        s.add(p)
        await s.commit()
        return p


async def _payload(payload_id: uuid.UUID) -> Any:
    from api.models.llm_payload import LLMPayload

    async with get_session_factory()() as s:
        return await s.get(LLMPayload, payload_id)


async def test_a_prompt_naming_a_student_is_scrubbed_and_kept(world: dict[str, Any]) -> None:
    """A teacher's rubric notes can name a student. Once only de-identified
    calls use the prompt it is scrubbed like the calls, kept, stamped and
    re-keyed, so a new call sending the original text gets a fresh row."""
    ids = await _seed(world)
    prompt = await _prompt("Rubric: watch Ava Thompson's sign flips. Algebra notes from ms.t@radnor.org")
    async with get_session_factory()() as s:
        s.add(_call(OLD, "grade it", school_id=ids["school_id"], system_prompt_id=prompt.id))
        await s.commit()
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    kept = await _payload(prompt.id)
    assert kept is not None and kept.deidentified_at is not None
    assert kept.text == f"Rubric: watch {NAME_PLACEHOLDER}'s sign flips. Algebra notes from {NAME_PLACEHOLDER}"
    assert kept.char_len == len(kept.text) and kept.sha256 != prompt.sha256
    assert counts["prompts_deidentified"] >= 1
    async with get_session_factory()() as s:
        assert (await run_retention(s, now=NOW))["prompts_deidentified"] == 0  # never scrubbed again


async def test_a_template_prompt_stays_byte_identical(world: dict[str, Any]) -> None:
    ids = await _seed(world)
    text = "You grade algebra homework. Full credit needs x = 2 and the work shown.\n\n  Be kind."
    prompt = await _prompt(text)
    async with get_session_factory()() as s:
        s.add(_call(OLD, "grade it", school_id=ids["school_id"], system_prompt_id=prompt.id))
        await s.commit()
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    kept = await _payload(prompt.id)
    assert kept.text == text and kept.sha256 == prompt.sha256 and kept.deidentified_at is not None


async def test_a_prompt_a_recent_call_still_uses_is_left_alone(world: dict[str, Any]) -> None:
    ids = await _seed(world)
    prompt = await _prompt("Rubric: watch Ava Thompson's sign flips.")
    async with get_session_factory()() as s:
        s.add_all([_call(OLD, "old", school_id=ids["school_id"], system_prompt_id=prompt.id),
                   _call(RECENT, "new", school_id=ids["school_id"], system_prompt_id=prompt.id)])
        await s.commit()
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    kept = await _payload(prompt.id)
    assert kept.text == prompt.text and kept.deidentified_at is None


async def test_a_prompt_shared_with_an_unstamped_students_call_keeps_the_schools_scrub(
    world: dict[str, Any],
) -> None:
    """A call takes its student's school stamp, so one class's calls can be
    split between the school and no school. The prompt both used must
    still lose the school's roster names, not only emails and phones."""
    from api.models.llm_payload import LLMPayloadSource

    ids = await _seed(world)
    prompt = await _prompt("Rubric: watch Ava Thompson's sign flips.")
    async with get_session_factory()() as s:
        s.add_all([_call(OLD, "a", school_id=ids["school_id"], system_prompt_id=prompt.id),
                   _call(OLD, "b", user_id=world["outsider_id"], system_prompt_id=prompt.id)])
        await s.commit()
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    kept = await _payload(prompt.id)
    assert kept.text == f"Rubric: watch {NAME_PLACEHOLDER}'s sign flips." and kept.deidentified_at is not None
    async with get_session_factory()() as s:
        assert (await s.execute(select(LLMPayloadSource))).first() is None  # scratch notes cleared


async def test_a_prompt_two_schools_share_is_scrubbed_with_both_rosters(world: dict[str, Any]) -> None:
    ids = await _seed(world)
    async with get_session_factory()() as s:
        other = School(name="Lower Merion", contact_name="L", contact_email="l@lm.org")
        s.add(other)
        await s.flush()
        s.add(User(email="omar.k@lm.org", password_hash="x", grade_level=9, role="student", name="Omar Khan",
                   school_id=other.id))
        await s.commit()
        other_id = other.id
    prompt = await _prompt("Watch Ava Thompson and Omar Khan.")
    async with get_session_factory()() as s:
        s.add_all([_call(OLD, "a", school_id=ids["school_id"], system_prompt_id=prompt.id),
                   _call(OLD, "b", school_id=other_id, system_prompt_id=prompt.id)])
        await s.commit()
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    assert (await _payload(prompt.id)).text == f"Watch {NAME_PLACEHOLDER} and {NAME_PLACEHOLDER}."


async def test_prompt_notes_are_kept_once_per_source(world: dict[str, Any]) -> None:
    from sqlalchemy import func

    from api.models.llm_payload import LLMPayloadSource

    ids = await _seed(world)
    prompt = await _prompt("Rubric: watch Ava Thompson's sign flips.")
    async with get_session_factory()() as s:
        s.add_all([_call(OLD, "a", school_id=ids["school_id"], system_prompt_id=prompt.id),
                   _call(OLD + timedelta(days=1), "b", school_id=ids["school_id"], system_prompt_id=prompt.id),
                   _call(RECENT, "live", school_id=ids["school_id"], system_prompt_id=prompt.id)])
        await s.commit()
    # Two days' passes each de-identify one of the school's calls.
    for day in (NOW, NOW + timedelta(days=1)):
        async with get_session_factory()() as s:
            await run_retention(s, now=day)
    async with get_session_factory()() as s:
        assert (await s.execute(select(func.count()).select_from(LLMPayloadSource))).scalar() == 1
    assert (await _payload(prompt.id)).deidentified_at is None  # still live


async def test_a_prompt_no_pass_noted_still_loses_emails_and_phones(world: dict[str, Any]) -> None:
    await _seed(world)
    prompt = await _prompt("Questions to the teacher at ms.t@radnor.org or 610-555-0142.")
    async with get_session_factory()() as s:
        s.add(_call(OLD, "x", system_prompt_id=prompt.id, deidentified_at=OLD))
        await s.commit()
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    kept = await _payload(prompt.id)
    assert kept.text == f"Questions to the teacher at {NAME_PLACEHOLDER} or {NAME_PLACEHOLDER}."
    assert kept.deidentified_at is not None
