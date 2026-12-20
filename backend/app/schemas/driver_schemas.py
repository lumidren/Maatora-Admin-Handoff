"""Pydantic validation schemas and DTOs for company drivers (P006)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.base import MAX_INT32, BaseInputSchema
from app.schemas.company_schemas import normalize_phone_e164


class DriverCreate(BaseInputSchema):
    """POST /api/v1/companies/{company_id}/drivers payload (P006 rules 1 & 6)."""

    full_name: str = Field(min_length=2, max_length=60)
    phone: str

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, value: str) -> str:
        return normalize_phone_e164(value)


class DriverUpdate(BaseInputSchema):
    """PATCH /api/v1/companies/{company_id}/drivers/{driver_id} partial update with version."""

    version: int = Field(ge=1, le=MAX_INT32)
    full_name: str | None = Field(default=None, min_length=2, max_length=60)
    phone: str | None = None

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_phone_e164(value)

    @model_validator(mode="after")
    def _reject_explicit_nulls(self) -> "DriverUpdate":
        for field_name in self.model_fields_set & {"full_name", "phone"}:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class DriverResponse(BaseModel):
    """API response schema for one company driver."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    full_name: str
    phone: str
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class DriverRecord(BaseModel):
    """Repository DTO for drivers."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: int
    company_id: int
    full_name: str
    phone: str
    archived_at: datetime | None
    archived_by: int | None
    version: int
    created_at: datetime
    updated_at: datetime
