"""Public contact form endpoint — the website's "talk to us" form.

It emails the admins and keeps no copy: the admin console has no sales
pipeline (leads live in a table in Ben's Blob Space), so the alert email
is the record. Validation and the rate limit stay, since the endpoint is
public and every call sends mail.
"""

import html
import json
import logging
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from pydantic import BaseModel, EmailStr, Field

from api.config import settings
from api.core.email import deliver_email
from api.middleware.rate_limit import address_key, limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/contact", tags=["contact"])


# The demo form's "I'm a…" choice, and how the alert names each.
ContactRole = Literal["teacher", "department_head", "school_leader", "district_leader"]
_ROLE_LABELS: dict[ContactRole, str] = {
    "teacher": "Teacher",
    "department_head": "Department head",
    "school_leader": "School leader",
    "district_leader": "District leader",
}


class ContactFormRequest(BaseModel):
    school_name: str = Field(min_length=1, max_length=200)
    contact_name: str = Field(min_length=1, max_length=200)
    contact_email: EmailStr
    role: ContactRole
    # "What are you teaching next?" — the chapter the demo runs on.
    topic: str | None = Field(default=None, max_length=300)
    # What the visitor sees next: Cal.com's calendar on the page, our
    # promise to email them times (no calendar), or our ask that they email
    # us times (edited from the calendar's "other times" ends). Defaulted so a page cached from before
    # this field still sends a lead (web and API deploy separately).
    next_step: Literal["calendar", "email", "send_times"] = "email"
    # They came back from the calendar and changed their details: this
    # lead replaces the one before it.
    edited: bool = False


_NEXT_STEP_LINES = {
    "calendar": (
        "They went on to pick a time on the calendar. A second email follows if they book, "
        "ask for other times, or the calendar doesn't load. If none follows, check Cal.com "
        "for their booking; if there isn't one, they left without booking: email them."
    ),
    "email": "We told them we'd email times within one school day: send them some.",
    "send_times": "We asked them to email support@ with times that work: watch for it and reply to confirm.",
}


def _alert_html(body: ContactFormRequest) -> str:
    """The admin alert. Every user-controlled field is run through
    html.escape — it lands in the admin inbox as HTML, so raw
    interpolation would let a lead inject markup/script (XSS/phishing)."""
    topic_line = (
        f"<li><strong>Teaching next:</strong> {html.escape(body.topic)}</li>" if body.topic else ""
    )
    return (
        f"<h2>New Lead from {html.escape(body.school_name)}</h2>"
        f"<ul>"
        f"<li><strong>Contact:</strong> {html.escape(body.contact_name)}</li>"
        f"<li><strong>Email:</strong> {html.escape(body.contact_email)}</li>"
        f"<li><strong>Role:</strong> {_ROLE_LABELS[body.role]}</li>"
        f"{topic_line}"
        f"</ul>"
        f"<p><strong>Next:</strong> {_NEXT_STEP_LINES[body.next_step]}</p>"
        f"<p>This email is the only copy — add it to the Leads table.</p>"
    )


@router.post("/lead")
@limiter.limit("3/minute", key_func=address_key)
async def submit_contact_form(
    request: Request,
    body: ContactFormRequest,
) -> dict[str, str]:
    logger.info("New contact lead from %s (%s) at %s", body.contact_name, body.contact_email, body.school_name)

    # Awaited, not fire-and-forget: the email is the only copy, so the
    # handler has to know it went. When it didn't (no admin configured, no
    # mail key, Resend failed), the whole inquiry goes to the error log —
    # which alerts — rather than nowhere. The visitor's answer is the same
    # either way: their part is done, and the inquiry is not lost.
    delivered = bool(settings.admin_alert_emails) and await deliver_email(
        to=settings.admin_alert_emails,
        subject=f"{'Updated details' if body.edited else 'New school lead'}: {body.school_name}",
        html=_alert_html(body),
    )
    if not delivered:
        logger.error(
            "Contact form inquiry NOT emailed (no admin address, no mail key, or the send failed) "
            "— this log line is its only copy: %s",
            json.dumps(body.model_dump(), ensure_ascii=False),
        )

    return {"status": "ok", "message": "Thank you! We'll be in touch soon."}


# How a calendar lead ended, sent after the lead itself (which went first,
# so it is never lost whatever happens on the calendar).
DemoOutcome = Literal["booked", "wants_other_times", "calendar_failed"]
_ET = ZoneInfo("America/New_York")


class LeadOutcomeRequest(BaseModel):
    school_name: str = Field(min_length=1, max_length=200)
    contact_name: str = Field(min_length=1, max_length=200)
    contact_email: EmailStr
    outcome: DemoOutcome
    # The booked call's start, from Cal.com's booking event.
    start_time: datetime | None = None


def _outcome_subject(body: LeadOutcomeRequest) -> str:
    return {
        "booked": "Demo booked",
        "wants_other_times": "Wants other times",
        "calendar_failed": "Calendar didn't load",
    }[body.outcome] + f": {body.school_name}"


def _outcome_line(body: LeadOutcomeRequest) -> str:
    if body.outcome == "booked":
        if body.start_time is None or body.start_time.tzinfo is None:
            return "They booked a demo on the calendar. Cal.com has the time and sent the invite."
        et = body.start_time.astimezone(_ET)
        when = f"{et:%A, %B} {et.day}, {et.hour % 12 or 12}:{et:%M %p} ET"
        return f"They booked a demo for {when}. Cal.com sent the invite."
    if body.outcome == "wants_other_times":
        return (
            "None of the calendar's times worked for them, and they clicked the link to email "
            "support@ with times that work: watch for it and reply to confirm. If it doesn't "
            "come, email them."
        )
    return (
        "The calendar didn't load for them. We asked them to email support@ with times "
        "that work: watch for it and reply to confirm. If it doesn't come, email them."
    )


def _outcome_html(body: LeadOutcomeRequest) -> str:
    return (
        f"<h2>{html.escape(_outcome_subject(body))}</h2>"
        f"<p>{html.escape(_outcome_line(body))}</p>"
        f"<ul>"
        f"<li><strong>Contact:</strong> {html.escape(body.contact_name)}</li>"
        f"<li><strong>Email:</strong> {html.escape(body.contact_email)}</li>"
        f"</ul>"
        f"<p>Their details came in the lead email just before this one. This comes from "
        f"their browser, so check Cal.com for the booking itself.</p>"
    )


@router.post("/lead/outcome")
@limiter.limit("10/minute", key_func=address_key)
async def submit_lead_outcome(
    request: Request,
    body: LeadOutcomeRequest,
) -> dict[str, str]:
    """What happened on the calendar after a lead: booked, wants other
    times, or the calendar failed. Best effort from the page's side; the
    lead email already told the team to follow up if nothing came after."""
    logger.info("Demo lead outcome for %s (%s): %s", body.contact_name, body.contact_email, body.outcome)
    delivered = bool(settings.admin_alert_emails) and await deliver_email(
        to=settings.admin_alert_emails,
        subject=_outcome_subject(body),
        html=_outcome_html(body),
    )
    if not delivered:
        logger.error(
            "Demo lead outcome NOT emailed — this log line is its only copy: %s",
            body.model_dump_json(),
        )
    return {"status": "ok"}
