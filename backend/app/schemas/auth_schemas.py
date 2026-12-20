"""Pydantic validation schemas and DTOs for admin authentication and CLI commands."""

from datetime import datetime
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.base import strip_bidi_overrides


def normalize_email(raw_email: str) -> str:
    """Strip whitespace/Bidi overrides, validate syntax, and lowercase an email address."""
    if "\x00" in raw_email:
        raise ValueError("NUL bytes are not allowed")
    cleaned = strip_bidi_overrides(raw_email).strip()
    if not cleaned:
        raise ValueError("Email is required")
    if len(cleaned) > 254:
        raise ValueError("Email must be between 3 and 254 characters")
    try:
        validated = validate_email(cleaned, check_deliverability=False)
    except EmailNotValidError as exc:
        raise ValueError("Enter a valid email address") from exc
    normalized = validated.normalized.lower()
    if not (3 <= len(normalized) <= 254):
        raise ValueError("Email must be between 3 and 254 characters")
    return normalized


def validate_full_name(raw_name: str) -> str:
    """Strip whitespace/Bidi overrides and enforce 1-100 characters (P002 rule 10)."""
    if "\x00" in raw_name:
        raise ValueError("NUL bytes are not allowed")
    cleaned = str(strip_bidi_overrides(raw_name)).strip()
    if not (1 <= len(cleaned) <= 100):
        raise ValueError("Full name must be between 1 and 100 characters")
    return cleaned


def validate_password_policy(password: str) -> str:
    """Enforce P002 rule 11: >= 10 characters, at least one letter and one number."""
    if "\x00" in password:
        raise ValueError("NUL bytes are not allowed")
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters long")
    if len(password) > 1024:
        raise ValueError("Password exceeds maximum length")
    has_letter = any(ch.isalpha() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_letter and has_digit):
        raise ValueError("Password must include at least one letter and one number")
    return password


class LoginRequest(BaseModel):
    """POST /api/v1/auth/login payload.

    Strips/lowercases only ``email``; never strips whitespace from ``password`` and never
    enforces the 10-char creation rule on login so short passwords reach the service and
    return unified 401 (tasks/T003).
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=False,
        hide_input_in_errors=True,
    )

    email: str
    password: str = Field(min_length=1, max_length=1024)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return normalize_email(value)

    @field_validator("password")
    @classmethod
    def _reject_password_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("NUL bytes are not allowed")
        return value


class AdminProfileResponse(BaseModel):
    """Public admin identity returned by /auth/login and /auth/me (never password_hash or JWT)."""

    model_config = ConfigDict(frozen=True)

    id: int
    full_name: str
    email: str


class AdminUserRecord(BaseModel):
    """Internal repository DTO for admin_users (keeps ORM models out of Layer 3)."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: int
    full_name: str
    email: str
    password_hash: str
    is_active: bool
    password_changed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SignInAttemptRecord(BaseModel):
    """Internal repository DTO for sign_in_attempts."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    email: str
    failed_count: int
    locked_until: datetime | None
    updated_at: datetime


class LoginResult(BaseModel):
    """Service result returned by auth_service.login()."""

    model_config = ConfigDict(frozen=True)

    admin: AdminProfileResponse
    token: str


class VerifiedSession(BaseModel):
    """Service result returned by auth_service.verify_session()."""

    model_config = ConfigDict(frozen=True)

    admin: AdminProfileResponse
    jti: UUID
    auth_time: datetime
    refreshed_token: str | None = None
