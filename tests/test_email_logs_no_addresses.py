"""Email sends never write recipient addresses (or subjects, which can
carry a course or a person's name) to the logs: logs outlive the people
they would name and reach every log sink."""

from __future__ import annotations

import logging

import pytest
from httpx import AsyncClient

from api.core import email as mod

TO = ["ava.thompson@school.org"]


@pytest.mark.parametrize("outcome", ["no_key", "sent", "failed"])
async def test_email_logs_carry_no_address(
    outcome: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(mod.settings, "resend_api_key", "" if outcome == "no_key" else "re_fake")

    def send(_: dict) -> None:
        if outcome == "failed":
            raise RuntimeError("resend down")

    monkeypatch.setattr(mod.resend.Emails, "send", send)
    with caplog.at_level(logging.DEBUG, logger=mod.logger.name):
        await mod.deliver_email(to=TO, subject="Ava Thompson's invite to Algebra", html="<p>hi</p>")
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert logged  # something was logged
    assert "ava.thompson" not in logged and "Ava Thompson" not in logged


async def test_inviting_a_student_logs_no_address(
    client: AsyncClient, world: dict, caplog: pytest.LogCaptureFixture,
) -> None:
    from sqlalchemy import select

    from api.database import get_session_factory
    from api.models.assignment import Assignment
    from api.models.section import Section
    from tests.conftest import auth_headers

    async with get_session_factory()() as s:
        course_id = (await s.execute(select(Assignment.course_id).where(
            Assignment.id == world["assignment_id"]))).scalar_one()
        section_id = (await s.execute(select(Section.id).where(Section.course_id == course_id))).scalars().first()
        from api.models.course import CourseTeacher
        if not (await s.execute(select(CourseTeacher).where(
                CourseTeacher.course_id == course_id, CourseTeacher.teacher_id == world["teacher_id"]))).first():
            s.add(CourseTeacher(course_id=course_id, teacher_id=world["teacher_id"], role="owner"))
            await s.commit()
    with caplog.at_level(logging.INFO):
        r = await client.post(f"/v1/teacher/courses/{course_id}/sections/{section_id}/invites",
                              json={"email": "new.kid@school.org"}, headers=auth_headers(world["teacher_token"]))
    assert r.status_code == 200, r.text
    assert "new.kid" not in " ".join(rec.getMessage() for rec in caplog.records)
