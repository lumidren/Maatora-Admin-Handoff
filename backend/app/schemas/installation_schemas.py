"""Pydantic validation schemas and DTOs for device installations (P007)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.base import MAX_BIGINT, BaseInputSchema
from app.schemas.company_schemas import normalize_phone_e164
from app.schemas.stock_schemas import DeviceStatus, cairo_today

type InstallationEndReason = Literal["removed", "fault"]


def _validate_not_in_future(value: date, *, label: str) -> date:
    if value > cairo_today():
        raise ValueError(f"{label} cannot be in the future")
    return value


class DeviceInstallRequest(BaseInputSchema):
    """POST /api/v1/devices/{device_id}/install payload (P007 rules 2-4, 7)."""

    truck_id: int = Field(ge=1, le=MAX_BIGINT)
    company_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    installer_name: str = Field(min_length=1, max_length=100)
    installer_phone: str
    installed_on: date

    @field_validator("installer_phone")
    @classmethod
    def _validate_phone(cls, value: str) -> str:
        return normalize_phone_e164(value)

    @field_validator("installed_on")
    @classmethod
    def _validate_installed_on(cls, value: date) -> date:
        return _validate_not_in_future(value, label="Installation date")


class DeviceRemoveRequest(BaseInputSchema):
    """POST /api/v1/devices/{device_id}/remove payload (P007 rules 5 & 7)."""

    company_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)
    removed_by_name: str = Field(min_length=1, max_length=100)
    removed_by_phone: str
    removed_on: date

    @field_validator("removed_by_phone")
    @classmethod
    def _validate_phone(cls, value: str) -> str:
        return normalize_phone_e164(value)

    @field_validator("removed_on")
    @classmethod
    def _validate_removed_on(cls, value: date) -> date:
        return _validate_not_in_future(value, label="Removal date")


class InstallationResponse(BaseModel):
    """Company Devices tab row showing active installation or historical record (P007)."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    truck_id: int
    truck_plate: str
    device_id: int
    device_code: str
    device_serial_number: str
    device_model: str
    purchase_id: int
    purchased_on: date
    purchase_quantity: int
    device_status: DeviceStatus
    installer_name: str
    installer_phone: str
    installed_on: date
    end_reason: InstallationEndReason | None
    removed_on: date | None
    removed_by_name: str | None
    removed_by_phone: str | None
    removed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class InstallationRecord(BaseModel):
    """Repository DTO for raw ``device_installations`` rows."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: int
    company_id: int
    truck_id: int
    device_id: int
    installer_name: str
    installer_phone: str
    installed_on: date
    end_reason: InstallationEndReason | None
    removed_on: date | None
    removed_by_name: str | None
    removed_by_phone: str | None
    removed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CompanyDeviceInstallationRecord(BaseModel):
    """Repository DTO joining ``device_installations`` with truck, device, and purchase."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    truck_id: int
    truck_plate: str
    device_id: int
    device_code: str
    device_serial_number: str
    device_model: str
    purchase_id: int
    purchased_on: date
    purchase_quantity: int
    device_status: DeviceStatus
    installer_name: str
    installer_phone: str
    installed_on: date
    end_reason: InstallationEndReason | None
    removed_on: date | None
    removed_by_name: str | None
    removed_by_phone: str | None
    removed_at: datetime | None
    created_at: datetime
    updated_at: datetime
