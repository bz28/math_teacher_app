"""Deleting an account erases the person, not just their user row.

Submissions and grades cascade from the user. Tutoring sessions (the
chats) and the AI call log only SET NULL, so before this they outlived
the account with the person's words in them. Now the chats are deleted
and the AI calls are de-identified: no link back to the person, their
name and email replaced in the logged text, cost figures kept.
"""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select, update

from api.core.auth import create_access_token, hash_password
from api.core.deidentify import NAME_PLACEHOLDER, name_pattern
from api.database import get_session_factory
from api.models.assignment import Submission
from api.models.llm_call import LLMCall
from api.models.school import School
from api.models.section import Section
from api.models.session import Session
from api.models.teacher_report import TeacherReport
from api.models.user import User
from tests.conftest import auth_headers

STUDENT_NAME = "Ava Thompson"


async def _seed_trail(world: dict[str, Any], owner: str = "student_id") -> dict[str, uuid.UUID]:
    """The account (a student by default), renamed, with a chat, a submission, and AI calls tied
    to each (and one tied only to the user). Plus an unrelated call."""
    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world[owner]).values(name=STUDENT_NAME))
        student = (await s.execute(select(User).where(User.id == world[owner]))).scalar_one()
        section_id = (await s.execute(select(Section.id))).scalars().first()
        chat = Session(user_id=student.id, problem="x+1=2", problem_type="linear",
                       exchanges=[{"role": "student", "text": "I'm Ava, I think x=1"}])
        sub = Submission(assignment_id=world["assignment_id"], student_id=student.id, section_id=section_id)
        s.add_all([chat, sub])
        await s.flush()

        def call(**links: object) -> LLMCall:
            return LLMCall(
                function="step_chat", model="m", input_tokens=10, output_tokens=5,
                latency_ms=1.0, cost_usd=0.5,
                input_text=f"Student {STUDENT_NAME} ({student.email}) wrote: ava says x=1",
                output_text="Good work, Ava. Thompson's answer checks out.",
                **links,
            )

        linked = {
            "by_user": call(user_id=student.id),
            "by_session": call(session_id=chat.id),
            "by_submission": call(submission_id=sub.id),
        }
        other = LLMCall(function="step_chat", model="m", input_tokens=1, output_tokens=1,
                        latency_ms=1.0, cost_usd=0.1, input_text="Someone else, Ava Lee", output_text="ok",
                        user_id=world["outsider_id"])
        s.add_all([*linked.values(), other])
        await s.commit()
        return {"chat": chat.id, "submission": sub.id, "other": other.id,
                **{key: c.id for key, c in linked.items()}}


async def _assert_erased(ids: dict[str, uuid.UUID], email: str) -> None:
    async with get_session_factory()() as s:
        assert await s.get(Session, ids["chat"]) is None
        assert await s.get(Submission, ids["submission"]) is None
        for key in ("by_user", "by_session", "by_submission"):
            c = (await s.execute(select(LLMCall).where(LLMCall.id == ids[key]))).scalar_one()
            assert (c.user_id, c.session_id, c.submission_id) == (None, None, None), key
            logged = f"{c.input_text} {c.output_text}"
            for leak in ("Ava", "ava", "Thompson", email):
                assert leak not in logged, (key, leak, logged)
            assert NAME_PLACEHOLDER in logged
            assert c.cost_usd == 0.5  # spend reporting unaffected
        other = (await s.execute(select(LLMCall).where(LLMCall.id == ids["other"]))).scalar_one()
        assert other.input_text == "Someone else, Ava Lee"  # another person's log untouched
        assert other.user_id is not None


