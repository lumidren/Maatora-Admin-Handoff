"""Pydantic schemas and DTOs for live data tracking and telemetry readings (P011, T009)."""

from datetime import datetime
from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.base import BaseInputSchema


class LiveDeviceSummary(BaseModel):
    """Installed device summary returned inside a live reading snapshot."""

    model_config = ConfigDict(frozen=True)

    id: int
    code: str
    serial_number: str
    model: str


class ActiveInstalledDeviceRecord(BaseModel):
    """Repository DTO carrying the active installed device and its installation timestamp."""

    model_config = ConfigDict(frozen=True)

    device: LiveDeviceSummary
    installed_at: datetime


class TelemetryReadingCreate(BaseInputSchema):
    """Validated telemetry reading insert payload (shared by tests and T010 generator)."""

    device_id: int = Field(ge=1)
    recorded_at: AwareDatetime
    latitude: Decimal = Field(ge=Decimal("-90"), le=Decimal("90"))
    longitude: Decimal = Field(ge=Decimal("-180"), le=Decimal("180"))
    temperature_c: Decimal = Field(ge=Decimal("-999.99"), le=Decimal("999.99"))
    device_status: str = Field(min_length=1, max_length=100)
    warning_note: str | None = Field(default=None, min_length=1, max_length=500)


class LiveTelemetryPayload(BaseModel):
    """Latest telemetry reading returned inside ``LiveReadingResponse``."""

    model_config = ConfigDict(frozen=True)

    recorded_at: AwareDatetime
    latitude: Decimal
    longitude: Decimal
    temperature_c: Decimal
    device_status: str
    warning_note: str | None


class LiveReadingResponse(BaseModel):
    """GET /api/v1/shipments/{id}/live response payload (P011, tdrs/T005)."""

    model_config = ConfigDict(frozen=True)

    shipment_id: int
    shipment_code: str
    temp_min_c: Decimal
    temp_max_c: Decimal
    device: LiveDeviceSummary | None
    reading: LiveTelemetryPayload | None
    out_of_range: bool
    is_offline: bool
    warnings: list[str]
    checked_at: AwareDatetime


class ActiveTelemetryTarget(BaseModel):
    """In Progress shipment with an active installed device for telemetry generation."""

    model_config = ConfigDict(frozen=True)

    shipment_id: int
    shipment_code: str
    company_id: int
    device_id: int
    device_code: str
    temp_min_c: Decimal
    temp_max_c: Decimal
