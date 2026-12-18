from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.auth import decode_access_token
from api.database import get_db

if TYPE_CHECKING:
    from api.models.user import User

security = HTTPBearer()


class CurrentUser:
    def __init__(self, user_id: uuid.UUID, role: str, name: str = ""):
        self.user_id = user_id
        self.role = role
        self.name = name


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
        select(User.is_active, User.name, User.email, User.role).where(User.id == user_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if not row.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account deactivated")

    # Read role from the DB, not the JWT — a role change (e.g. admin demotion via
    # PATCH /admin/users/{id}/role) must take effect immediately, not at token
    # expiry. The query above already runs each request, so this is free.
    return CurrentUser(user_id=user_id, role=str(row.role), name=row.name or row.email)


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


# Methods that only read. A teacher whose free trial has ended keeps
# these (see api/core/teacher_trial.py); every other method is a change.
_READ_METHODS = ("GET", "HEAD", "OPTIONS")


async def require_teacher(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    """Dependency that enforces teacher (or admin) role.

    Also where an ended self-serve trial turns the teacher API read-only:
    every teacher route passes through here, so a change of any kind is
    refused with a 402 once the trial is over, and no route can forget.
    """
    if current_user.role not in ("teacher", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
    if current_user.role == "teacher" and request.method not in _READ_METHODS:
        from api.core.teacher_trial import ensure_teacher_can_write

        await ensure_teacher_can_write(db, current_user.user_id)
    return current_user
