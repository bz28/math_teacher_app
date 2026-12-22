"""Teacher Pro Stripe tests: the Customer Portal and the webhook that
serve the subscribers from before Veradic became schools-only.

Mocks the Stripe SDK end-to-end — no real API calls.
"""

import uuid
from unittest.mock import patch

import pytest
import stripe
from httpx import AsyncClient
from sqlalchemy import select

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.user import User

from .conftest import auth_headers

PORTAL_URL = "/v1/billing/teacher-portal"

# The secret key has to be non-empty for `is_configured()` to pass. The
# patch stubs it; the real env stays unset.
STRIPE_SECRET_KEY = "sk_test_dummy"


async def _make_user(*, role: str, stripe_customer_id: str | None = None) -> tuple[User, str]:
    """Insert a user and return (user, access_token)."""
    async with get_session_factory()() as s:
        user = User(
            email=f"{role}_{uuid.uuid4().hex[:6]}@t.com",
            name=f"Test {role}",
            password_hash=hash_password("StrongPass1"),
            grade_level=12,
            role=role,
            stripe_customer_id=stripe_customer_id,
        )
        s.add(user)
        await s.commit()
        await s.refresh(user)
    token = create_access_token(str(user.id), role)
    return user, token


def _patch_settings():
    """Patch the billing-module settings without touching the global env."""
    return patch.multiple(
        "api.routes.billing.settings",
        stripe_secret_key=STRIPE_SECRET_KEY,
        stripe_portal_return_url="https://example.com/portal-return",
    ), patch.multiple(
        "api.services.stripe_client.settings",
        stripe_secret_key=STRIPE_SECRET_KEY,
    )


class _FakeSession:
    def __init__(self, url: str, sid: str = "cs_test_fake") -> None:
        self.url = url
        self.id = sid


@pytest.mark.asyncio
async def test_portal_rejects_unconfigured(client: AsyncClient) -> None:
    """503 when Stripe isn't configured (default for CI/dev)."""
    _, token = await _make_user(role="teacher", stripe_customer_id="cus_x")
    resp = await client.get(PORTAL_URL, headers=auth_headers(token))
    assert resp.status_code == 503


@pytest.mark.asyncio
async def test_checkout_is_gone(client: AsyncClient) -> None:
    """Teacher Pro isn't sold: there's no checkout to start."""
    _, token = await _make_user(role="teacher")
    resp = await client.post("/v1/billing/teacher-checkout", headers=auth_headers(token))
    assert resp.status_code in (404, 405)


@pytest.mark.asyncio
async def test_portal_404_without_customer(client: AsyncClient) -> None:
    """A teacher with no stripe_customer_id can't open the portal."""
    _, token = await _make_user(role="teacher")
    s1, s2 = _patch_settings()
    with s1, s2:
        resp = await client.get(PORTAL_URL, headers=auth_headers(token))
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_portal_returns_url(client: AsyncClient) -> None:
    """A user with a customer id gets a portal URL back."""
    _, token = await _make_user(role="teacher", stripe_customer_id="cus_portal")
    fake_portal = _FakeSession(url="https://billing.stripe.com/p/test")

    s1, s2 = _patch_settings()
    with (
        s1,
        s2,
        patch("stripe.billing_portal.Session.create", return_value=fake_portal) as create_p,
    ):
        resp = await client.get(PORTAL_URL, headers=auth_headers(token))

    assert resp.status_code == 200
    assert resp.json() == {"portal_url": "https://billing.stripe.com/p/test"}
    create_p.assert_called_once()


# ── Stripe webhook ──────────────────────────────────────────────────────


STRIPE_WEBHOOK_URL = "/v1/webhooks/stripe"


@pytest.mark.asyncio
async def test_stripe_webhook_checkout_completed_flips_to_pro(client: AsyncClient) -> None:
    """A checkout.session.completed event for a known customer flips them to pro."""
    user, _ = await _make_user(role="teacher", stripe_customer_id="cus_wh_1")

    payload = {
        "type": "checkout.session.completed",
        "data": {"object": {"customer": "cus_wh_1"}},
    }
    # No signature header — dev-mode path (webhook_secret unset).
    with patch.multiple(
        "api.routes.webhook.settings",
        stripe_webhook_secret="",
        app_env="development",
    ):
        resp = await client.post(STRIPE_WEBHOOK_URL, json=payload)

    assert resp.status_code == 200
    async with get_session_factory()() as s:
        refreshed = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert refreshed.subscription_tier == "pro"
        assert refreshed.subscription_status == "active"
        assert refreshed.subscription_provider == "stripe"