async def test_self_delete_erases_chats_and_deidentifies_ai_calls(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    # Teachers can delete their own account (students can't: below).
    ids = await _seed_trail(world, owner="teacher_id")
    async with get_session_factory()() as s:
        email = (await s.execute(select(User.email).where(User.id == world["teacher_id"]))).scalar_one()
    r = await client.request("DELETE", "/v1/auth/account",
                             headers=auth_headers(world["teacher_token"]), json={"password": "x"})
    assert r.status_code == 204, r.text
    await _assert_erased(ids, email)


async def test_students_cannot_delete_their_own_account(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    # Their records belong to the school (FERPA, the district's data
    # agreement): deletion goes through the school, then an admin.
    ids = await _seed_trail(world)
    async with get_session_factory()() as s:
        school = School(name="Radnor High", contact_name="C", contact_email="c@school.com")
        s.add(school)
        await s.flush()
        await s.execute(update(User).where(User.id == world["student_id"]).values(school_id=school.id))
        await s.commit()
    r = await client.request("DELETE", "/v1/auth/account",
                             headers=auth_headers(world["student_token"]), json={"password": "x"})
    assert r.status_code == 403
    assert "belongs to your school" in r.json()["detail"]
    async with get_session_factory()() as s:
        assert await s.get(User, world["student_id"]) is not None
        assert await s.get(Session, ids["chat"]) is not None


async def test_admin_delete_erases_chats_and_deidentifies_ai_calls(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    ids = await _seed_trail(world)
    async with get_session_factory()() as s:
        email = (await s.execute(select(User.email).where(User.id == world["student_id"]))).scalar_one()
        admin = User(email=f"adm_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                     grade_level=99, role="admin", name="Admin")
        s.add(admin)
        await s.commit()
        token = create_access_token(str(admin.id), "admin")
    r = await client.delete(f"/v1/admin/users/{world['student_id']}", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    await _assert_erased(ids, email)


def test_name_pattern_never_matches_lone_initials() -> None:
    # A lone letter would match the variables in the math ("A B" must not
    # turn "A = B" into "[name] = [name]"); the whole name still matches.
    assert name_pattern([]) is None
    assert name_pattern([None, "  "]) is None
    pattern = name_pattern(["A B"])
    assert pattern is not None and "|" not in pattern


async def test_teacher_delete_also_erases_their_preview_students_trail(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    # The preview shadow cascades away with the teacher; its chats must not
    # be left behind as orphans.
    async with get_session_factory()() as s:
        shadow = User(email=f"preview_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                      grade_level=8, role="student", name="Preview Student",
                      preview_owner_id=world["teacher_id"])
        s.add(shadow)
        await s.flush()
        chat = Session(user_id=shadow.id, problem="p", problem_type="t", exchanges=[])
        s.add(chat)
        await s.flush()
        call = LLMCall(function="step_chat", model="m", input_tokens=1, output_tokens=1,
                       latency_ms=1.0, cost_usd=0.1, input_text="Preview Student says hi",
                       output_text="ok", session_id=chat.id)
        s.add(call)
        await s.commit()
        chat_id, call_id = chat.id, call.id
    r = await client.request("DELETE", "/v1/auth/account",
                             headers=auth_headers(world["teacher_token"]), json={"password": "x"})
    assert r.status_code == 204, r.text
    async with get_session_factory()() as s:
        assert await s.get(Session, chat_id) is None
        c = await s.get(LLMCall, call_id)
        assert c is not None and c.session_id is None and "Preview" not in (c.input_text or "")


async def test_student_with_no_school_can_still_delete_their_account(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    # Joined a course that belongs to no school: there is no school to ask.
    r = await client.request("DELETE", "/v1/auth/account",
                             headers=auth_headers(world["student_token"]), json={"password": "x"})
    assert r.status_code == 204, r.text
    async with get_session_factory()() as s:
        assert await s.get(User, world["student_id"]) is None


async def test_deletes_clear_the_persons_name_from_teacher_reports(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    # A report outlives both people (its links SET NULL); their names in its
    # snapshot and the note must not.
    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world["student_id"]).values(name=STUDENT_NAME))
        report = TeacherReport(
            teacher_id=world["teacher_id"], teacher_name="Ms Teach", teacher_email="t@school.org",
            kind="grading", note="Ava's answer was right, the AI marked it wrong",
            student_id=world["student_id"], student_name=STUDENT_NAME,
        )
        s.add(report)
        await s.commit()
        report_id = report.id
    r = await client.request("DELETE", "/v1/auth/account",
                             headers=auth_headers(world["student_token"]), json={"password": "x"})
    assert r.status_code == 204, r.text
    async with get_session_factory()() as s:
        kept = await s.get(TeacherReport, report_id)
        assert kept is not None and kept.student_id is None and kept.student_name is None
        assert kept.note == f"{NAME_PLACEHOLDER}'s answer was right, the AI marked it wrong"
        assert kept.teacher_name == "Ms Teach"  # the teacher is still here

    r = await client.request("DELETE", "/v1/auth/account",
                             headers=auth_headers(world["teacher_token"]), json={"password": "x"})
    assert r.status_code == 204, r.text
    async with get_session_factory()() as s:
        kept = await s.get(TeacherReport, report_id)
        assert kept is not None and (kept.teacher_name, kept.teacher_email) == (None, None)


async def test_a_deleted_persons_email_leaves_the_activity_log(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    from api.models.activity_log import ActivityLog

    async with get_session_factory()() as s:
        email = (await s.execute(select(User.email).where(User.id == world["student_id"]))).scalar_one()
        old = ActivityLog(actor_role="admin", action="user.deactivate", target_type="user",
                          target_id=world["student_id"], action_metadata={"email": email.upper(), "role": "student"})
        admin = User(email=f"adm_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                     grade_level=99, role="admin", name="Admin")
        s.add_all([old, admin])
        await s.commit()
        old_id, token = old.id, create_access_token(str(admin.id), "admin")
    r = await client.delete(f"/v1/admin/users/{world['student_id']}", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    async with get_session_factory()() as s:
        kept = await s.get(ActivityLog, old_id)
        assert kept is not None and kept.action_metadata == {"email": "[deleted]", "role": "student"}
        rows = (await s.execute(select(ActivityLog.action_metadata))).scalars().all()
    assert all(email.lower() not in str(m).lower() for m in rows)


async def test_deleting_an_account_takes_their_name_out_of_stored_prompts(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """A teacher's rubric note can name the student; once the account is gone
    no roster knows the name, so the whole name leaves the stored prompt
    now. Only the whole name: a shared prompt keeps its ordinary words."""
    from api.models.llm_payload import LLMPayload

    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world["student_id"]).values(name=STUDENT_NAME))
        rubric = LLMPayload(sha256="c" * 64, text="Rubric: Ava Thompson drops the sign", char_len=35,
                            kind="system_prompt", function="ai_grading")
        shared = LLMPayload(sha256="d" * 64, text="Be kind. Ava may ask; an answer will wait.", char_len=42,
                            kind="system_prompt", function="ai_grading")
        s.add_all([rubric, shared])
        await s.flush()
        for prompt in (rubric, shared):
            s.add(LLMCall(function="ai_grading", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0,
                          cost_usd=0.1, user_id=world["student_id"], system_prompt_id=prompt.id))
        await s.commit()
        rubric_id, shared_id = rubric.id, shared.id
    r = await client.request("DELETE", "/v1/auth/account",
                             headers=auth_headers(world["student_token"]), json={"password": "x"})
    assert r.status_code == 204, r.text
    async with get_session_factory()() as s:
        kept = await s.get(LLMPayload, rubric_id)
        same = await s.get(LLMPayload, shared_id)
    assert kept is not None and kept.text == f"Rubric: {NAME_PLACEHOLDER} drops the sign"
    assert kept.sha256 != "c" * 64 and kept.deidentified_at is None
    assert same is not None and same.text == "Be kind. Ava may ask; an answer will wait." and same.sha256 == "d" * 64


async def test_a_prompt_scrubbed_twice_from_the_same_text_gets_distinct_keys(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """After a re-key, the next call sending the original text makes a new
    row with the original sha; scrubbing that one too must not collide."""
    from api.models.llm_payload import LLMPayload

    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world["student_id"]).values(name=STUDENT_NAME))
        first = LLMPayload(sha256="e" * 64, text="Watch Ava Thompson", char_len=18,
                           kind="system_prompt", function="ai_grading")
        s.add(first)
        await s.flush()
        s.add(LLMCall(function="ai_grading", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0,
                      cost_usd=0.1, user_id=world["student_id"], system_prompt_id=first.id))
        await s.commit()
        first_id = first.id
    from api.core.deidentify import deidentify_system_prompts
    async with get_session_factory()() as s:
        await deidentify_system_prompts(s, [first_id], [STUDENT_NAME], stamp=False)
        second = LLMPayload(sha256="e" * 64, text="Watch Ava Thompson", char_len=18,
                            kind="system_prompt", function="ai_grading")
        s.add(second)
        await s.flush()
        await deidentify_system_prompts(s, [second.id], [STUDENT_NAME], stamp=False)
        await s.commit()
        keys = (await s.execute(select(LLMPayload.sha256).where(LLMPayload.id.in_([first_id, second.id])))).scalars()
        assert len(set(keys)) == 2


async def test_a_short_whole_name_still_leaves_stored_prompts(client: AsyncClient, world: dict[str, Any]) -> None:
    from api.models.llm_payload import LLMPayload

    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world["student_id"]).values(name="Li"))
        prompt = LLMPayload(sha256="f" * 64, text="Rubric: Li drops the sign", char_len=25,
                            kind="system_prompt", function="ai_grading")
        s.add(prompt)
        await s.flush()
        s.add(LLMCall(function="ai_grading", model="m", input_tokens=1, output_tokens=1, latency_ms=1.0,
                      cost_usd=0.1, user_id=world["student_id"], system_prompt_id=prompt.id))
        await s.commit()
        prompt_id = prompt.id
    r = await client.request("DELETE", "/v1/auth/account",
                             headers=auth_headers(world["student_token"]), json={"password": "x"})
    assert r.status_code == 204, r.text
    async with get_session_factory()() as s:
        kept = await s.get(LLMPayload, prompt_id)
    assert kept is not None and kept.text == f"Rubric: {NAME_PLACEHOLDER} drops the sign"
