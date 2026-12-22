from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.auth import decode_access_token
from api.core.school_status import school_is_inactive
from api.database import get_db

if TYPE_CHECKING:
    from api.models.user import User

security = HTTPBearer()

TEACHER_ACCESS_ENDED_DETAIL = (
    "Your school's Veradic access has ended. Contact your school administrator."
)


class CurrentUser:
    def __init__(
        self, user_id: uuid.UUID, role: str, name: str = "",
        school_id: uuid.UUID | None = None,
    ):
        self.user_id = user_id
        self.role = role
        self.name = name
        self.school_id = school_id


async def teacher_access_ended(
    db: AsyncSession, role: str, school_id: uuid.UUID | None, *, is_preview: bool = False,
) -> bool:
    """True for a teacher whose school an admin has deactivated.

    Veradic is sold to schools, so a teacher's access is their school's:
    when the school is deactivated, every teacher route refuses them
    (`require_teacher`) and `/auth/me` tells the web to say why. A
    teacher's "preview as student" stand-in (`is_preview`, which carries
    the teacher's school) acts for the teacher, so it ends with it too.
    Admins aren't tied to a school and are never refused here.
    """
    return (role == "teacher" or is_preview) and await school_is_inactive(db, school_id)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    user_id = uuid.UUID(str(payload["sub"]))

    # Verify user is still active on every request
    from api.models.user import User

    result = await db.execute(
        select(User.is_active, User.name, User.email, User.role, User.school_id)
        .where(User.id == user_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if not row.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account deactivated")

    # Read role from the DB, not the JWT — a role change (e.g. admin demotion via
    # PATCH /admin/users/{id}/role) must take effect immediately, not at token
    # expiry. The query above already runs each request, so this is free.
    return CurrentUser(
        user_id=user_id, role=str(row.role), name=row.name or row.email,
        school_id=row.school_id,
    )


async def get_current_user_full(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Return the full User ORM object for the current authenticated user."""
    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    user_id = uuid.UUID(str(payload["sub"]))

    from api.models.user import User

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account deactivated")

    return user


async def require_admin(
    current_user: CurrentUser = Depends(get_current_user),
) -> CurrentUser:
    """Dependency that enforces admin role. Use via Depends(require_admin)."""
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user


async def require_teacher(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    """Dependency that enforces teacher (or admin) role, at a school that
    still has Veradic. Every teacher route, AI generation included, goes
    through here, so this is the one place a school's teachers lose access."""
    if current_user.role not in ("teacher", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
    if await teacher_access_ended(db, current_user.role, current_user.school_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=TEACHER_ACCESS_ENDED_DETAIL)
    return current_user
