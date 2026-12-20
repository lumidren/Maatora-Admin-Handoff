"""Pydantic validation schemas and DTOs for purchases and device stock."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.base import MAX_BIGINT, MAX_INT32, BaseInputSchema
from app.schemas.company_schemas import normalize_phone_e164

CAIRO_TZ = ZoneInfo("Africa/Cairo")
_MAX_TOTAL_COST = Decimal("9999999999.99")

type DeviceStatus = Literal["in_stock", "installed", "fault", "archived"]


def cairo_today() -> date:
    """Return today's calendar date in Africa/Cairo timezone (tdrs/T002, P009)."""
    return datetime.now(CAIRO_TZ).date()


def _validate_single_model(value: str) -> str:
    if any(sep in value for sep in (",", ";", "\n", "\r")):
        raise ValueError("A purchase must be for one model only")
    return value


def _validate_total_cost(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite():
        raise ValueError("Total cost must be a valid number")
    if value < Decimal("0"):
        raise ValueError("Total cost cannot be negative")
    if value > _MAX_TOTAL_COST:
        raise ValueError("Total cost exceeds maximum allowed value")
    quantized = value.quantize(Decimal("0.01"))
    if quantized != value:
        raise ValueError("Total cost can have at most 2 decimal places")
    return Decimal("0.00") if quantized == 0 else quantized


def _validate_not_in_future(value: date, *, label: str) -> date:
    if value > cairo_today():
        raise ValueError(f"{label} cannot be in the future")
    return value


class PurchaseCreate(BaseInputSchema):
    """POST /api/v1/purchases validated form fields (P009 rule 6)."""

    purchased_on: date
    model: str = Field(min_length=1, max_length=100)
    quantity: int = Field(ge=1, le=MAX_INT32)
    bought_by: str = Field(min_length=1, max_length=100)
    received_by: str = Field(min_length=1, max_length=100)
    supplier: str | None = Field(default=None, min_length=1, max_length=100)
    total_cost: Decimal | None = None

    @field_validator("purchased_on")
    @classmethod
    def _check_purchased_on(cls, value: date) -> date:
        return _validate_not_in_future(value, label="Purchase date")

    @field_validator("model")
    @classmethod
    def _check_model(cls, value: str) -> str:
        return _validate_single_model(value)

    @field_validator("total_cost")
    @classmethod
    def _check_total_cost(cls, value: Decimal | None) -> Decimal | None:
        return _validate_total_cost(value)


class PurchaseUpdate(BaseInputSchema):
    """PATCH /api/v1/purchases/{id} partial update fields with optimistic version lock."""

    version: int = Field(ge=1, le=MAX_INT32)
    purchased_on: date | None = None
    model: str | None = Field(default=None, min_length=1, max_length=100)
    quantity: int | None = Field(default=None, ge=1, le=MAX_INT32)
    bought_by: str | None = Field(default=None, min_length=1, max_length=100)
    received_by: str | None = Field(default=None, min_length=1, max_length=100)
    supplier: str | None = Field(default=None, min_length=1, max_length=100)
    total_cost: Decimal | None = None

    @field_validator("purchased_on")
    @classmethod
    def _check_purchased_on(cls, value: date | None) -> date | None:
        if value is None:
            return None
        return _validate_not_in_future(value, label="Purchase date")

    @field_validator("model")
    @classmethod
    def _check_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_single_model(value)

    @field_validator("total_cost")
    @classmethod
    def _check_total_cost(cls, value: Decimal | None) -> Decimal | None:
        return _validate_total_cost(value)

    @model_validator(mode="after")
    def _reject_explicit_nulls_for_required(self) -> "PurchaseUpdate":
        required_fields = {"purchased_on", "model", "quantity", "bought_by", "received_by"}
        for name in self.model_fields_set & required_fields:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class DeviceCreate(BaseInputSchema):
    """POST /api/v1/devices payload (P009 rules 1 & 6)."""

    purchase_id: int = Field(ge=1, le=MAX_BIGINT)
    code: str = Field(min_length=1, max_length=100)
    serial_number: str = Field(min_length=1, max_length=100)
    model: str | None = Field(default=None, min_length=1, max_length=100)


class DeviceUpdate(BaseInputSchema):
    """PATCH /api/v1/devices/{id} payload with optimistic version lock."""

    version: int = Field(ge=1, le=MAX_INT32)
    code: str | None = Field(default=None, min_length=1, max_length=100)
    serial_number: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _reject_explicit_nulls(self) -> "DeviceUpdate":
        for name in self.model_fields_set & {"code", "serial_number"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class MarkFaultRequest(BaseInputSchema):
    """POST /api/v1/devices/{id}/mark-fault payload (P007 rule 7, P009 rule 8)."""

    fault_on: date
    fault_note: str = Field(min_length=1, max_length=500)
    company_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    removed_by_name: str | None = Field(default=None, min_length=1, max_length=100)
    removed_by_phone: str | None = None

    @field_validator("fault_on")
    @classmethod
    def _check_fault_on(cls, value: date) -> date:
        return _validate_not_in_future(value, label="Fault date")

    @field_validator("removed_by_phone")
    @classmethod
    def _check_removed_by_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_phone_e164(value)


class PurchaseResponse(BaseModel):
    """Purchase history response item."""

    model_config = ConfigDict(frozen=True)

    id: int
    purchased_on: date
    model: str
    quantity: int
    registered_count: int
    bought_by: str
    received_by: str
    supplier: str | None
    total_cost: Decimal | None
    currency: str
    receipt_file_id: UUID | None
    receipt_original_name: str | None
    receipt_size_bytes: int | None
    version: int
    created_at: datetime
    updated_at: datetime


class DeviceResponse(BaseModel):
    """Device stock response item (model derived from purchases.model)."""

    model_config = ConfigDict(frozen=True)

    id: int
    code: str
    serial_number: str
    purchase_id: int
    model: str
    purchased_on: date
    purchase_quantity: int
    status: DeviceStatus
    fault_on: date | None
    fault_note: str | None
    archived_at: datetime | None
    archived_by: int | None
    company_id: int | None = None
    company_name: str | None = None
    truck_id: int | None = None
    truck_plate: str | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class PurchaseRecord(BaseModel):
    """Internal repository DTO for purchases with registered_count and receipt metadata."""

    model_config = ConfigDict(frozen=True)

    id: int
    purchased_on: date
    model: str
    quantity: int
    registered_count: int
    bought_by: str
    received_by: str
    supplier: str | None
    total_cost: Decimal | None
    currency: str
    receipt_file_id: UUID | None
    receipt_original_name: str | None
    receipt_size_bytes: int | None
    version: int
    created_at: datetime
    updated_at: datetime


class DeviceRecord(BaseModel):
    """Internal repository DTO for devices joined with their purchase."""

    model_config = ConfigDict(frozen=True)

    id: int
    code: str
    serial_number: str
    purchase_id: int
    model: str
    purchased_on: date
    purchase_quantity: int
    status: DeviceStatus
    fault_on: date | None
    fault_note: str | None
    archived_at: datetime | None
    archived_by: int | None
    company_id: int | None = None
    company_name: str | None = None
    truck_id: int | None = None
    truck_plate: str | None = None
    version: int
    created_at: datetime
    updated_at: datetime