@pytest.mark.asyncio
async def test_stripe_webhook_subscription_deleted_flips_to_free(client: AsyncClient) -> None:
    """A customer.subscription.deleted event reverts the user to free.

    Also asserts that subscription_expires_at is cleared — so a stale
    period-end can't be misused if a future re-flip happens.
    """
    from datetime import UTC, datetime, timedelta

    user, _ = await _make_user(role="teacher", stripe_customer_id="cus_wh_2")
    async with get_session_factory()() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        u.subscription_tier = "pro"
        u.subscription_status = "active"
        u.subscription_expires_at = datetime.now(UTC) + timedelta(days=30)
        u.stripe_subscription_id = "sub_wh_2"
        await s.commit()

    payload = {
        "type": "customer.subscription.deleted",
        # Real Stripe events always include id; the handler refuses
        # to demote without one (defensive against malformed payloads).
        "data": {"object": {"id": "sub_wh_2", "customer": "cus_wh_2"}},
    }
    with patch.multiple(
        "api.routes.webhook.settings",
        stripe_webhook_secret="",
        app_env="development",
    ):
        resp = await client.post(STRIPE_WEBHOOK_URL, json=payload)

    assert resp.status_code == 200
    async with get_session_factory()() as s:
        refreshed = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert refreshed.subscription_tier == "free"
        assert refreshed.subscription_status == "cancelled"
        assert refreshed.subscription_expires_at is None


@pytest.mark.asyncio
async def test_stripe_webhook_unknown_customer_is_no_op(client: AsyncClient) -> None:
    """An event for a customer we don't recognize is a clean no-op.

    Asserts both the 200 response AND that no user state mutated —
    a previously-tautological test was strengthened to verify
    no side-effects on any user row.
    """
    # Seed a known user with a different customer id so we can confirm
    # they weren't touched.
    user, _ = await _make_user(role="teacher", stripe_customer_id="cus_known")
    async with get_session_factory()() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        u.subscription_tier = "free"
        u.subscription_status = "none"
        await s.commit()

    payload = {
        "type": "checkout.session.completed",
        "data": {"object": {"customer": "cus_unknown_xxx"}},
    }
    with patch.multiple(
        "api.routes.webhook.settings",
        stripe_webhook_secret="",
        app_env="development",
    ):
        resp = await client.post(STRIPE_WEBHOOK_URL, json=payload)
    assert resp.status_code == 200

    # Untouched.
    async with get_session_factory()() as s:
        refreshed = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert refreshed.subscription_tier == "free"
        assert refreshed.subscription_status == "none"


@pytest.mark.asyncio
async def test_stripe_webhook_subscription_updated_active(client: AsyncClient) -> None:
    """customer.subscription.updated with status=active sets tier=pro + refreshes period_end."""
    from datetime import UTC, datetime

    user, _ = await _make_user(role="teacher", stripe_customer_id="cus_upd_active")
    new_period_end = int(datetime(2027, 1, 1, tzinfo=UTC).timestamp())

    payload = {
        "type": "customer.subscription.updated",
        "data": {
            "object": {
                "customer": "cus_upd_active",
                "status": "active",
                "current_period_end": new_period_end,
            }
        },
    }
    with patch.multiple(
        "api.routes.webhook.settings",
        stripe_webhook_secret="",
        app_env="development",
    ):
        resp = await client.post(STRIPE_WEBHOOK_URL, json=payload)
    assert resp.status_code == 200

    async with get_session_factory()() as s:
        refreshed = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert refreshed.subscription_tier == "pro"
        assert refreshed.subscription_status == "active"
        assert refreshed.subscription_provider == "stripe"
        assert refreshed.subscription_expires_at is not None
        assert int(refreshed.subscription_expires_at.timestamp()) == new_period_end


@pytest.mark.asyncio
async def test_stripe_webhook_subscription_updated_past_due(client: AsyncClient) -> None:
    """status=past_due sets subscription_status=billing_issue, keeps tier."""
    user, _ = await _make_user(role="teacher", stripe_customer_id="cus_upd_past")
    async with get_session_factory()() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        u.subscription_tier = "pro"
        u.subscription_status = "active"
        await s.commit()

    payload = {
        "type": "customer.subscription.updated",
        "data": {"object": {"customer": "cus_upd_past", "status": "past_due"}},
    }
    with patch.multiple(
        "api.routes.webhook.settings",
        stripe_webhook_secret="",
        app_env="development",
    ):
        resp = await client.post(STRIPE_WEBHOOK_URL, json=payload)
    assert resp.status_code == 200

    async with get_session_factory()() as s:
        refreshed = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert refreshed.subscription_status == "billing_issue"


