"""Pydantic validation schemas and DTOs for shipments (P008)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.base import MAX_BIGINT, MAX_INT32, BaseInputSchema

type ShipmentStatus = Literal["draft", "planned", "in_progress", "completed", "cancelled"]
type ShipmentStatusFilter = Literal[
    "all", "draft", "planned", "in_progress", "completed", "cancelled"
]

_TEMP_MIN = Decimal("-40")
_TEMP_MAX = Decimal("40")
_ONE_DECIMAL = Decimal("0.1")


def _validate_temp_c(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite():
        raise ValueError("Temperature must be a valid number")
    if value < _TEMP_MIN or value > _TEMP_MAX:
        raise ValueError("Temperature must be between -40 and +40 °C")
    quantized = value.quantize(_ONE_DECIMAL)
    if quantized != value:
        raise ValueError("Temperature can have at most one decimal place")
    return Decimal("0.0") if quantized == 0 else quantized


class ShipmentCreate(BaseInputSchema):
    """POST /api/v1/shipments payload (Draft or Planned, P008 rules 1-3, 12)."""

    status: Literal["draft", "planned"] = "draft"
    company_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    truck_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    driver_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    origin: str | None = Field(default=None, min_length=2, max_length=100)
    destination: str | None = Field(default=None, min_length=2, max_length=100)
    temp_min_c: Decimal | None = None
    temp_max_c: Decimal | None = None
    planned_start: AwareDatetime | None = None
    planned_end: AwareDatetime | None = None

    @field_validator("temp_min_c", "temp_max_c")
    @classmethod
    def _check_temp(cls, value: Decimal | None) -> Decimal | None:
        return _validate_temp_c(value)

    @model_validator(mode="after")
    def _check_cross_fields(self) -> "ShipmentCreate":
        if self.company_id is None and (self.truck_id is not None or self.driver_id is not None):
            raise ValueError("A shipment without a company cannot have a truck or driver")
        if (
            self.temp_min_c is not None
            and self.temp_max_c is not None
            and self.temp_min_c > self.temp_max_c
        ):
            raise ValueError("Minimum temperature cannot be above maximum temperature")
        if (
            self.planned_start is not None
            and self.planned_end is not None
            and self.planned_end <= self.planned_start
        ):
            raise ValueError("Planned end time must be after planned start time")
        return self


class ShipmentUpdate(BaseInputSchema):
    """PATCH /api/v1/shipments/{id} partial update with optimistic version lock."""

    version: int = Field(ge=1, le=MAX_INT32)
    company_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    truck_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    driver_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    origin: str | None = Field(default=None, min_length=2, max_length=100)
    destination: str | None = Field(default=None, min_length=2, max_length=100)
    temp_min_c: Decimal | None = None
    temp_max_c: Decimal | None = None
    planned_start: AwareDatetime | None = None
    planned_end: AwareDatetime | None = None

    @field_validator("temp_min_c", "temp_max_c")
    @classmethod
    def _check_temp(cls, value: Decimal | None) -> Decimal | None:
        return _validate_temp_c(value)

    @model_validator(mode="after")
    def _check_local_pairs(self) -> "ShipmentUpdate":
        if (
            self.temp_min_c is not None
            and self.temp_max_c is not None
            and self.temp_min_c > self.temp_max_c
        ):
            raise ValueError("Minimum temperature cannot be above maximum temperature")
        if (
            self.planned_start is not None
            and self.planned_end is not None
            and self.planned_end <= self.planned_start
        ):
            raise ValueError("Planned end time must be after planned start time")
        return self


class ShipmentTransitionRequest(BaseInputSchema):
    """POST /api/v1/shipments/{id}/transition payload (T012 + T013)."""

    to: ShipmentStatus
    version: int = Field(ge=1, le=MAX_INT32)
    reason: str | None = Field(default=None, min_length=2, max_length=200)

    @model_validator(mode="after")
    def _check_reason(self) -> "ShipmentTransitionRequest":
        if self.to == "cancelled" and self.reason is None:
            raise ValueError("Cancel reason is required (2 to 200 characters)")
        if self.to != "cancelled" and self.reason is not None:
            raise ValueError("Cancel reason is only allowed when cancelling a shipment")
        return self


class OpenShipmentSummary(BaseModel):
    """Lightweight reference to a Planned or In Progress shipment holding a truck or driver."""

    model_config = ConfigDict(frozen=True)

    id: int
    code: str
    status: Literal["planned", "in_progress"]


class ShipmentResponse(BaseModel):
    """API response schema for one shipment with company, truck, driver, and device info."""

    model_config = ConfigDict(frozen=True)

    id: int
    code: str
    status: ShipmentStatus
    company_id: int | None
    company_name: str | None
    company_is_active: bool | None
    truck_id: int | None
    truck_plate: str | None
    truck_archived: bool | None
    driver_id: int | None
    driver_name: str | None
    driver_archived: bool | None
    device_id: int | None
    device_code: str | None
    origin: str | None
    destination: str | None
    temp_min_c: Decimal | None
    temp_max_c: Decimal | None
    planned_start: datetime | None
    planned_end: datetime | None
    actual_start: datetime | None
    actual_end: datetime | None
    cancel_reason: str | None
    cancelled_by: int | None
    cancelled_by_name: str | None
    cancelled_at: datetime | None
    warning: str | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class ShipmentRecord(BaseModel):
    """Repository DTO joining ``shipments`` with company, truck, driver, admin, and device."""

    model_config = ConfigDict(frozen=True)

    id: int
    code: str
    status: ShipmentStatus
    company_id: int | None
    company_name: str | None
    company_is_active: bool | None
    truck_id: int | None
    truck_plate: str | None
    truck_archived: bool | None
    driver_id: int | None
    driver_name: str | None
    driver_archived: bool | None
    device_id: int | None
    device_code: str | None
    origin: str | None
    destination: str | None
    temp_min_c: Decimal | None
    temp_max_c: Decimal | None
    planned_start: datetime | None
    planned_end: datetime | None
    actual_start: datetime | None
    actual_end: datetime | None
    cancel_reason: str | None
    cancelled_by: int | None
    cancelled_by_name: str | None
    cancelled_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime
