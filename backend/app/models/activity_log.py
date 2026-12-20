"""SQLAlchemy ORM model for the immutable hash-chained activity_log table."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    Text,
    desc,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ActivityLog(Base):
    """Append-only audit log entry (P013, tdrs/T009, engineering/database.md)."""

    __tablename__ = "activity_log"
    __table_args__ = (
        CheckConstraint("action <> ''", name="activity_log_action_check"),
        CheckConstraint("record_type <> ''", name="activity_log_record_type_check"),
        CheckConstraint("record_id <> ''", name="activity_log_record_id_check"),
        CheckConstraint("jsonb_typeof(details) = 'object'", name="activity_log_details_check"),
        CheckConstraint("prev_hash ~ '^[0-9a-f]{64}$'", name="activity_log_prev_hash_check"),
        CheckConstraint("hash ~ '^[0-9a-f]{64}$'", name="activity_log_hash_check"),
        Index("activity_log_occurred_at_idx", desc("occurred_at"), desc("id")),
        Index("activity_log_admin_idx", "admin_id", desc("occurred_at")),
        Index("activity_log_company_idx", "company_id", desc("occurred_at")),
        Index("activity_log_action_idx", "action", desc("occurred_at")),
    )

    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    admin_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    record_type: Mapped[str] = mapped_column(Text, nullable=False)
    record_id: Mapped[str] = mapped_column(Text, nullable=False)
    company_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    prev_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False, unique=True)
    hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
