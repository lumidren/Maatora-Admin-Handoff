"""Pydantic validation schemas and DTOs for company trucks (P005)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.base import MAX_INT32, BaseInputSchema
from app.schemas.plate import validate_egyptian_plate


class TruckCreate(BaseInputSchema):
    """POST /api/v1/companies/{company_id}/trucks payload (P005 rules 1 & 9)."""

    plate: str
    model: str | None = Field(default=None, min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("plate")
    @classmethod
    def _validate_plate(cls, value: str) -> str:
        return validate_egyptian_plate(value)

    @field_validator("note")
    @classmethod
    def _normalize_empty_note(cls, value: str | None) -> str | None:
        if value is not None and value == "":
            return None
        return value


class TruckUpdate(BaseInputSchema):
    """PATCH /api/v1/companies/{company_id}/trucks/{truck_id} partial update with version lock."""

    version: int = Field(ge=1, le=MAX_INT32)
    plate: str | None = None
    model: str | None = Field(default=None, min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("plate")
    @classmethod
    def _validate_plate(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_egyptian_plate(value)

    @field_validator("note")
    @classmethod
    def _normalize_empty_note(cls, value: str | None) -> str | None:
        if value is not None and value == "":
            return None
        return value

    @model_validator(mode="after")
    def _reject_explicit_null_plate(self) -> "TruckUpdate":
        if "plate" in self.model_fields_set and self.plate is None:
            raise ValueError("plate cannot be null")
        return self


class TruckResponse(BaseModel):
    """API response schema for one company truck."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    plate: str
    model: str | None
    note: str | None
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class TruckRecord(BaseModel):
    """Repository DTO for trucks."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: int
    company_id: int
    plate: str
    model: str | None
    note: str | None
    archived_at: datetime | None
    archived_by: int | None
    version: int
    created_at: datetime
    updated_at: datetime
