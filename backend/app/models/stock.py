"""SQLAlchemy ORM models for hardware purchases and device stock."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    desc,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Purchase(Base):
    """Single-model hardware purchase batch (P009 rules 6-8, engineering/database.md)."""

    __tablename__ = "purchases"
    __table_args__ = (
        CheckConstraint("char_length(model) BETWEEN 1 AND 100", name="purchases_model_chk"),
        CheckConstraint("quantity >= 1", name="purchases_quantity_chk"),
        CheckConstraint("char_length(bought_by) BETWEEN 1 AND 100", name="purchases_bought_by_chk"),
        CheckConstraint(
            "char_length(received_by) BETWEEN 1 AND 100", name="purchases_received_by_chk"
        ),
        CheckConstraint("char_length(supplier) BETWEEN 1 AND 100", name="purchases_supplier_chk"),
        CheckConstraint("total_cost >= 0", name="purchases_total_cost_chk"),
        CheckConstraint("currency = 'EGP'", name="purchases_currency_chk"),
        CheckConstraint("version >= 1", name="purchases_version_chk"),
        UniqueConstraint("receipt_file_id", name="purchases_receipt_file_key"),
        Index("purchases_list_idx", desc("purchased_on"), desc("id")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    purchased_on: Mapped[date] = mapped_column(Date, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    bought_by: Mapped[str] = mapped_column(Text, nullable=False)
    received_by: Mapped[str] = mapped_column(Text, nullable=False)
    supplier: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'EGP'"))
    receipt_file_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("stored_files.id", ondelete="RESTRICT"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Device(Base):
    """Physical monitoring device inventory record (P009, engineering/database.md)."""

    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint("char_length(code) BETWEEN 1 AND 100", name="devices_code_chk"),
        CheckConstraint(
            "char_length(serial_number) BETWEEN 1 AND 100", name="devices_serial_number_chk"
        ),
        CheckConstraint(
            "status IN ('in_stock', 'installed', 'fault', 'archived')",
            name="devices_status_chk",
        ),
        CheckConstraint("char_length(fault_note) BETWEEN 1 AND 500", name="devices_fault_note_chk"),
        CheckConstraint("version >= 1", name="devices_version_chk"),
        CheckConstraint(
            "(status = 'fault') = (fault_on IS NOT NULL) "
            "AND (fault_on IS NULL) = (fault_note IS NULL)",
            name="devices_fault_fields",
        ),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL) "
            "AND (archived_at IS NULL) = (archived_by IS NULL)",
            name="devices_archived_fields",
        ),
        UniqueConstraint("code", name="devices_code_key"),
        UniqueConstraint("serial_number", name="devices_serial_number_key"),
        Index("devices_status_idx", "status", "code"),
        Index("devices_purchase_idx", "purchase_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    serial_number: Mapped[str] = mapped_column(Text, nullable=False)
    purchase_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("purchases.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'in_stock'"))
    fault_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    fault_note: Mapped[str | None] = mapped_column(Text, nullable=True)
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
