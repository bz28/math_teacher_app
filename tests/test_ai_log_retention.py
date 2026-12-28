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
            "rolled_up": 0, "deidentified": 0, "text_deleted": 0, "prompts_deidentified": 0, "schools_failed": 0,
            "unschooled_failed": 0, "prompts_failed": 0,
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
    assert set(r.json()) == {"rolled_up", "deidentified", "text_deleted", "prompts_deidentified",
                           "schools_failed", "unschooled_failed", "prompts_failed"}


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


async def _two_prompts_scrubbing_alike(school_id: uuid.UUID | None, **links: Any) -> list[Any]:
    """Two distinct old prompts one source used, which scrub to the same text."""
    prompts = [await _prompt("Notes from ms.t@radnor.org"), await _prompt("Notes from mr.k@radnor.org")]
    async with get_session_factory()() as s:
        s.add_all([_call(OLD, f"grade {i}", school_id=school_id, system_prompt_id=p.id, **links)
                   for i, p in enumerate(prompts)])
        await s.commit()
    return prompts


async def test_a_school_with_several_old_prompts_is_noted_and_scrubbed(world: dict[str, Any]) -> None:
    """The daily 500 since 2026-12-23: a school whose old calls used two or
    more prompts. The notes are inserted from a SELECT, which must give each
    row an id of its own (a Python-side default is rendered once, as one
    bound value, for every row: duplicate key on llm_payload_sources_pkey)."""
    ids = await _seed(world)
    prompts = await _two_prompts_scrubbing_alike(ids["school_id"])
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["prompts_deidentified"] == 2
    kept = [await _payload(p.id) for p in prompts]
    assert {k.text for k in kept} == {f"Notes from {NAME_PLACEHOLDER}"}
    assert all(k.deidentified_at is not None for k in kept)
    assert kept[0].sha256 != kept[1].sha256  # identical scrubbed text, two rows, no collision
    async with get_session_factory()() as s:
        assert (await run_retention(s, now=NOW))["prompts_deidentified"] == 0


async def test_a_person_with_no_school_and_several_old_prompts(world: dict[str, Any]) -> None:
    """The same multi-row note insert on the no-school paths (1b and 1c)."""
    await _seed(world)
    mine = await _two_prompts_scrubbing_alike(None, user_id=world["outsider_id"])
    nobodys = [await _prompt("Ask ms.t@radnor.org"), await _prompt("Ask mr.k@radnor.org")]
    async with get_session_factory()() as s:
        s.add_all([_call(OLD, "x", system_prompt_id=p.id) for p in nobodys])
        await s.commit()
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["prompts_deidentified"] == 4
    assert all([(await _payload(p.id)).deidentified_at is not None for p in [*mine, *nobodys]])


async def test_a_prompt_scrubbing_to_text_already_stored_keeps_both_rows(world: dict[str, Any]) -> None:
    """A prompt whose scrubbed text is already a stored prompt (one a live
    call sends) is re-keyed off its own id, so neither row is disturbed."""
    import hashlib

    from api.models.llm_payload import LLMPayload

    ids = await _seed(world)
    scrubbed = f"Notes from {NAME_PLACEHOLDER}"
    async with get_session_factory()() as s:
        existing = LLMPayload(sha256=hashlib.sha256(scrubbed.encode()).hexdigest(), text=scrubbed,
                              char_len=len(scrubbed), kind="system_prompt", function="ai_grading")
        s.add(existing)
        await s.flush()
        s.add(_call(RECENT, "live", school_id=ids["school_id"], system_prompt_id=existing.id))
        await s.commit()
    prompts = await _two_prompts_scrubbing_alike(ids["school_id"])
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    shas = {(await _payload(p.id)).sha256 for p in prompts}
    assert len(shas) == 2 and existing.sha256 not in shas
    assert (await _payload(existing.id)).deidentified_at is None  # still live, untouched


async def test_a_pass_left_unfinished_completes_on_the_next_run(world: dict[str, Any]) -> None:
    """A pass that failed after committing some schools (their calls stamped
    and their prompt notes kept, the prompt step never reached) is picked
    up by the next run: the notes are used, not inserted again."""
    from sqlalchemy import func

    from api.core import ai_log_retention
    from api.models.llm_payload import LLMPayloadSource

    ids = await _seed(world)
    prompts = await _two_prompts_scrubbing_alike(ids["school_id"])

    async def fail(*_: Any, **__: Any) -> int:
        raise RuntimeError("the pass died before the prompt step")

    mp = pytest.MonkeyPatch()
    mp.setattr(ai_log_retention, "_deidentify_prompts", fail)
    try:
        async with get_session_factory()() as s:
            with pytest.raises(RuntimeError):
                await run_retention(s, now=NOW)
    finally:
        mp.undo()
    async with get_session_factory()() as s:
        notes = (await s.execute(select(func.count()).select_from(LLMPayloadSource))).scalar()
    assert notes == 2  # one per prompt, committed with the school
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["prompts_deidentified"] == 2 and counts["deidentified"] == 0
    assert all([(await _payload(p.id)).deidentified_at is not None for p in prompts])
    async with get_session_factory()() as s:
        assert (await s.execute(select(func.count()).select_from(LLMPayloadSource))).scalar() == 0


async def test_a_school_that_fails_does_not_hold_up_the_others(
    client: AsyncClient, world: dict[str, Any], _token: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One school's failure rolls back that school alone: every other
    school, and the prompt step, still go through, the endpoint answers 500
    with the counts, and the next pass finishes the failed school."""
    from api.core.ai_log_retention import _Rosters

    ids = await _seed(world)
    async with get_session_factory()() as s:
        broken = School(name="Lower Merion", contact_name="L", contact_email="l@lm.org")
        s.add(broken)
        await s.commit()
        broken_id = broken.id
    healthy = await _two_prompts_scrubbing_alike(ids["school_id"])
    stuck = await _prompt("Notes from ms.t@radnor.org, for Lower Merion")
    async with get_session_factory()() as s:
        stuck_call = _call(OLD, "grade it", school_id=broken_id, system_prompt_id=stuck.id)
        s.add(stuck_call)
        await s.commit()

    real = _Rosters.school

    async def school(self: Any, school_id: uuid.UUID) -> Any:
        if school_id == broken_id:
            raise RuntimeError("roster read failed")
        return await real(self, school_id)

    monkeypatch.setattr(_Rosters, "school", school)
    r = await client.post("/v1/internal/privacy/retention", headers={"X-Grading-Token": _token})
    assert r.status_code == 500
    counts = r.json()["detail"]
    assert counts["schools_failed"] == 1 and counts["prompts_deidentified"] == 2
    assert counts["prompts_failed"] == 0
    assert (await _call_row(ids["teacher_old"])).deidentified_at is not None
    assert all([(await _payload(p.id)).deidentified_at is not None for p in healthy])
    assert (await _call_row(stuck_call.id)).school_id == broken_id  # rolled back, still pending
    assert (await _payload(stuck.id)).text == stuck.text  # its prompt still live, untouched

    monkeypatch.setattr(_Rosters, "school", real)
    r = await client.post("/v1/internal/privacy/retention", headers={"X-Grading-Token": _token})
    assert r.status_code == 200 and r.json()["schools_failed"] == 0 and r.json()["prompts_deidentified"] == 1
    assert (await _payload(stuck.id)).text == f"Notes from {NAME_PLACEHOLDER}, for {NAME_PLACEHOLDER}"


async def test_a_stored_prompt_that_fails_does_not_hold_up_the_others(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """The prompt step commits per prompt: one that fails is rolled back and
    counted, the rest are stamped, and the next pass finishes it. The log
    line names no one (a database error's text carries the roster names)."""
    from api.core import ai_log_retention

    ids = await _seed(world)
    prompts = await _two_prompts_scrubbing_alike(ids["school_id"])
    real = ai_log_retention.deidentify_system_prompts
    broken = prompts[0].id

    async def scrub(db: Any, payload_ids: list[uuid.UUID], *a: Any, **kw: Any) -> int:
        if payload_ids == [broken]:
            raise RuntimeError("regexp failed on Ava Thompson")
        return await real(db, payload_ids, *a, **kw)

    monkeypatch.setattr(ai_log_retention, "deidentify_system_prompts", scrub)
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["prompts_failed"] == 1 and counts["prompts_deidentified"] == 1
    assert (await _payload(broken)).deidentified_at is None
    assert (await _payload(prompts[1].id)).deidentified_at is not None
    assert "Ava" not in caplog.text and "RuntimeError" in caplog.text

    monkeypatch.setattr(ai_log_retention, "deidentify_system_prompts", real)
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["prompts_failed"] == 0 and counts["prompts_deidentified"] == 1
    assert (await _payload(broken)).text == f"Notes from {NAME_PLACEHOLDER}"


async def _metadata_shapes(name: str, **links: Any) -> dict[str, uuid.UUID]:
    """One old call per shape call_metadata takes in prod: SQL NULL, the
    jsonb literal null (what an explicit None used to store), an object."""
    from sqlalchemy import text

    async with get_session_factory()() as s:
        calls = {"sql_null": _call(OLD, f"{name} a", **links),
                 "json_null": _call(OLD, f"{name} b", **links),
                 "object": _call(OLD, f"{name} c", call_metadata={"student_id": "x", "phase": "p"}, **links)}
        s.add_all(calls.values())
        await s.flush()
        await s.execute(text("UPDATE llm_calls SET call_metadata = NULL WHERE id = :i"), {"i": calls["sql_null"].id})
        await s.execute(text("UPDATE llm_calls SET call_metadata = 'null'::jsonb WHERE id = :i"),
                        {"i": calls["json_null"].id})
        await s.commit()
        return {k: c.id for k, c in calls.items()}


@pytest.mark.parametrize("schooled", [True, False])
async def test_calls_with_every_metadata_shape_are_deidentified(world: dict[str, Any], schooled: bool) -> None:
    """The 500 after the notes fix: `call_metadata - keys` raises "cannot
    delete from scalar" on the jsonb literal null, which 748 prod calls hold."""
    ids = await _seed(world)
    links = {"school_id": ids["school_id"]} if schooled else {"user_id": world["outsider_id"]}
    name = "Ava Thompson" if schooled else "Omar Diaz"
    shapes = await _metadata_shapes(name, **links)
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["schools_failed"] == 0
    for shape, call_id in shapes.items():
        row = await _call_row(call_id)
        assert row.deidentified_at is not None and row.school_id is None and row.user_id is None, shape
        assert name not in (row.input_text or ""), shape
    assert (await _call_row(shapes["object"])).call_metadata == {"phase": "p"}
    async with get_session_factory()() as s:
        assert (await run_retention(s, now=NOW))["deidentified"] == 0


async def test_a_person_with_no_school_that_fails_does_not_hold_up_the_others(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1b commits per person. A failed person's calls are left for the next
    pass (stamped now, their name would stay in the text); 1c still stamps
    every other no-school call."""
    from api.core import ai_log_retention

    ids = await _seed(world)
    async with get_session_factory()() as s:
        other = User(email="lee.k@x.org", password_hash="x", grade_level=9, role="student", name="Lee Kim")
        s.add(other)
        await s.flush()
        lee_call, nobody_call = (_call(OLD, "Lee Kim wrote x=3", user_id=other.id),
                                 _call(OLD, "nobody's, mail a@b.org"))
        s.add_all([lee_call, nobody_call])
        await s.commit()
    real = ai_log_retention.scrub_llm_call_text

    async def scrub(db: Any, condition: Any, patterns: list[str]) -> None:
        if any("Lee" in p for p in patterns):
            raise RuntimeError("failed on Lee Kim")
        await real(db, condition, patterns)

    monkeypatch.setattr(ai_log_retention, "scrub_llm_call_text", scrub)
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["unschooled_failed"] == 1
    assert (await _call_row(ids["outsider_old"])).deidentified_at is not None  # Omar went through
    assert (await _call_row(lee_call.id)).deidentified_at is None
    assert (await _call_row(nobody_call.id)).input_text == f"nobody's, mail {NAME_PLACEHOLDER}"

    monkeypatch.setattr(ai_log_retention, "scrub_llm_call_text", real)
    async with get_session_factory()() as s:
        counts = await run_retention(s, now=NOW)
    assert counts["unschooled_failed"] == 0
    lee = await _call_row(lee_call.id)
    assert lee.deidentified_at is not None and lee.input_text == f"{NAME_PLACEHOLDER} wrote x=3"


async def test_a_no_school_call_linked_to_two_people_loses_both_names(world: dict[str, Any]) -> None:
    """A teacher with no school stamp working on a student's chat: the call
    names both, and is stamped only once both are scrubbed from it."""
    await _seed(world)
    async with get_session_factory()() as s:
        teacher = User(email="t.ross@x.org", password_hash="x", grade_level=12, role="teacher", name="Tara Ross")
        s.add(teacher)
        await s.flush()
        chat = Session(user_id=world["outsider_id"], problem="p", problem_type="linear", exchanges=[])
        s.add(chat)
        await s.flush()
        call = _call(OLD, "Tara Ross helps Omar Diaz", user_id=teacher.id, session_id=chat.id)
        s.add(call)
        await s.commit()
    async with get_session_factory()() as s:
        await run_retention(s, now=NOW)
    row = await _call_row(call.id)
    assert row.deidentified_at is not None
    assert row.input_text == f"{NAME_PLACEHOLDER} helps {NAME_PLACEHOLDER}"
