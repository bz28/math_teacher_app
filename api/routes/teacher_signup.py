"""Self-serve teacher signup on the website, with email confirmation.

Any teacher can open a free account without a school contract:

1. POST /auth/teacher-signup — name, email, password (and, optionally,
   where they teach). Saves a pending signup (api/models/teacher_signup.py)
   and emails a confirmation link. No account exists yet.
2. POST /auth/teacher-signup/verify — the token from that link. Creates
   the teacher, their personal `individual` school, and the trial clock
   (api/core/teacher_trial.py), and signs them in.
3. POST /auth/teacher-signup/resend — a fresh link for a pending signup.

Teachers invited by their school keep the invite path in
/auth/register; students still need a class code or invite.
"""

import asyncio
import hashlib
import html
import logging
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import settings
from api.core.auth import create_access_token, create_refresh_token, hash_password
from api.core.email import deliver_email, send_email
from api.database import get_db
from api.middleware.rate_limit import limiter
from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
from api.models.teacher_signup import TeacherSignup
from api.models.user import User
from api.schemas.auth import TokenResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/teacher-signup", tags=["auth"])

# A teacher's grade_level isn't asked at signup (it's a student field the
# users table requires); 12 matches what invited teachers get by default.
_TEACHER_GRADE_LEVEL = 12


class TeacherSignupRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str
    school_name: str | None = Field(None, max_length=200)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Enter your name")
        return v

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v

    @field_validator("school_name")
    @classmethod
    def validate_school_name(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class TeacherSignupResponse(BaseModel):
    email: str
    link_expires_in_hours: int


class VerifyTeacherSignupRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class ResendTeacherSignupRequest(BaseModel):
    email: EmailStr


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _email_taken(db: AsyncSession, email: str) -> bool:
    return (await db.execute(
        select(User.id).where(func.lower(User.email) == email.lower())
    )).first() is not None


async def _pending_for(db: AsyncSession, email: str) -> TeacherSignup | None:
    return (await db.execute(
        select(TeacherSignup).where(func.lower(TeacherSignup.email) == email.lower())
    )).scalar_one_or_none()


def _new_link(signup: TeacherSignup) -> str:
    """Give the pending signup a fresh token (any earlier link stops
    working) and expiry; return the raw token for the email."""
    raw = secrets.token_urlsafe(32)
    signup.token_hash = _hash(raw)
    signup.expires_at = datetime.now(UTC) + timedelta(hours=settings.teacher_signup_link_hours)
    return raw


async def _send_confirmation(signup: TeacherSignup, raw_token: str) -> None:
    url = f"{settings.frontend_url}/verify-email?token={raw_token}"
    safe_name = html.escape(signup.name)
    sent = await deliver_email(
        to=[signup.email],
        subject="Confirm your email to start your free Veradic account",
        html=(
            f"<h2>Welcome to Veradic, {safe_name}</h2>"
            f"<p>Confirm your email and your free {settings.teacher_trial_days // 7}-week "
            f"teacher account is ready: up to {settings.teacher_trial_max_sections} classes, "
            "AI-drafted grades you approve, and the understanding check for every student.</p>"
            f'<p><a href="{url}" style="display:inline-block;padding:12px 24px;'
            f"background:#1F6B4F;color:#fff;border-radius:6px;text-decoration:none;"
            f'font-weight:700;">Confirm my email</a></p>'
            f'<p style="color:#64748b;font-size:13px;">This link works for '
            f"{settings.teacher_signup_link_hours} hours.</p>"
            f'<p style="color:#94a3b8;font-size:12px;">'
            f"If you didn't sign up for Veradic, you can ignore this email.</p>"
        ),
    )
    if not sent and settings.app_env != "production":
        # Local development has no email provider: print the link so the
        # flow can still be walked end to end. Never in production, where
        # it would put a sign-in link in the logs.
        logger.warning("Teacher signup link for %s (email not sent): %s", signup.email, url)


@router.post("", status_code=status.HTTP_202_ACCEPTED, response_model=TeacherSignupResponse)
@limiter.limit("3/minute")
async def start_teacher_signup(
    request: Request,
    body: TeacherSignupRequest,
    db: AsyncSession = Depends(get_db),
) -> TeacherSignupResponse:
    """Save a pending teacher signup and email its confirmation link."""
    # /auth/check-email already says whether an address is registered,
    # so saying so here leaks nothing new, and lets the teacher sign in.
    if await _email_taken(db, body.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Sign in instead.",
        )
    # Signing up again replaces the earlier pending signup (new name,
    # password, and link) rather than stacking rows.
    await db.execute(
        delete(TeacherSignup).where(func.lower(TeacherSignup.email) == body.email.lower())
    )
    signup = TeacherSignup(
        email=body.email,
        name=body.name,
        password_hash=hash_password(body.password),
        school_name=body.school_name,
    )
    raw = _new_link(signup)
    db.add(signup)
    await db.commit()
    await _send_confirmation(signup, raw)
    return TeacherSignupResponse(
        email=signup.email, link_expires_in_hours=settings.teacher_signup_link_hours,
    )


@router.post("/resend", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("3/minute")
async def resend_teacher_signup(
    request: Request,
    body: ResendTeacherSignupRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Email a fresh link for a pending signup. Answers the same whether
    or not one exists."""
    signup = await _pending_for(db, body.email)
    if signup is not None:
        raw = _new_link(signup)
        await db.commit()
        await _send_confirmation(signup, raw)
    return {"status": "ok"}


@router.post("/verify", response_model=TokenResponse)
@limiter.limit("10/minute")
async def verify_teacher_signup(
    request: Request,
    body: VerifyTeacherSignupRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Confirm the email: create the teacher, their personal school and
    trial, and sign them in."""
    # FOR UPDATE: a double-clicked link sends two verifies. The second
    # waits on the row, then finds it deleted and gets the 400 below
    # instead of racing a second account into existence.
    signup = (await db.execute(
        select(TeacherSignup)
        .where(TeacherSignup.token_hash == _hash(body.token))
        .with_for_update()
    )).scalar_one_or_none()
    if signup is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This link was already used or replaced by a newer one. "
                   "Try signing in, or sign up again for a new link.",
        )
    if signup.expires_at <= datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This link has expired. Send yourself a new one from the sign-up page.",
        )
    if await _email_taken(db, signup.email):
        # Invited by their school (or signed up another way) in the
        # meantime: that account wins; this signup is spent.
        await db.delete(signup)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Sign in instead.",
        )

    now = datetime.now(UTC)
    school = School(
        name=f"{signup.name}'s classroom",
        kind=SCHOOL_KIND_INDIVIDUAL,
        contact_name=signup.name,
        contact_email=signup.email,
        is_active=True,
        trial_ends_at=now + timedelta(days=settings.teacher_trial_days),
    )
    db.add(school)
    await db.flush()
    user = User(
        email=signup.email,
        name=signup.name,
        password_hash=signup.password_hash,
        grade_level=_TEACHER_GRADE_LEVEL,
        role="teacher",
        school_id=school.id,
        signup_school_name=signup.school_name,
    )
    db.add(user)
    await db.delete(signup)
    await db.commit()
    await db.refresh(user)

    access_token = create_access_token(str(user.id), user.role)
    refresh_token = await create_refresh_token(db, user.id)
    logger.info("AUDIT: self-serve teacher=%s confirmed email; trial school=%s", user.id, school.id)

    if settings.admin_alert_emails:
        # Public input, so every user-controlled field is escaped (same
        # rule as the /auth/register alert).
        safe_name = html.escape(user.name)
        school_line = (
            f"<li><strong>Teaches at:</strong> {html.escape(user.signup_school_name)}</li>"
            if user.signup_school_name else ""
        )
        asyncio.create_task(send_email(
            to=settings.admin_alert_emails,
            subject=f"New free-trial teacher: {safe_name}",
            html=(
                "<h2>New self-serve teacher (free trial)</h2>"
                "<ul>"
                f"<li><strong>Name:</strong> {safe_name}</li>"
                f"<li><strong>Email:</strong> {html.escape(user.email)}</li>"
                f"{school_line}"
                f"<li><strong>Trial ends:</strong> {school.trial_ends_at:%Y-%m-%d}</li>"
                "</ul>"
                '<p><a href="https://admin.veradicai.com/trials">View trials in dashboard</a></p>'
            ),
        ))

    return TokenResponse(access_token=access_token, refresh_token=refresh_token)
