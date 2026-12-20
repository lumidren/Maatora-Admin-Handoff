"""SQLAlchemy ORM models for telemetry readings and live view visits (T009)."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    Text,
    desc,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TelemetryReading(Base):
    """Append-only sample telemetry reading linked to a stock device (P011, tdrs/T005)."""

    __tablename__ = "telemetry_readings"
    __table_args__ = (
        CheckConstraint("latitude BETWEEN -90 AND 90", name="telemetry_readings_latitude_chk"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="telemetry_readings_longitude_chk"),
        CheckConstraint(
            "char_length(device_status) BETWEEN 1 AND 100",
            name="telemetry_readings_device_status_chk",
        ),
        CheckConstraint(
            "char_length(warning_note) BETWEEN 1 AND 500",
            name="telemetry_readings_warning_note_chk",
        ),
        Index("telemetry_readings_device_time_idx", "device_id", desc("recorded_at")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    device_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("devices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    latitude: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    longitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    temperature_c: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    device_status: Mapped[str] = mapped_column(Text, nullable=False)
    warning_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LiveViewVisit(Base):
    """Per-session live viewing timestamp used to detect new viewings vs 30s polls (tdrs/T005)."""

    __tablename__ = "live_view_visits"
    __table_args__ = (
        Index("live_view_visits_jti_idx", "session_jti"),
        Index("live_view_visits_last_call_idx", "last_called_at"),
    )

    admin_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("admin_users.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    shipment_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("shipments.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    session_jti: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    last_called_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
