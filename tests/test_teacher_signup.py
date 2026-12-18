"""Self-serve teacher signup: pending signup → email link → account + trial.

api/routes/teacher_signup.py. The confirmation email is captured by
patching `deliver_email`, and the token read out of its link, so each
test walks the real flow a teacher does.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from api.config import settings
from api.core.auth import hash_password
from api.database import get_session_factory
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.teacher_signup import TeacherSignup
from api.models.user import User
from tests.conftest import auth_headers

SIGNUP_URL = "/v1/auth/teacher-signup"
VERIFY_URL = "/v1/auth/teacher-signup/verify"
RESEND_URL = "/v1/auth/teacher-signup/resend"
PASSWORD = "StrongPass1"


class _Outbox:
    """Captures confirmation emails; `token()` is the last link's token."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def deliver(self, *, to: list[str], subject: str, html: str) -> bool:
        self.sent.append({"to": to, "subject": subject, "html": html})
        return True

    def token(self) -> str:
        m = re.search(r"/verify-email\?token=([\w-]+)", self.sent[-1]["html"])
        assert m, self.sent[-1]["html"]
        return m.group(1)


@pytest.fixture
def outbox() -> Any:
    box = _Outbox()
    with patch("api.routes.teacher_signup.deliver_email", box.deliver):
        yield box


def _email() -> str:
    return f"Teacher_{uuid.uuid4().hex[:8]}@school.org"


async def _signup(client: AsyncClient, email: str, **extra: Any) -> Any:
    return await client.post(SIGNUP_URL, json={
        "name": "Ms. Rivera", "email": email, "password": PASSWORD, **extra,
    })


async def _user(email: str) -> User | None:
    async with get_session_factory()() as s:
        return (await s.execute(
            select(User).where(func.lower(User.email) == email.lower())
        )).scalar_one_or_none()


async def test_signup_confirms_email_before_any_account_exists(
    client: AsyncClient, outbox: _Outbox,
) -> None:
    email = _email()
    r = await _signup(client, email, school_name="  Lincoln High  ")
    assert r.status_code == 202, r.text
    assert r.json()["email"] == email
    # Nothing to sign in to until the link is clicked.
    assert await _user(email) is None
    assert outbox.sent[-1]["to"] == [email]

    r = await client.post(VERIFY_URL, json={"token": outbox.token()})
    assert r.status_code == 200, r.text
    me = await client.get("/v1/auth/me", headers=auth_headers(r.json()["access_token"]))
    assert me.status_code == 200
    assert me.json()["role"] == "teacher"
    assert me.json()["email"] == email  # as typed, so sign-in matches

    user = await _user(email)
    assert user is not None and user.signup_school_name == "Lincoln High"
    async with get_session_factory()() as s:
        school = await s.get(School, user.school_id)
        assert school is not None
        assert school.kind == SCHOOL_KIND_INDIVIDUAL
        assert school.trial_ends_at is not None
        expected = datetime.now(UTC) + timedelta(days=settings.teacher_trial_days)
        assert abs((school.trial_ends_at - expected).total_seconds()) < 60
        pending = (await s.execute(
            select(TeacherSignup).where(func.lower(TeacherSignup.email) == email.lower())
        )).scalar_one_or_none()
        assert pending is None


async def test_a_link_works_once(client: AsyncClient, outbox: _Outbox) -> None:
    await _signup(client, _email())
    token = outbox.token()
    assert (await client.post(VERIFY_URL, json={"token": token})).status_code == 200
    again = await client.post(VERIFY_URL, json={"token": token})
    assert again.status_code == 400
    assert "already used" in again.json()["detail"]


async def test_an_expired_link_is_refused(client: AsyncClient, outbox: _Outbox) -> None:
    email = _email()
    await _signup(client, email)
    async with get_session_factory()() as s:
        row = (await s.execute(
            select(TeacherSignup).where(TeacherSignup.email == email)
        )).scalar_one()
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await s.commit()
    r = await client.post(VERIFY_URL, json={"token": outbox.token()})
    assert r.status_code == 410
    assert await _user(email) is None


async def test_signup_for_a_registered_email_is_refused(
    client: AsyncClient, outbox: _Outbox,
) -> None:
    email = _email()
    async with get_session_factory()() as s:
        s.add(User(
            email=email.lower(), password_hash=hash_password("x"),
            grade_level=8, role="student", name="Existing",
        ))
        await s.commit()
    r = await _signup(client, email)  # different case, same address
    assert r.status_code == 409
    assert outbox.sent == []


async def test_signing_up_again_replaces_the_earlier_link(
    client: AsyncClient, outbox: _Outbox,
) -> None:
    email = _email()
    await _signup(client, email)
    first = outbox.token()
    await _signup(client, email.lower())
    second = outbox.token()
    assert (await client.post(VERIFY_URL, json={"token": first})).status_code == 400
    assert (await client.post(VERIFY_URL, json={"token": second})).status_code == 200
    async with get_session_factory()() as s:
        n = (await s.execute(
            select(func.count(User.id)).where(func.lower(User.email) == email.lower())
        )).scalar_one()
    assert n == 1


async def test_resend_sends_a_fresh_link_and_says_nothing_about_unknown_emails(
    client: AsyncClient, outbox: _Outbox,
) -> None:
    unknown = await client.post(RESEND_URL, json={"email": _email()})
    assert unknown.status_code == 202
    assert outbox.sent == []

    email = _email()
    await _signup(client, email)
    old = outbox.token()
    r = await client.post(RESEND_URL, json={"email": email})
    assert r.status_code == 202
    assert len(outbox.sent) == 2
    assert (await client.post(VERIFY_URL, json={"token": old})).status_code == 400
    assert (await client.post(VERIFY_URL, json={"token": outbox.token()})).status_code == 200


async def test_signing_in_before_confirming_says_to_confirm(
    client: AsyncClient, outbox: _Outbox,
) -> None:
    email = _email()
    await _signup(client, email)
    r = await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 403
    assert "Confirm your email" in r.json()["detail"]
    # The wrong password learns nothing beyond the usual answer.
    wrong = await client.post("/v1/auth/login", json={"email": email, "password": "nope-nope"})
    assert wrong.status_code == 401
    # Once confirmed, the same password signs in.
    await client.post(VERIFY_URL, json={"token": outbox.token()})
    ok = await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert ok.status_code == 200


async def test_an_account_made_meanwhile_wins_over_the_pending_signup(
    client: AsyncClient, outbox: _Outbox,
) -> None:
    """Invited by their school after signing up: confirming the old link
    must not make a second account."""
    email = _email()
    await _signup(client, email)
    async with get_session_factory()() as s:
        s.add(User(
            email=email, password_hash=hash_password("x"),
            grade_level=8, role="student", name="Invited",
        ))
        await s.commit()
    r = await client.post(VERIFY_URL, json={"token": outbox.token()})
    assert r.status_code == 409
    user = await _user(email)
    assert user is not None and user.name == "Invited"


@pytest.mark.parametrize("body", [
    {"name": "  ", "email": "a@b.org", "password": PASSWORD},
    {"name": "Ms. R", "email": "a@b.org", "password": "short"},
    {"name": "Ms. R", "email": "not-an-email", "password": PASSWORD},
    {"name": "Ms. R", "email": "a@b.org", "password": PASSWORD, "school_name": "x" * 201},
])
async def test_signup_validates_its_fields(
    client: AsyncClient, outbox: _Outbox, body: dict[str, Any],
) -> None:
    r = await client.post(SIGNUP_URL, json=body)
    assert r.status_code == 422
    assert outbox.sent == []
