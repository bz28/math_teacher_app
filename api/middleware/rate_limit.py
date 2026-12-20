"""Rate limiting via slowapi — applied per-route where needed.

Each limit is counted per caller: a signed-in request by its user, an
anonymous one (login, signup, password reset) by the client's address.

The address is only the client's once ProxyHeadersMiddleware (see
api/middleware/setup.py) has read it from Railway's X-Forwarded-For.
Before that, every request reached us from one of Railway's edge proxies
(100.64.0.0/10), so each limit was shared by everyone who happened to
land on the same proxy, and one caller spread across the proxies was
barely limited at all.

Keying signed-in requests by user rather than address matters because a
school sits behind one address: thirty students submitting homework at
once must not share one student's allowance.
"""

import os

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from api.core.auth import decode_access_token


def address_key(request: Request) -> str:
    """For the signed-out routes (login, signup, password reset, contact,
    webhooks); a new one must pass key_func=address_key and join the list in
    tests/test_rate_limit_key.py.
    They must count by address even when a token is sent, or a caller with a
    few accounts' tokens would get a fresh allowance per account."""
    return f"ip:{get_remote_address(request)}"


def rate_limit_key(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() == "bearer" and token:
        payload = decode_access_token(token.strip())
        if payload and payload.get("sub"):
            return f"user:{payload['sub']}"
    return address_key(request)


limiter = Limiter(
    key_func=rate_limit_key,
    enabled=os.environ.get("APP_ENV") not in ("test",),
)