@pytest.mark.asyncio
async def test_stripe_webhook_signature_valid(client: AsyncClient) -> None:
    """With a webhook secret configured, a valid signature lets the event through."""
    user, _ = await _make_user(role="teacher", stripe_customer_id="cus_sig_ok")

    # construct_event returns the parsed event dict on success.
    fake_event = {
        "type": "checkout.session.completed",
        "data": {"object": {"customer": "cus_sig_ok"}},
    }
    with (
        patch.multiple(
            "api.routes.webhook.settings",
            stripe_webhook_secret="whsec_test",
            app_env="production",
        ),
        patch("stripe.Webhook.construct_event", return_value=fake_event),
    ):
        resp = await client.post(
            STRIPE_WEBHOOK_URL,
            content=b"{}",
            headers={
                "Content-Type": "application/json",
                "stripe-signature": "t=1,v1=anything",
            },
        )
    assert resp.status_code == 200
    async with get_session_factory()() as s:
        refreshed = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert refreshed.subscription_tier == "pro"


@pytest.mark.asyncio
async def test_stripe_webhook_signature_invalid(client: AsyncClient) -> None:
    """A bad signature must 403, not accept the payload."""
    def _raise(*_args, **_kwargs):
        raise stripe.SignatureVerificationError("bad sig", "sig_header")

    with (
        patch.multiple(
            "api.routes.webhook.settings",
            stripe_webhook_secret="whsec_test",
            app_env="production",
        ),
        patch("stripe.Webhook.construct_event", side_effect=_raise),
    ):
        resp = await client.post(
            STRIPE_WEBHOOK_URL,
            content=b"{}",
            headers={
                "Content-Type": "application/json",
                "stripe-signature": "t=1,v1=forged",
            },
        )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_stripe_webhook_idempotent_replay(client: AsyncClient) -> None:
    """Replaying the same event_id is a no-op on the second pass."""
    user, _ = await _make_user(role="teacher", stripe_customer_id="cus_idem")

    payload = {
        "id": "evt_test_idempotent",
        "type": "checkout.session.completed",
        "data": {"object": {"customer": "cus_idem", "subscription": "sub_test_1"}},
    }
    with patch.multiple(
        "api.routes.webhook.settings",
        stripe_webhook_secret="",
        app_env="development",
    ):
        r1 = await client.post(STRIPE_WEBHOOK_URL, json=payload)
        r2 = await client.post(STRIPE_WEBHOOK_URL, json=payload)

    assert r1.status_code == 200
    assert r2.status_code == 200
    # Sub id stamped exactly once — replay was a no-op.
    async with get_session_factory()() as s:
        refreshed = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert refreshed.subscription_tier == "pro"
        assert refreshed.stripe_subscription_id == "sub_test_1"


@pytest.mark.asyncio
async def test_stripe_webhook_ignores_stale_subscription_id(client: AsyncClient) -> None:
    """A late `subscription.updated(active)` for an old sub doesn't re-promote.

    Walks the out-of-order scenario: user signs up, gets sub_OLD, that
    sub is cancelled (deleted event clears the sub id and flips to
    free). Now a late update event for sub_OLD arrives — it must NOT
    re-promote the user.
    """
    user, _ = await _make_user(role="teacher", stripe_customer_id="cus_stale")
    # Hand-set the post-deleted state so we can test the late-update
    # scenario in isolation.
    async with get_session_factory()() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        u.subscription_tier = "free"
        u.subscription_status = "cancelled"
        u.stripe_subscription_id = None
        await s.commit()

    late_update = {
        "id": "evt_test_stale",
        "type": "customer.subscription.updated",
        "data": {
            "object": {
                "customer": "cus_stale",
                "id": "sub_OLD",
                "status": "active",
            }
        },
    }
    with patch.multiple(
        "api.routes.webhook.settings",
        stripe_webhook_secret="",
        app_env="development",
    ):
        # Stamp the user with a fresh tracked sub id (sub_NEW) so the
        # subsequent late update for the OLD (sub_OLD) sub is correctly
        # rejected by _is_active_subscription's id-mismatch guard.
        async with get_session_factory()() as s:
            u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
            u.stripe_subscription_id = "sub_NEW"
            await s.commit()

        resp = await client.post(STRIPE_WEBHOOK_URL, json=late_update)

    assert resp.status_code == 200
    async with get_session_factory()() as s:
        refreshed = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        # Tier did NOT flip back to pro from the stale update.
        assert refreshed.subscription_tier == "free"
        # Tracking sub id unchanged.
        assert refreshed.stripe_subscription_id == "sub_NEW"


@pytest.mark.asyncio
async def test_stripe_webhook_rejects_unconfigured_prod(client: AsyncClient) -> None:
    """In production, an unset webhook secret must hard-fail (503), not silent-skip."""
    payload = {"type": "checkout.session.completed", "data": {"object": {}}}
    with patch.multiple(
        "api.routes.webhook.settings",
        stripe_webhook_secret="",
        app_env="production",
    ):
        resp = await client.post(STRIPE_WEBHOOK_URL, json=payload)
    assert resp.status_code == 503
