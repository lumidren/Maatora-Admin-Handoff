"""Typed schemas, secret-key denylist, field-diff helpers, and query DTOs for activity_log."""

import math
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.base import BaseInputSchema

CAIRO_TZ = ZoneInfo("Africa/Cairo")
# prev_hash of the very first activity_log row (tdrs/T009 hash chain).
GENESIS_HASH: str = "0" * 64
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

FORBIDDEN_DETAIL_KEYS: frozenset[str] = frozenset(
    {
        "password",
        "password_hash",
        "token",
        "jti",
    }
)


def _assert_no_forbidden_keys(value: Any, *, path: str = "") -> None:
    """Recursively reject secret-bearing keys anywhere inside activity_log details."""
    if isinstance(value, Mapping):
        for raw_key, nested in value.items():
            key_str = str(raw_key)
            key_lower = key_str.strip().lower()
            full_path = f"{path}.{key_str}" if path else key_str
            if key_lower in FORBIDDEN_DETAIL_KEYS:
                raise ValueError(f"Forbidden secret key in activity details: {full_path!r}")
            _assert_no_forbidden_keys(nested, path=full_path)
    elif isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            _assert_no_forbidden_keys(item, path=f"{path}[{idx}]")


def normalize_detail_value(value: Any) -> Any:
    """Normalize Decimal, date, datetime, and UUID values to deterministic JSON primitives.

    Ensures PostgreSQL ``jsonb`` round-trips identically when ``verify_log_chain()``
    recomputes SHA-256 hashes (tasks/T002, P013 rule 5).
    """
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError("NUL bytes are not allowed in activity details")
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite float values are not allowed in activity details")
        if value == 0.0:
            return 0.0
        if abs(value) >= 1e16 and value.is_integer():
            return int(value)
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC).isoformat(timespec="microseconds")
        return value.astimezone(UTC).isoformat(timespec="microseconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): normalize_detail_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize_detail_value(item) for item in value]
    raise TypeError(f"Unsupported value type in activity details: {type(value).__name__}")


def build_field_diff(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Build a canonical ``{field: {"old": ..., "new": ...}}`` diff excluding unchanged fields.

    Values are normalized so ``Decimal``/``date``/``datetime``/``UUID`` serialize deterministically
    and never trigger false-positive hash mismatches after PostgreSQL ``jsonb`` round-trips.
    """
    all_keys = sorted(set(before.keys()) | set(after.keys()))
    diff: dict[str, dict[str, Any]] = {}
    for key in all_keys:
        if str(key).strip().lower() in FORBIDDEN_DETAIL_KEYS:
            raise ValueError(f"Forbidden secret key in field diff: {key!r}")
        old_val = normalize_detail_value(before.get(key))
        new_val = normalize_detail_value(after.get(key))
        if old_val != new_val:
            diff[str(key)] = {"old": old_val, "new": new_val}
    return diff


def parse_activity_date_bound(raw: str, *, is_end: bool) -> tuple[datetime, bool]:
    """Parse ``YYYY-MM-DD`` (Africa/Cairo) or aware ISO-8601 datetime into ``(utc_dt, exclusive)``.

    For ``YYYY-MM-DD``, start is ``00:00:00`` Cairo inclusive and end is ``(date + 1 day) 00:00:00``
    Cairo exclusive (half-open) to avoid microsecond and DST midnight edge cases (tasks/T008).
    """
    cleaned = raw.strip()
    if _DATE_ONLY_RE.fullmatch(cleaned):
        try:
            parsed_date = date.fromisoformat(cleaned)
            if is_end:
                next_day = parsed_date + timedelta(days=1)
                cairo_dt = datetime(
                    next_day.year, next_day.month, next_day.day, 0, 0, 0, tzinfo=CAIRO_TZ
                )
                return cairo_dt.astimezone(UTC), True
            cairo_dt = datetime(
                parsed_date.year, parsed_date.month, parsed_date.day, 0, 0, 0, tzinfo=CAIRO_TZ
            )
            return cairo_dt.astimezone(UTC), False
        except (ValueError, OverflowError) as exc:
            raise ValueError("Date filter is out of supported range") from exc

    normalized = cleaned[:-1] + "+00:00" if cleaned.endswith(("Z", "z")) else cleaned
    try:
        parsed_dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError("Expected YYYY-MM-DD date or timezone-aware ISO-8601 datetime") from exc
    if parsed_dt.tzinfo is None:
        raise ValueError("Datetime filter must include a timezone offset (or use YYYY-MM-DD)")
    try:
        return parsed_dt.astimezone(UTC), False
    except (ValueError, OverflowError) as exc:
        raise ValueError("Datetime filter is out of supported range") from exc


class ActivityEntryCreate(BaseModel):
    """Validated internal payload for appending one entry to ``activity_log``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: str = Field(min_length=1)
    record_type: str = Field(min_length=1)
    record_id: str = Field(min_length=1)
    admin_id: int | None = None
    company_id: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details")
    @classmethod
    def validate_and_normalize_details(cls, value: dict[str, Any]) -> dict[str, Any]:
        _assert_no_forbidden_keys(value)
        normalized = normalize_detail_value(value)
        if not isinstance(normalized, dict):
            raise ValueError("Activity details must be a JSON object")
        return normalized


class ActivityLogRecord(BaseModel):
    """Immutable DTO returned by ``activity_repository`` (keeps ORM models out of Layer 3)."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: int
    occurred_at: datetime
    admin_id: int | None
    action: str
    record_type: str
    record_id: str
    company_id: int | None
    details: dict[str, Any]
    prev_hash: str
    hash: str


class ChainCheckResult(BaseModel):
    """Result of ``verify_log_chain()`` / ``python -m app.cli check-log-chain``."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    row_count: int
    latest_hash: str | None = None
    first_invalid_id: int | None = None
    reason: str | None = None


class CleanupRemoval(BaseModel):
    """One permanently removed archived record to log as ``...removed_for_good``."""

    model_config = ConfigDict(frozen=True)

    action: str = Field(min_length=1)
    record_type: str = Field(min_length=1)
    record_id: str = Field(min_length=1)
    company_id: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class CleanupSummary(BaseModel):
    """Summary returned by ``cleanup_service.run_cleanup()`` / ``python -m app.cli clean-up``."""

    model_config = ConfigDict(frozen=True)

    acquired_lock: bool
    removed_counts: dict[str, int] = Field(default_factory=dict)
    pruned_counts: dict[str, int] = Field(default_factory=dict)


class ActivityLogQuery(BaseInputSchema):
    """Validated query parameters for ``GET /api/v1/activity-log`` (tasks/T008)."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        populate_by_name=True,
    )

    admin_id: int | None = Field(default=None, ge=1, le=9_223_372_036_854_775_807)
    action: str | None = Field(default=None, max_length=100)
    company_id: int | None = Field(default=None, ge=1, le=9_223_372_036_854_775_807)
    from_param: str | None = Field(default=None, alias="from")
    to_param: str | None = Field(default=None, alias="to")
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=25, ge=1, le=100)

    from_ts: datetime | None = Field(default=None, exclude=True)
    to_ts: datetime | None = Field(default=None, exclude=True)
    to_exclusive: bool = Field(default=False, exclude=True)

    @field_validator("from_param")
    @classmethod
    def _validate_from_param(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        parse_activity_date_bound(value, is_end=False)
        return value

    @field_validator("to_param")
    @classmethod
    def _validate_to_param(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        parse_activity_date_bound(value, is_end=True)
        return value

    @model_validator(mode="after")
    def _resolve_date_bounds(self) -> "ActivityLogQuery":
        if self.from_param is not None:
            from_dt, _ = parse_activity_date_bound(self.from_param, is_end=False)
            self.from_ts = from_dt
        if self.to_param is not None:
            to_dt, is_excl = parse_activity_date_bound(self.to_param, is_end=True)
            self.to_ts = to_dt
            self.to_exclusive = is_excl

        if self.from_ts is not None and self.to_ts is not None:
            if self.to_exclusive:
                if self.from_ts >= self.to_ts:
                    raise ValueError("'from' cannot be after 'to'")
            elif self.from_ts > self.to_ts:
                raise ValueError("'from' cannot be after 'to'")
        return self


class AdminFilterOption(BaseModel):
    """Admin dropdown option (id + full_name only, never email or password_hash)."""

    model_config = ConfigDict(frozen=True)

    id: int
    full_name: str


class CompanyFilterOption(BaseModel):
    """Company dropdown option (id + name, untruncated across all companies)."""

    model_config = ConfigDict(frozen=True)

    id: int
    name: str


class ActivityFilterOptions(BaseModel):
    """Complete dropdown options returned alongside GET /api/v1/activity-log."""

    model_config = ConfigDict(frozen=True)

    admins: list[AdminFilterOption]
    companies: list[CompanyFilterOption]
    actions: list[str]


class ActivityLogItem(BaseModel):
    """Read-only activity log row returned by GET /api/v1/activity-log."""

    model_config = ConfigDict(frozen=True)

    id: int
    occurred_at: datetime
    admin_id: int | None
    admin_name: str | None
    action: str
    record_type: str
    record_id: str
    company_id: int | None
    company_name: str | None
    details: dict[str, Any]


class ActivityLogListResponse(BaseModel):
    """Paginated GET /api/v1/activity-log response with complete filter_options."""

    model_config = ConfigDict(frozen=True)

    items: list[ActivityLogItem]
    total: int
    page: int
    page_size: int
    filter_options: ActivityFilterOptions
