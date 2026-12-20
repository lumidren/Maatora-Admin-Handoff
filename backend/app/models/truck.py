"""SQLAlchemy ORM model for company trucks (P005, engineering/database.md)."""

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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Truck(Base):
    """Per-company truck with normalised Egyptian license plate and soft-archive metadata."""

    __tablename__ = "trucks"
    __table_args__ = (
        CheckConstraint("char_length(model) BETWEEN 1 AND 100", name="trucks_model_chk"),
        CheckConstraint("char_length(note) <= 500", name="trucks_note_chk"),
        CheckConstraint("version >= 1", name="trucks_version_chk"),
        CheckConstraint(
            "plate ~ '^[ء-ي]{1,3}[0-9]{1,4}$' AND plate !~ '[آأإةي]'",
            name="trucks_plate_normalised",
        ),
        CheckConstraint(
            "(archived_at IS NULL) = (archived_by IS NULL)",
            name="trucks_archived_pair",
        ),
        UniqueConstraint("company_id", "id", name="trucks_company_id_id_key"),
        Index(
            "trucks_plate_active_key",
            "plate",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        Index("trucks_company_idx", "company_id", "archived_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    company_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    plate: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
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
