"""Billing API schemas — the Teacher Pro Stripe portal."""

from pydantic import BaseModel


class PortalResponse(BaseModel):
    portal_url: str
