"""A self-serve teacher signup waiting on its email confirmation.

A teacher who signs up on the website (POST /auth/teacher-signup) lands
here first, not in `users`: no account, school, or trial exists until
they click the link we email them (POST /auth/teacher-signup/verify),
which proves they own the address. Confirming deletes this row and
creates the teacher, their personal school, and the trial clock in one
transaction. Signing up again with the same email replaces the row (a
fresh link; the old one stops working).
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.database import Base


class TeacherSignup(Base):
    __tablename__ = "teacher_signups"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # As typed (it becomes users.email). Matched case-insensitively, and
    # signing up again deletes any earlier row for the address first, so
    # an address has one pending signup.
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # "Where do you teach?" — optional, free text; copied to
    # users.signup_school_name as a sales signal.
    school_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # sha256 of the emailed token; the token itself is never stored.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
