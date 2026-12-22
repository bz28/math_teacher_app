"""Teacher Pro billing — the Stripe Customer Portal, for the accounts that
subscribed before Veradic became schools-only.

Mounted under `/v1/billing`. Teacher Pro isn't sold anymore (there's no
checkout), but its remaining subscribers still need to cancel or update
their card; the Stripe webhook (`api/routes/webhook.py`) keeps their
subscription state in step. Student billing (RevenueCat) is unaffected.
"""

import asyncio

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, status

from api.config import settings
from api.middleware.auth import get_current_user_full
from api.middleware.rate_limit import limiter
from api.models.user import User
from api.schemas.billing import PortalResponse
from api.services.stripe_client import is_configured

router = APIRouter(prefix="/billing", tags=["billing"])


def _require_stripe_configured() -> None:
    if not is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Billing is not configured on this environment.",
        )


@router.get(
    "/teacher-portal",
    response_model=PortalResponse,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("10/minute")
async def teacher_portal(
    request: Request,
    user: User = Depends(get_current_user_full),
) -> PortalResponse:
    """Return a Stripe Customer Portal URL for the current user.

    Requires a `stripe_customer_id` on the user (set when they
    subscribed). 404 if absent — there's nothing to manage.
    """
    _require_stripe_configured()
    if not user.stripe_customer_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No Stripe subscription found for this account.",
        )

    portal = await asyncio.to_thread(
        stripe.billing_portal.Session.create,
        customer=user.stripe_customer_id,
        return_url=settings.stripe_portal_return_url,
    )
    return PortalResponse(portal_url=portal.url or "")
