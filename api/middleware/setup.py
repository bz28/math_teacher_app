from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from api.config import settings
from api.core.constants import MAX_SINGLE_UPLOAD_REQUEST_BYTES, MAX_SUBMISSION_REQUEST_BYTES
from api.core.document_vision import MAX_TOTAL_SOURCE_B64_BYTES
from api.core.submission_rejections import note_transport_rejection
from api.middleware.errors import UnhandledErrorMiddleware
from api.middleware.logging import LoggingMiddleware
from api.middleware.security import (
    UPLOAD_DOCUMENT,
    UPLOAD_SUBMISSION,
    UPLOAD_WORKSHEET,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
)

# Railway's edge proxies, plus local development.
TRUSTED_PROXIES = ["127.0.0.1", "::1", "100.64.0.0/10"]


def configure_middleware(app: FastAPI) -> None:
    # Order matters: the LAST middleware added is the OUTERMOST.

    # Unhandled-error catch-all. Added first, so it ends up INNERMOST —
    # inside CORS. That placement is the entire point: the 500 it
    # returns travels back out through CORSMiddleware and picks up the
    # access-control-allow-origin header, so a browser can actually
    # read it. An @app.exception_handler(Exception) cannot do this;
    # see api/middleware/errors.py for the measurement.
    app.add_middleware(UnhandledErrorMiddleware)

    # Request size limit. A refused homework upload is recorded so the
    # dashboard can show the student it blocked — see
    # api/core/submission_rejections.py.
    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_size=settings.max_request_size,
        # File-carrying routes get room for their files (signed-in only).
        upload_caps=[
            (UPLOAD_DOCUMENT, MAX_SINGLE_UPLOAD_REQUEST_BYTES),
            # The worksheet batch goes to the model in one request.
            (UPLOAD_WORKSHEET, MAX_TOTAL_SOURCE_B64_BYTES + 2 * 1024 * 1024),
            (UPLOAD_SUBMISSION, MAX_SUBMISSION_REQUEST_BYTES),
        ],
        on_reject=note_transport_rejection,
    )

    # Security headers
    app.add_middleware(SecurityHeadersMiddleware)

    # CORS — allow configured origins + this project's Vercel preview URLs only
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=r"https://math-teacher-app-eight(-[a-z0-9]+)?\.vercel\.app",
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        # Downloads (CSV exports, the district data ZIP) name their file in
        # Content-Disposition; a cross-origin page can only read it if exposed.
        expose_headers=["Content-Disposition"],
        # The web app calls this API cross-origin with a bearer token, so
        # each new URL costs a preflight round trip before the real
        # request. Let the browser reuse a preflight for 2h (Chrome's
        # cap; Starlette's default is 10 min).
        max_age=7200,
    )

    # Gzip compression. SVG figure_svg + solution_steps JSON are both
    # highly compressible (text formats with repetitive structure).
    # The bank list endpoint can return 3-10MB of payload for a
    # full-of-geometry course; gzip typically gets a 5-10x reduction.
    # `minimum_size=1024` skips compressing trivially-small responses
    # where the gzip header would dominate the savings.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    # Structured logging with correlation IDs
    app.add_middleware(LoggingMiddleware)

    # The client's real address, read from X-Forwarded-For. Railway's edge
    # proxies reach the container from 100.64.0.0/10, which uvicorn's own
    # proxy handling doesn't trust (it trusts 127.0.0.1 only), so without
    # this every request looked like it came from a proxy and per-address
    # rate limits were shared across all callers. Only Railway's proxies can
    # reach the container from that range; for a trusted hop, uvicorn takes
    # the nearest untrusted address in the chain, so a client can't choose
    # its own by sending the header itself. Outermost, so everything inside
    # (logging, the rate limiter) sees the client's address.
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=TRUSTED_PROXIES)
