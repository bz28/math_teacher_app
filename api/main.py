import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import delete, or_, text

from api.config import settings
from api.core.entitlements import EntitlementError
from api.middleware.rate_limit import limiter
from api.middleware.setup import configure_middleware
from api.routes.admin import router as admin_router
from api.routes.admin_audit_logs import router as admin_audit_logs_router
from api.routes.auth import router as auth_router
from api.routes.contact import router as contact_router
from api.routes.deletion_requests import student_router as deletion_request_router
from api.routes.dev_photos import router as dev_photos_router
from api.routes.extraction_drain import router as extraction_drain_router
from api.routes.grading_drain import router as grading_drain_router
from api.routes.health import router as health_router
from api.routes.image import router as image_router
from api.routes.integrity_check import drain_streamed_turns
from api.routes.integrity_check import router as integrity_router
from api.routes.integrity_resolve import router as integrity_resolve_router
from api.routes.practice import router as practice_router
from api.routes.privacy_retention import router as privacy_retention_router
from api.routes.school_student_practice import router as school_student_router
from api.routes.school_student_practice_activity import router as school_student_practice_activity_router
from api.routes.session import router as session_router
from api.routes.teacher import router as teacher_router
from api.routes.weak_spots import router as weak_spots_router
from api.routes.webhook import router as webhook_router
from api.routes.work import router as work_router

logger = logging.getLogger(__name__)


async def _cleanup_expired_tokens() -> None:
    """Delete revoked and expired refresh tokens."""
    from api.database import get_session_factory
    from api.models.user import RefreshToken

    async with get_session_factory()() as db:
        result = await db.execute(
            delete(RefreshToken).where(
                or_(
                    RefreshToken.is_revoked.is_(True),
                    RefreshToken.expires_at < datetime.now(UTC),
                )
            )
        )
        await db.commit()
        if result.rowcount:  # type: ignore[attr-defined]
            logger.info("Cleaned up %d expired/revoked refresh tokens", result.rowcount)  # type: ignore[attr-defined]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Startup
    if settings.sentry_dsn and settings.sentry_dsn.startswith("https://"):
        import sentry_sdk

        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            environment=settings.app_env,
            traces_sample_rate=1.0 if settings.app_env == "development" else 0.2,
            # OFF, and not negotiable for this product. The SDK default
            # is True: every error event carries the local variables of
            # every frame in the traceback. On the extraction path those
            # frames hold `files` (the student's photographed homework,
            # base64) and `content` (the model's transcription of it),
            # so an ordinary logged error would ship a child's schoolwork
            # to a third-party processor. `max_value_length` does not
            # save us either — it truncates, it does not omit.
            #
            # We sell to districts under an ids-counts-and-codes rule.
            # The exception type, the message and the stack are what
            # anyone actually debugs from; the variable values are the
            # part we cannot send.
            include_local_variables=False,
            # OFF for the same reason, and it is a SEPARATE hole —
            # turning off frame locals does not touch request bodies.
            # The default is "medium", which captures any body under
            # 10 KB verbatim, and the Starlette integration's JSON-body
            # branch is not gated behind `send_default_pii`. The body of
            # POST .../confirm-extraction is the student's own
            # plain-English replacement for their handwritten work, and
            # at a few hundred bytes it sails under that bound — so any
            # error raised in that request shipped their schoolwork to a
            # third-party processor.
            max_request_body_size="never",
        )

    if settings.bypass_subscription and settings.app_env != "development":
        raise RuntimeError("BYPASS_SUBSCRIPTION=true is not allowed outside development")

    from api.core import photo_store

    if photo_store.configured():
        # Built here, not on the first request: creating a boto3 client
        # loads its service model (~100 ms of blocking work).
        photo_store.backend()
    else:
        # Not fatal: the app still serves everything else, and photos
        # still stored inline still load. But no student can turn work in
        # (503) until PHOTO_BUCKET and its credentials are set.
        logger.error("PHOTO_BUCKET is unset: homework uploads will be refused until it is configured")

    from api.database import get_engine

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(text("SELECT 1"))

    await _cleanup_expired_tokens()

    yield

    # Streamed integrity turns run detached from their request; finish
    # them before the engine goes away.
    await drain_streamed_turns()
    await engine.dispose()


def serves_api_docs(app_env: str) -> bool:
    """The interactive docs and the spec stay off in production: they
    listed every route and schema, internal ones included, to anyone. The
    clients' generated types come from app.openapi()
    (scripts/dump_openapi.py), which doesn't need them served."""
    return app_env in ("development", "test")


_docs = serves_api_docs(settings.app_env)

app = FastAPI(
    title="Math Teacher API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

configure_middleware(app)


@app.exception_handler(EntitlementError)
async def entitlement_error_handler(request: Request, exc: EntitlementError) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "error": "entitlement_required",
            "entitlement": exc.entitlement.value,
            "message": exc.message,
            "is_limit": exc.is_limit,
        },
    )


app.include_router(health_router, prefix="/v1")
app.include_router(dev_photos_router, prefix="/v1")
app.include_router(auth_router, prefix="/v1")
app.include_router(deletion_request_router, prefix="/v1")
app.include_router(session_router, prefix="/v1")
app.include_router(practice_router, prefix="/v1")
app.include_router(image_router, prefix="/v1")
app.include_router(work_router, prefix="/v1")
app.include_router(admin_router, prefix="/v1")
app.include_router(admin_audit_logs_router, prefix="/v1")
app.include_router(grading_drain_router, prefix="/v1")
app.include_router(extraction_drain_router, prefix="/v1")
app.include_router(privacy_retention_router, prefix="/v1")
app.include_router(webhook_router, prefix="/v1")
app.include_router(contact_router, prefix="/v1")
app.include_router(teacher_router, prefix="/v1")
app.include_router(school_student_router, prefix="/v1")
app.include_router(school_student_practice_activity_router, prefix="/v1")
app.include_router(integrity_router, prefix="/v1")
app.include_router(integrity_resolve_router, prefix="/v1")
app.include_router(weak_spots_router, prefix="/v1")
