"""Base Pydantic schemas: strict input parsing, pagination, and error envelope."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.errors import ErrorCode

MAX_BIGINT: int = 9_223_372_036_854_775_807
MAX_INT32: int = 2_147_483_647

_BIDI_OVERRIDE_TABLE = str.maketrans(
    "",
    "",
    "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069",
)


def _reject_nul(value: Any) -> Any:
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError("NUL bytes are not allowed")
        return value
    if isinstance(value, dict):
        return {key: _reject_nul(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_reject_nul(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_reject_nul(item) for item in value)
    return value


def strip_bidi_overrides(value: Any) -> Any:
    """Recursively strip Unicode Bidi override characters (U+202A-U+202E, U+2066-U+2069)."""
    if isinstance(value, str):
        return value.translate(_BIDI_OVERRIDE_TABLE)
    if isinstance(value, dict):
        return {key: strip_bidi_overrides(item) for key, item in value.items()}
    if isinstance(value, list):
        return [strip_bidi_overrides(item) for item in value]
    if isinstance(value, tuple):
        return tuple(strip_bidi_overrides(item) for item in value)
    return value


class BaseInputSchema(BaseModel):
    """Base model for API inputs: forbids unknown fields, strips whitespace and Bidi overrides."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    @model_validator(mode="before")
    @classmethod
    def _sanitize_bidi_overrides(cls, data: Any) -> Any:
        return strip_bidi_overrides(_reject_nul(data))


class PaginationParams(BaseInputSchema):
    """Standard list pagination and search query parameters (tdrs/T003)."""

    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=25, ge=1, le=100)
    search: str | None = Field(default=None, max_length=100)


class PaginatedResponse[T](BaseModel):
    """Standard list response envelope (tdrs/T003)."""

    items: list[T]
    total: int
    page: int
    page_size: int


class ErrorDetail(BaseModel):
    """Error payload inside the uniform API error envelope."""

    code: ErrorCode
    message: str
    details: Any = None


class ErrorEnvelope(BaseModel):
    """Uniform API error envelope (tdrs/T003)."""

    error: ErrorDetail
