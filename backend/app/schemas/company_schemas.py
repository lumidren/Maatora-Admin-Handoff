"""Pydantic validation schemas and DTOs for companies, contracts, files, and subscriptions."""

import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import phonenumbers
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.auth_schemas import normalize_email
from app.schemas.base import MAX_INT32, BaseInputSchema, strip_bidi_overrides

_E164_RE = re.compile(r"^\+[1-9][0-9]{1,14}$")


def normalize_phone_e164(raw_phone: str) -> str:
    """Parse an international phone number (Egypt +20 default) into canonical E.164."""
    cleaned = str(strip_bidi_overrides(raw_phone)).strip()
    if not cleaned:
        raise ValueError("Phone number is required")
    try:
        parsed = phonenumbers.parse(cleaned, "EG")
    except phonenumbers.NumberParseException as exc:
        raise ValueError("Enter a valid phone number") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise ValueError("Enter a valid phone number")
    formatted = str(phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164))
    if not _E164_RE.fullmatch(formatted):
        raise ValueError("Enter a valid phone number")
    return formatted


class CompanyCreate(BaseInputSchema):
    """POST /api/v1/companies request payload (P003, P004)."""

    name: str = Field(min_length=1, max_length=100)
    contract_signed_on: date
    contract_starts_on: date
    contact_name: str = Field(min_length=1, max_length=100)
    contact_phone: str
    contact_email: str
    contact_address: str = Field(min_length=1, max_length=500)
    is_active: bool = True

    @field_validator("contact_phone")
    @classmethod
    def _validate_phone(cls, value: str) -> str:
        return normalize_phone_e164(value)

    @field_validator("contact_email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return normalize_email(value)


class CompanyUpdate(BaseInputSchema):
    """PATCH /api/v1/companies/{id} partial update payload with optimistic version lock."""

    version: int = Field(ge=1, le=MAX_INT32)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    contract_signed_on: date | None = None
    contract_starts_on: date | None = None
    contact_name: str | None = Field(default=None, min_length=1, max_length=100)
    contact_phone: str | None = None
    contact_email: str | None = None
    contact_address: str | None = Field(default=None, min_length=1, max_length=500)
    is_active: bool | None = None

    @field_validator("contact_phone")
    @classmethod
    def _validate_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_phone_e164(value)

    @field_validator("contact_email")
    @classmethod
    def _validate_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_email(value)

    @model_validator(mode="after")
    def _reject_explicit_nulls(self) -> "CompanyUpdate":
        non_nullable = {
            "name",
            "contract_signed_on",
            "contract_starts_on",
            "contact_name",
            "contact_phone",
            "contact_email",
            "contact_address",
            "is_active",
        }
        for field_name in self.model_fields_set & non_nullable:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class ContractCreate(BaseInputSchema):
    """Validated metadata fields for POST /api/v1/companies/{id}/contracts (P004 rule 7)."""

    number: str = Field(min_length=1, max_length=100)
    contractor_name: str = Field(min_length=1, max_length=100)
    signed_on: date
    starts_on: date
    ends_on: date | None = None

    @model_validator(mode="after")
    def _check_dates_in_order(self) -> "ContractCreate":
        if self.ends_on is not None and self.ends_on < self.starts_on:
            raise ValueError("Contract end date cannot be before start date")
        return self


class ContractUpdate(BaseInputSchema):
    """PATCH /api/v1/companies/{id}/contracts/{contract_id} partial update with version lock."""

    version: int = Field(ge=1, le=MAX_INT32)
    number: str | None = Field(default=None, min_length=1, max_length=100)
    contractor_name: str | None = Field(default=None, min_length=1, max_length=100)
    signed_on: date | None = None
    starts_on: date | None = None
    ends_on: date | None = None

    @model_validator(mode="after")
    def _validate_partial_contract(self) -> "ContractUpdate":
        required_fields = {"number", "contractor_name", "signed_on", "starts_on"}
        for field_name in self.model_fields_set & required_fields:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        if (
            self.starts_on is not None
            and self.ends_on is not None
            and self.ends_on < self.starts_on
        ):
            raise ValueError("Contract end date cannot be before start date")
        return self


class CompanyResponse(BaseModel):
    """Company detail response."""

    model_config = ConfigDict(frozen=True)

    id: int
    name: str
    contract_signed_on: date
    contract_starts_on: date
    contact_name: str
    contact_phone: str
    contact_email: str
    contact_address: str
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime


class CompanyListItemResponse(CompanyResponse):
    """Company directory list item including summary counts (P003 rule 2)."""

    trucks_count: int = 0
    drivers_count: int = 0
    devices_count: int = 0
    active_shipments_count: int = 0


class ContractResponse(BaseModel):
    """Company contract response including stored PDF metadata."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    number: str
    contractor_name: str
    signed_on: date
    starts_on: date
    ends_on: date | None
    pdf_file_id: UUID
    pdf_original_name: str
    pdf_size_bytes: int
    version: int
    created_at: datetime
    updated_at: datetime


class SubscriptionResponse(BaseModel):
    """Read-only subscription item matching engineering/database.md and tasks/T007."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    installation_id: int
    device_id: int
    device_code: str
    device_model: str
    truck_id: int
    truck_plate: str
    starts_on: date
    ends_on: date | None = None
    monthly_amount: Decimal | None = None
    currency: str = "EGP"


class StoredFileRecord(BaseModel):
    """Repository DTO for stored_files."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: UUID
    original_name: str
    content_type: str
    size_bytes: int
    uploaded_by: int
    uploaded_at: datetime


class CompanyRecord(BaseModel):
    """Repository DTO for companies."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: int
    name: str
    contract_signed_on: date
    contract_starts_on: date
    contact_name: str
    contact_phone: str
    contact_email: str
    contact_address: str
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime


class ContractWithFileRecord(BaseModel):
    """Repository DTO joining contracts with their stored PDF metadata."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    number: str
    contractor_name: str
    signed_on: date
    starts_on: date
    ends_on: date | None
    pdf_file_id: UUID
    pdf_original_name: str
    pdf_size_bytes: int
    version: int
    created_at: datetime
    updated_at: datetime
