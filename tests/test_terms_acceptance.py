"""Users agree to the current Terms and Privacy Policy, and we record it.

At signup the checkbox is required. Anyone whose recorded version isn't
the current one (everyone who signed up before this was recorded, and
everyone after a material policy change) gets `needs_terms_acceptance`
from /auth/me until they agree on the one-time screen.
"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select, update

from api.core.terms import TERMS_VERSION
from api.database import get_session_factory
from api.models.user import User

from .conftest import auth_headers, make_join_code


async def _signup(client: AsyncClient, email: str, **extra: object) -> object:
    return await client.post("/v1/auth/register", json={
        "email": email, "password": "StrongPass1", "name": "Kid",
        "grade_level": 9, "join_code": await make_join_code(), **extra,
    })


async def test_signup_without_agreeing_is_refused(client: AsyncClient) -> None:
    for extra in ({}, {"accept_terms": False}):
        r = await _signup(client, "no.terms@example.com", **extra)
        assert r.status_code == 400, r.text
        assert "Terms of Service" in r.json()["detail"]
    async with get_session_factory()() as s:
        assert (await s.execute(select(User).where(User.email == "no.terms@example.com"))).first() is None


async def test_signup_records_the_version_and_time(client: AsyncClient) -> None:
    r = await _signup(client, "agrees@example.com", accept_terms=True)
    assert r.status_code == 201, r.text
    async with get_session_factory()() as s:
        user = (await s.execute(select(User).where(User.email == "agrees@example.com"))).scalar_one()
    assert user.terms_version == TERMS_VERSION and user.terms_accepted_at is not None
    me = await client.get("/v1/auth/me", headers=auth_headers(r.json()["access_token"]))
    assert me.json()["needs_terms_acceptance"] is False


async def test_older_or_missing_agreement_is_asked_once(client: AsyncClient) -> None:
    r = await _signup(client, "older@example.com", accept_terms=True)
    headers = auth_headers(r.json()["access_token"])
    for stale in (None, "2026-05-24"):
        async with get_session_factory()() as s:
            await s.execute(update(User).where(User.email == "older@example.com").values(terms_version=stale))
            await s.commit()
        assert (await client.get("/v1/auth/me", headers=headers)).json()["needs_terms_acceptance"] is True
        assert (await client.post("/v1/auth/me/accept-terms", headers=headers)).status_code == 204
        assert (await client.get("/v1/auth/me", headers=headers)).json()["needs_terms_acceptance"] is False
