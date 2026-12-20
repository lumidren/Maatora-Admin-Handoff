"""SQLAlchemy ORM model for shipments (P008, engineering/database.md)."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    desc,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Shipment(Base):
    """Cold-chain shipment with 5-status lifecycle and composite company-isolation FKs."""

    __tablename__ = "shipments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'planned', 'in_progress', 'completed', 'cancelled')",
            name="shipments_status_chk",
        ),
        CheckConstraint("char_length(origin) BETWEEN 2 AND 100", name="shipments_origin_chk"),
        CheckConstraint(
            "char_length(destination) BETWEEN 2 AND 100", name="shipments_destination_chk"
        ),
        CheckConstraint(
            "temp_min_c BETWEEN -40 AND 40 AND temp_min_c = round(temp_min_c, 1)",
            name="shipments_temp_min_chk",
        ),
        CheckConstraint(
            "temp_max_c BETWEEN -40 AND 40 AND temp_max_c = round(temp_max_c, 1)",
            name="shipments_temp_max_chk",
        ),
        CheckConstraint(
            "char_length(cancel_reason) BETWEEN 2 AND 200", name="shipments_cancel_reason_chk"
        ),
        CheckConstraint("version >= 1", name="shipments_version_chk"),
        UniqueConstraint("code", name="shipments_code_key"),
        ForeignKeyConstraint(
            ["company_id", "truck_id"],
            ["trucks.company_id", "trucks.id"],
            name="shipments_truck_same_company",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "driver_id"],
            ["drivers.company_id", "drivers.id"],
            name="shipments_driver_same_company",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "company_id IS NOT NULL OR (truck_id IS NULL AND driver_id IS NULL)",
            name="shipments_no_company_no_resources",
        ),
        CheckConstraint(
            "status IN ('draft', 'cancelled') OR ("
            "company_id IS NOT NULL AND truck_id IS NOT NULL AND driver_id IS NOT NULL "
            "AND origin IS NOT NULL AND destination IS NOT NULL "
            "AND temp_min_c IS NOT NULL AND temp_max_c IS NOT NULL "
            "AND planned_start IS NOT NULL AND planned_end IS NOT NULL)",
            name="shipments_planned_fields_required",
        ),
        CheckConstraint("temp_min_c <= temp_max_c", name="shipments_limits_in_order"),
        CheckConstraint("planned_end > planned_start", name="shipments_planned_times_in_order"),
        CheckConstraint("actual_end >= actual_start", name="shipments_actual_times_in_order"),
        CheckConstraint(
            "status NOT IN ('draft', 'planned') OR actual_start IS NULL",
            name="shipments_unstarted_has_no_actual_start",
        ),
        CheckConstraint(
            "status NOT IN ('in_progress', 'completed') OR actual_start IS NOT NULL",
            name="shipments_started_has_actual_start",
        ),
        CheckConstraint(
            "(status = 'completed') = (actual_end IS NOT NULL)",
            name="shipments_completed_actual_end",
        ),
        CheckConstraint(
            "(status = 'cancelled') = (cancel_reason IS NOT NULL) "
            "AND (cancel_reason IS NULL) = (cancelled_by IS NULL) "
            "AND (cancel_reason IS NULL) = (cancelled_at IS NULL)",
            name="shipments_cancel_fields",
        ),
        Index(
            "shipments_one_open_per_truck",
            "truck_id",
            unique=True,
            postgresql_where=text("status IN ('planned', 'in_progress')"),
        ),
        Index(
            "shipments_one_open_per_driver",
            "driver_id",
            unique=True,
            postgresql_where=text("status IN ('planned', 'in_progress')"),
        ),
        Index("shipments_list_idx", desc("created_at"), desc("id")),
        Index("shipments_company_list_idx", "company_id", desc("created_at"), desc("id")),
        Index("shipments_company_start_idx", "company_id", "planned_start"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    code: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("('S-' || nextval('shipment_code_seq'))")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    company_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=True,
    )
    truck_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    driver_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    origin: Mapped[str | None] = mapped_column(Text, nullable=True)
    destination: Mapped[str | None] = mapped_column(Text, nullable=True)
    temp_min_c: Mapped[Decimal | None] = mapped_column(Numeric(), nullable=True)
    temp_max_c: Mapped[Decimal | None] = mapped_column(Numeric(), nullable=True)
    planned_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    planned_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("admin_users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
