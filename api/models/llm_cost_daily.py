"""Daily AI cost rollup: what the AI call log cost, per day, with no student in it.

The call log (`llm_calls`) is stripped of student links once a call is 60
days old (api/core/ai_log_retention.py). Before a day is stripped, the
same job adds that day's calls up here, so the admin cost charts keep
their history for every date older than 60 days: per school, per teacher,
per call type and model. There is deliberately no student column.
"""

import uuid
from datetime import date

from sqlalchemy import BigInteger, Boolean, Date, Float, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.database import Base


class LLMCostDaily(Base):
    __tablename__ = "llm_cost_daily"

    # The database's id, with no Python-side default: rows are inserted
    # from a SELECT, where SQLAlchemy renders a Python default as one bound
    # value shared by every row (the llm_payload_sources bug).
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid(),
    )
    # The UTC day the calls were made: the same day edges as the Spend
    # chart's buckets.
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # The school stamped on the calls; null is the "Internal" bucket.
    school_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("schools.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # The two teachers a call counts for, as the raw log's whose-call rule
    # (api/core/llm_attribution.call_owners) credits them: the teacher who
    # made the calls, and the teacher who set the homework they ran on. A
    # co-teacher regrading counts for both; one teacher on their own
    # homework, once. SET NULL on delete, so an erased teacher leaves only
    # an unattributed cost.
    teacher_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    homework_teacher_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # The call type (llm_calls.function, an LLMMode) and model.
    function: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    # A teacher's preview-as-student work, which the Spend charts leave
    # out by default (api/core/llm_attribution.not_preview).
    preview: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    call_count: Mapped[int] = mapped_column(Integer, nullable=False)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cache_read_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cache_write_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
