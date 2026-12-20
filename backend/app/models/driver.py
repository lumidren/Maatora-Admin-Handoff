"""SQLAlchemy ORM model for company drivers (P006, engineering/database.md)."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Driver(Base):
    """Per-company driver with E.164 phone and soft-archive metadata."""

    __tablename__ = "drivers"
    __table_args__ = (
        CheckConstraint("char_length(full_name) BETWEEN 2 AND 60", name="drivers_full_name_chk"),
        CheckConstraint("phone ~ '^\\+[1-9][0-9]{1,14}$'", name="drivers_phone_chk"),
        CheckConstraint("version >= 1", name="drivers_version_chk"),
        CheckConstraint(
            "(archived_at IS NULL) = (archived_by IS NULL)",
            name="drivers_archived_pair",
        ),
        UniqueConstraint("company_id", "id", name="drivers_company_id_id_key"),
        Index(
            "drivers_phone_active_key",
            "company_id",
            "phone",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        Index("drivers_company_name_idx", "company_id", func.lower(text("full_name"))),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    company_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str] = mapped_column(Text, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("admin_users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
