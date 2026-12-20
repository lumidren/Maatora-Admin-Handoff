"""SQLAlchemy ORM models for device installations, subscriptions, and alerts (T007)."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    desc,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class DeviceInstallation(Base):
    """History of stock devices installed in company trucks (P007, database.md)."""

    __tablename__ = "device_installations"
    __table_args__ = (
        CheckConstraint(
            "char_length(installer_name) BETWEEN 1 AND 100",
            name="device_installations_installer_name_chk",
        ),
        CheckConstraint(
            "installer_phone ~ '^\\+[1-9][0-9]{1,14}$'",
            name="device_installations_installer_phone_chk",
        ),
        CheckConstraint(
            "end_reason IN ('removed', 'fault')",
            name="device_installations_end_reason_chk",
        ),
        CheckConstraint(
            "char_length(removed_by_name) BETWEEN 1 AND 100",
            name="device_installations_removed_by_name_chk",
        ),
        CheckConstraint(
            "removed_by_phone ~ '^\\+[1-9][0-9]{1,14}$'",
            name="device_installations_removed_by_phone_chk",
        ),
        CheckConstraint(
            "(end_reason IS NULL AND removed_on IS NULL AND removed_by_name IS NULL "
            "AND removed_by_phone IS NULL AND removed_at IS NULL) "
            "OR (end_reason IS NOT NULL AND removed_on IS NOT NULL "
            "AND removed_by_name IS NOT NULL AND removed_by_phone IS NOT NULL "
            "AND removed_at IS NOT NULL)",
            name="device_installations_end_fields",
        ),
        CheckConstraint(
            "removed_on IS NULL OR removed_on >= installed_on",
            name="device_installations_dates_in_order",
        ),
        ForeignKeyConstraint(
            ["company_id", "truck_id"],
            ["trucks.company_id", "trucks.id"],
            name="device_installations_truck_same_company",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("company_id", "id", name="device_installations_company_id_id_key"),
        Index(
            "device_installations_one_per_device",
            "device_id",
            unique=True,
            postgresql_where=text("removed_on IS NULL"),
        ),
        Index(
            "device_installations_one_per_truck",
            "truck_id",
            unique=True,
            postgresql_where=text("removed_on IS NULL"),
        ),
        Index("device_installations_truck_idx", "truck_id", desc("installed_on")),
        Index("device_installations_device_idx", "device_id", desc("installed_on")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    company_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    truck_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    device_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("devices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    installer_name: Mapped[str] = mapped_column(Text, nullable=False)
    installer_phone: Mapped[str] = mapped_column(Text, nullable=False)
    installed_on: Mapped[date] = mapped_column(Date, nullable=False)
    end_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    removed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    removed_by_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    removed_by_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Subscription(Base):
    """Auto-managed 1:1 per-installation monthly subscription (P004 rules 3, 5, 6)."""

    __tablename__ = "subscriptions"
    __table_args__ = (
        CheckConstraint("monthly_amount >= 0", name="subscriptions_monthly_amount_chk"),
        CheckConstraint("currency = 'EGP'", name="subscriptions_currency_chk"),
        CheckConstraint(
            "ends_on IS NULL OR ends_on >= starts_on",
            name="subscriptions_dates_in_order",
        ),
        ForeignKeyConstraint(
            ["company_id", "installation_id"],
            ["device_installations.company_id", "device_installations.id"],
            name="subscriptions_installation_same_company",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("installation_id", name="subscriptions_installation_key"),
        Index("subscriptions_company_idx", "company_id", desc("starts_on"), desc("id")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    company_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    installation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    monthly_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'EGP'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Alert(Base):
    """Company fault alert created when an installed device enters Fault (P014)."""

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint("char_length(fault_note) BETWEEN 1 AND 500", name="alerts_fault_note_chk"),
        CheckConstraint(
            "(acknowledged_by IS NULL) = (acknowledged_at IS NULL)",
            name="alerts_acknowledged_pair",
        ),
        ForeignKeyConstraint(
            ["company_id", "installation_id"],
            ["device_installations.company_id", "device_installations.id"],
            name="alerts_installation_same_company",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("installation_id", name="alerts_installation_key"),
        Index("alerts_company_idx", "company_id", "resolved_at", desc("fault_on"), desc("id")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    company_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    installation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fault_on: Mapped[date] = mapped_column(Date, nullable=False)
    fault_note: Mapped[str] = mapped_column(Text, nullable=False)
    acknowledged_by: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("admin_users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
