"""Role-agnostic activity log.

One row per notable actor action — admin writes (delete, role change,
export), teacher writes (assignment create/publish, generation start,
bank approve/reject, grade save/review/publish) AND student
lifecycle milestones (submission create/confirm/flag, practice
serve/complete/flag, tutor chat turns). Written by
`api.core.audit_log.record_activity`, or `record_student_activity`
for the student half. Queried by ops/leadership for procurement
audits and by the founder observability hub to watch what a pilot
teacher actually does and generates — and, with the student events,
to see the work itself rather than a gap between two teacher
actions.

Superset of the old admin-only audit log: `actor_user_id`/`actor_role`
replace the admin-specific columns, and `school_id` is denormalized at
write time so the dashboard can filter a whole school's activity
without a join.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.database import Base


class ActivityLog(Base):
    __tablename__ = "activity_log"
    # Everything that happened to one record — the admin case file's
    # grade timeline reads a submission's rows and its homework's.
    __table_args__ = (Index("ix_activity_log_target", "target_type", "target_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # The actor who performed the action — admin OR teacher. SET NULL on
    # delete so audit history outlives the account it describes.
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # "admin" | "teacher" | "student" | "system" — discriminates the
    # writer classes so a query can scope to just one. "system" is the
    # platform itself (automatic student reminders), with no actor. Taken verbatim from the
    # actor's role at write time; no CHECK constraint, so adding a
    # writer class needs no migration.
    actor_role: Mapped[str] = mapped_column(String(20), nullable=False)

    # Denormalized snapshot of the actor's school at write time so the
    # dashboard can filter a whole school's activity cheaply. NULL for
    # global admins with no school.
    school_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("schools.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # "<entity>.<verb>" — e.g., "assignment.publish", "generation.start",
    # "grade.save", "user.delete". Indexed so prefix filters like
    # "grade.*" are cheap.
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    # Named `action_metadata` because SQLAlchemy reserves `metadata` on
    # the declarative Base. Small JSON only — ids / counts / titles, NOT
    # full student content (deep-link to the record instead).
    action_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )

    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)

    performed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
