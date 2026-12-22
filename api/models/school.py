"""School model — represents a partner school in the B2B system."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.database import Base


class School(Base):
    __tablename__ = "schools"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # No longer read or written: there is one kind of school. The column
    # is dropped in the next release (sk1000112). Until then the table
    # keeps it (the migrations and models still agree) but the mapper
    # leaves it out (`exclude_properties` below), so no SELECT, INSERT or
    # RETURNING names it and the database's default fills it. Railway runs
    # that release's migration while this one still serves, and naming it
    # there would 500 every school read and write.
    kind: Mapped[str] = mapped_column(String(20), nullable=False, server_default="institutional")
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state: Mapped[str | None] = mapped_column(String(50), nullable=True)
    contact_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_email: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_name: Mapped[str | None] = mapped_column(String(200), nullable=True)

    __mapper_args__ = {"exclude_properties": ["kind"]}
    __table_args__ = (
        CheckConstraint("kind IN ('institutional', 'individual')", name="ck_schools_kind"),
    )
