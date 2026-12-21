"""In-memory tables for the ``InMemory*Repository`` classes (no PostgreSQL needed).

Each row class mirrors its SQLAlchemy model attribute for attribute, so the same
``*Record.model_validate(row)`` calls the PostgreSQL repositories use work here too.
Ids come from per-table counters, like ``BIGSERIAL``; ``created_at`` and
``updated_at`` are stamped by the repositories, like ``DEFAULT now()``.
"""

import copy
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Any
from uuid import UUID


@dataclass
class AdminUserRow:
    id: int
    full_name: str
    email: str
    password_hash: str
    created_at: datetime
    updated_at: datetime
    is_active: bool = True
    password_changed_at: datetime | None = None


@dataclass
class SignInAttemptRow:
    email: str
    updated_at: datetime
    failed_count: int = 0
    locked_until: datetime | None = None


@dataclass
class RevokedTokenRow:
    jti: UUID
    expires_at: datetime


@dataclass
class ActivityLogRow:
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


@dataclass
class CompanyRow:
    id: int
    name: str
    contract_signed_on: date
    contract_starts_on: date
    contact_name: str
    contact_phone: str
    contact_email: str
    contact_address: str
    created_at: datetime
    updated_at: datetime
    is_active: bool = True
    version: int = 1


@dataclass
class StoredFileRow:
    id: UUID
    original_name: str
    content_type: str
    size_bytes: int
    uploaded_by: int
    uploaded_at: datetime


@dataclass
class ContractRow:
    id: int
    company_id: int
    number: str
    contractor_name: str
    signed_on: date
    starts_on: date
    ends_on: date | None
    pdf_file_id: UUID
    created_at: datetime
    updated_at: datetime
    version: int = 1


@dataclass
class PurchaseRow:
    id: int
    purchased_on: date
    model: str
    quantity: int
    bought_by: str
    received_by: str
    supplier: str | None
    total_cost: Decimal | None
    receipt_file_id: UUID | None
    created_at: datetime
    updated_at: datetime
    currency: str = "EGP"
    version: int = 1


@dataclass
class DeviceRow:
    id: int
    code: str
    serial_number: str
    purchase_id: int
    created_at: datetime
    updated_at: datetime
    status: str = "in_stock"
    fault_on: date | None = None
    fault_note: str | None = None
    archived_at: datetime | None = None
    archived_by: int | None = None
    version: int = 1


@dataclass
class TruckRow:
    id: int
    company_id: int
    plate: str
    model: str | None
    note: str | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None
    archived_by: int | None = None
    version: int = 1


@dataclass
class DriverRow:
    id: int
    company_id: int
    full_name: str
    phone: str
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None
    archived_by: int | None = None
    version: int = 1


@dataclass
class InstallationRow:
    id: int
    company_id: int
    truck_id: int
    device_id: int
    installer_name: str
    installer_phone: str
    installed_on: date
    created_at: datetime
    updated_at: datetime
    end_reason: str | None = None
    removed_on: date | None = None
    removed_by_name: str | None = None
    removed_by_phone: str | None = None
    removed_at: datetime | None = None


@dataclass
class SubscriptionRow:
    id: int
    company_id: int
    installation_id: int
    starts_on: date
    created_at: datetime
    updated_at: datetime
    ends_on: date | None = None
    monthly_amount: Decimal | None = None
    currency: str = "EGP"


@dataclass
class AlertRow:
    id: int
    company_id: int
    installation_id: int
    fault_on: date
    fault_note: str
    created_at: datetime
    updated_at: datetime
    acknowledged_by: int | None = None
    acknowledged_at: datetime | None = None
    resolved_at: datetime | None = None


@dataclass
class ShipmentRow:
    id: int
    code: str
    company_id: int | None
    truck_id: int | None
    driver_id: int | None
    origin: str | None
    destination: str | None
    temp_min_c: Decimal | None
    temp_max_c: Decimal | None
    planned_start: datetime | None
    planned_end: datetime | None
    created_at: datetime
    updated_at: datetime
    status: str = "draft"
    actual_start: datetime | None = None
    actual_end: datetime | None = None
    cancel_reason: str | None = None
    cancelled_by: int | None = None
    cancelled_at: datetime | None = None
    version: int = 1


