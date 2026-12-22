"""Who a rate limit counts: the signed-in user, else the client's real
address behind Railway's proxies (api/middleware/rate_limit.py, setup.py)."""

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request as StarletteRequest

from api.core.auth import create_access_token
from api.middleware.rate_limit import rate_limit_key
from api.middleware.setup import configure_middleware


def _request(headers: dict[str, str], client: str = "203.0.113.9") -> StarletteRequest:
    return StarletteRequest({
        "type": "http",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (client, 1234),
    })


def test_signed_in_request_is_counted_per_user() -> None:
    token = create_access_token("6f1c2f0e-0000-4000-8000-000000000001", "student")
    key = rate_limit_key(_request({"Authorization": f"Bearer {token}"}))
    assert key == "user:6f1c2f0e-0000-4000-8000-000000000001"


def test_bad_token_falls_back_to_the_address() -> None:
    assert rate_limit_key(_request({"Authorization": "Bearer nonsense"})) == "ip:203.0.113.9"
    assert rate_limit_key(_request({})) == "ip:203.0.113.9"


def _echo_app() -> FastAPI:
    app = FastAPI()

    @app.get("/who")
    async def who(request: Request) -> dict[str, str]:
        return {"key": rate_limit_key(request)}

    # The app's own middleware stack, so dropping the proxy middleware
    # from setup.py fails these tests.
    configure_middleware(app)
    return app


async def _key_via(proxy: str, forwarded_for: str) -> str:
    transport = ASGITransport(app=_echo_app(), client=(proxy, 4321))
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get("/who", headers={"X-Forwarded-For": forwarded_for})
    return str(resp.json()["key"])


@pytest.mark.asyncio
async def test_railway_proxy_hop_gives_the_clients_address() -> None:
    assert await _key_via("100.64.0.27", "198.51.100.7") == "ip:198.51.100.7"


@pytest.mark.asyncio
async def test_client_cannot_pick_its_own_address() -> None:
    # A client-sent X-Forwarded-For sits left of the address Railway appends.
    assert await _key_via("100.64.0.27", "6.6.6.6, 198.51.100.7") == "ip:198.51.100.7"


@pytest.mark.asyncio
async def test_untrusted_peer_header_is_ignored() -> None:
    assert await _key_via("198.51.100.50", "6.6.6.6") == "ip:198.51.100.50"


def test_signed_out_routes_count_by_address_even_with_a_token() -> None:
    """A token must not buy a fresh allowance on the signed-out routes: an
    open join code mints accounts, so tokens are cheap."""
    import api.main  # noqa: F401  (registers every route's limits)
    from api.middleware.rate_limit import address_key, limiter

    signed_out = {
        "api.routes.auth.check_email", "api.routes.auth.register",
        "api.routes.auth.login", "api.routes.auth.login_verify_mfa",
        "api.routes.auth.forgot_password", "api.routes.auth.set_password",
        "api.routes.contact.submit_contact_form", "api.routes.contact.submit_lead_outcome",
        "api.routes.webhook.revenuecat_webhook", "api.routes.webhook.stripe_webhook",
    }
    for name in signed_out:
        limits = limiter._route_limits[name]
        assert limits and all(lim.key_func is address_key for lim in limits), name


def test_audit_log_records_the_real_client_not_the_header() -> None:
    from api.core.audit_log import client_ip

    req = _request({"X-Forwarded-For": "6.6.6.6"}, client="198.51.100.7")
    assert client_ip(req) == "198.51.100.7"
