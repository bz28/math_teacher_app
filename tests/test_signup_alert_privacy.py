"""The founders' new-signup email must carry no student identity.

Inboxes are a copy of student data that no deletion request reaches, and
the privacy policy promises student data goes nowhere but the product.
Teachers are adult customers, so their details stay in the alert.
"""

from __future__ import annotations

import asyncio

import pytest
from httpx import AsyncClient

from api.config import settings
from api.routes import auth as auth_routes

from .conftest import make_join_code, make_teacher_invite


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    captured: list[dict[str, object]] = []

    async def fake_send_email(**kwargs: object) -> None:
        captured.append(kwargs)

    monkeypatch.setattr(settings, "admin_alert_emails", ["founders@example.com"])
    monkeypatch.setattr(auth_routes, "send_email", fake_send_email)
    return captured


async def _drain() -> None:
    # The alert is fire-and-forget (asyncio.create_task); let it run.
    for _ in range(5):
        await asyncio.sleep(0)


async def test_student_signup_alert_has_no_name_email_or_grade(
    client: AsyncClient, sent: list[dict[str, object]],
) -> None:
    r = await client.post("/v1/auth/register", json={"accept_terms": True,
        "email": "kid.private@example.com", "password": "StrongPass1",
        "name": "Zelda Quixote", "grade_level": 7, "join_code": await make_join_code(),
    })
    assert r.status_code == 201, r.text
    await _drain()

    assert len(sent) == 1
    body = f"{sent[0]['subject']} {sent[0]['html']}"
    assert "Zelda" not in body and "Quixote" not in body
    assert "kid.private" not in body
    assert "Grade" not in body
    assert "student" in body  # still says a student signed up


async def test_teacher_signup_alert_keeps_contact_details(
    client: AsyncClient, sent: list[dict[str, object]],
) -> None:
    email = "ms.teacher@example.com"
    r = await client.post("/v1/auth/register", json={"accept_terms": True,
        "email": email, "password": "StrongPass1", "name": "Ada Teacher",
        "grade_level": 12, "role": "teacher", "invite_token": await make_teacher_invite(email),
    })
    assert r.status_code == 201, r.text
    await _drain()

    assert len(sent) == 1
    assert "Ada Teacher" in str(sent[0]["html"]) and email in str(sent[0]["html"])