@dataclass
class TelemetryReadingRow:
    id: int
    device_id: int
    recorded_at: datetime
    latitude: Decimal
    longitude: Decimal
    temperature_c: Decimal
    device_status: str
    warning_note: str | None
    created_at: datetime


@dataclass
class LiveViewVisitRow:
    admin_id: int
    shipment_id: int
    session_jti: UUID
    last_called_at: datetime


_TABLES: tuple[str, ...] = (
    "admin_users",
    "sign_in_attempts",
    "revoked_tokens",
    "activity_log",
    "companies",
    "stored_files",
    "contracts",
    "purchases",
    "devices",
    "trucks",
    "drivers",
    "installations",
    "subscriptions",
    "alerts",
    "shipments",
    "telemetry_readings",
    "live_view_visits",
)  # not "sequences": like PostgreSQL, a rolled-back insert still uses up its id


@dataclass
class InMemoryStore:
    """All 17 tables as dicts keyed by primary key, plus id counters.

    ``lock`` serialises whole requests when the API runs with ``REPO_BACKEND=inmemory``
    (see ``app.services.container.open_services``); unit tests use one store per test.
    """

    admin_users: dict[int, AdminUserRow] = field(default_factory=dict)
    sign_in_attempts: dict[str, SignInAttemptRow] = field(default_factory=dict)
    revoked_tokens: dict[UUID, RevokedTokenRow] = field(default_factory=dict)
    activity_log: dict[int, ActivityLogRow] = field(default_factory=dict)
    companies: dict[int, CompanyRow] = field(default_factory=dict)
    stored_files: dict[UUID, StoredFileRow] = field(default_factory=dict)
    contracts: dict[int, ContractRow] = field(default_factory=dict)
    purchases: dict[int, PurchaseRow] = field(default_factory=dict)
    devices: dict[int, DeviceRow] = field(default_factory=dict)
    trucks: dict[int, TruckRow] = field(default_factory=dict)
    drivers: dict[int, DriverRow] = field(default_factory=dict)
    installations: dict[int, InstallationRow] = field(default_factory=dict)
    subscriptions: dict[int, SubscriptionRow] = field(default_factory=dict)
    alerts: dict[int, AlertRow] = field(default_factory=dict)
    shipments: dict[int, ShipmentRow] = field(default_factory=dict)
    telemetry_readings: dict[int, TelemetryReadingRow] = field(default_factory=dict)
    live_view_visits: dict[tuple[int, int, UUID], LiveViewVisitRow] = field(default_factory=dict)
    sequences: dict[str, int] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def next_id(self, table: str) -> int:
        """Return the next id for ``table`` (1, 2, 3 ... like a fresh ``BIGSERIAL``)."""
        value = self.sequences.get(table, 0) + 1
        self.sequences[table] = value
        return value

    def next_shipment_code(self) -> str:
        """Return ``S-101``, ``S-102`` ... like ``shipment_code_seq START WITH 101``."""
        value = self.sequences.get("shipment_code", 100) + 1
        self.sequences["shipment_code"] = value
        return f"S-{value}"

    def snapshot(self) -> dict[str, Any]:
        """Deep copy of every table, for ``InMemoryUnitOfWork.rollback``."""
        return {name: copy.deepcopy(getattr(self, name)) for name in _TABLES}

    def restore(self, snapshot: dict[str, Any]) -> None:
        """Put every table back as it was in ``snapshot``."""
        for name in _TABLES:
            setattr(self, name, copy.deepcopy(snapshot[name]))


class InMemoryUnitOfWork:
    """``UnitOfWork`` over an ``InMemoryStore``: rollback restores the last committed rows.

    Id counters are not rolled back, as PostgreSQL sequences are not.
    """

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store
        self._committed = store.snapshot()

    def commit(self) -> None:
        """Keep every change made since the last commit."""
        self._committed = self._store.snapshot()

    def rollback(self) -> None:
        """Undo every change made since the last commit."""
        self._store.restore(self._committed)


@lru_cache(maxsize=1)
def default_store() -> InMemoryStore:
    """The one process-wide store the API uses when ``REPO_BACKEND=inmemory``."""
    return InMemoryStore()
