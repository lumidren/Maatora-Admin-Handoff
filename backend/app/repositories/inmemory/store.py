"""In-memory state store backing all InMemory*Repository implementations."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from threading import RLock
from typing import Any
from uuid import UUID

from app.schemas.activity_schemas import ActivityLogRecord
from app.schemas.auth_schemas import AdminUserRecord, SignInAttemptRecord
from app.schemas.company_schemas import CompanyRecord, StoredFileRecord
from app.schemas.driver_schemas import DriverRecord
from app.schemas.installation_schemas import InstallationRecord
from app.schemas.live_schemas import LiveTelemetryPayload
from app.schemas.shipment_schemas import ShipmentStatus
from app.schemas.stock_schemas import DeviceStatus
from app.schemas.truck_schemas import TruckRecord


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
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass
class SubscriptionRow:
    id: int
    company_id: int
    installation_id: int
    device_id: int
    truck_id: int
    starts_on: date
    ends_on: date | None
    monthly_amount: Decimal | None
    currency: str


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
    currency: str
    receipt_file_id: UUID | None
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass
class DeviceRow:
    id: int
    purchase_id: int
    code: str
    serial_number: str
    status: DeviceStatus
    fault_on: date | None
    fault_note: str | None
    archived_at: datetime | None
    archived_by: int | None
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass
class AlertRow:
    id: int
    company_id: int
    installation_id: int
    device_id: int
    truck_id: int
    fault_on: date
    fault_note: str
    acknowledged_by: int | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass
class ShipmentRow:
    id: int
    code: str
    status: ShipmentStatus
    company_id: int | None
    truck_id: int | None
    driver_id: int | None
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
    cancelled_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass
class TelemetryRow:
    id: int
    device_id: int
    payload: LiveTelemetryPayload


@dataclass
class InMemoryStore:
    """Thread-safe in-RAM data store with auto-increment IDs and instant reset."""

    lock: RLock = field(default_factory=RLock)
    _seqs: dict[str, int] = field(default_factory=dict)

    admins: dict[int, AdminUserRecord] = field(default_factory=dict)
    sign_in_attempts: dict[str, SignInAttemptRecord] = field(default_factory=dict)
    revoked_tokens: dict[UUID, datetime] = field(default_factory=dict)
    activity_logs: list[ActivityLogRecord] = field(default_factory=list)
    stored_files: dict[UUID, StoredFileRecord] = field(default_factory=dict)
    companies: dict[int, CompanyRecord] = field(default_factory=dict)
    contracts: dict[int, ContractRow] = field(default_factory=dict)
    subscriptions: dict[int, SubscriptionRow] = field(default_factory=dict)
    trucks: dict[int, TruckRecord] = field(default_factory=dict)
    drivers: dict[int, DriverRecord] = field(default_factory=dict)
    purchases: dict[int, PurchaseRow] = field(default_factory=dict)
    devices: dict[int, DeviceRow] = field(default_factory=dict)
    installations: dict[int, InstallationRecord] = field(default_factory=dict)
    alerts: dict[int, AlertRow] = field(default_factory=dict)
    shipments: dict[int, ShipmentRow] = field(default_factory=dict)
    telemetry: list[TelemetryRow] = field(default_factory=list)

    def next_id(self, table: str, *, start: int = 1) -> int:
        with self.lock:
            current = self._seqs.get(table, start - 1) + 1
            self._seqs[table] = current
            return current

    def reset(self) -> None:
        with self.lock:
            self._seqs.clear()
            self.admins.clear()
            self.sign_in_attempts.clear()
            self.revoked_tokens.clear()
            self.activity_logs.clear()
            self.stored_files.clear()
            self.companies.clear()
            self.contracts.clear()
            self.subscriptions.clear()
            self.trucks.clear()
            self.drivers.clear()
            self.purchases.clear()
            self.devices.clear()
            self.installations.clear()
            self.alerts.clear()
            self.shipments.clear()
            self.telemetry.clear()

    def snapshot_counts(self) -> dict[str, Any]:
        with self.lock:
            return {
                "admins": len(self.admins),
                "companies": len(self.companies),
                "trucks": len(self.trucks),
                "drivers": len(self.drivers),
                "purchases": len(self.purchases),
                "devices": len(self.devices),
                "installations": len(self.installations),
                "alerts": len(self.alerts),
                "shipments": len(self.shipments),
                "activity_logs": len(self.activity_logs),
                "telemetry": len(self.telemetry),
            }
