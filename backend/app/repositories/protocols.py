"""Repository Protocol interfaces for Dependency Injection (in-memory & Postgres)."""

from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from app.schemas.activity_schemas import (
    ActivityEntryCreate,
    ActivityFilterOptions,
    ActivityLogQuery,
    ActivityLogRecord,
)
from app.schemas.activity_stats_schemas import ActivityStatsResponse
from app.schemas.alert_schemas import AlertRecord, AlertStatusFilter
from app.schemas.auth_schemas import AdminUserRecord, SignInAttemptRecord
from app.schemas.company_schemas import (
    CompanyRecord,
    ContractWithFileRecord,
    StoredFileRecord,
    SubscriptionResponse,
)
from app.schemas.driver_schemas import DriverRecord
from app.schemas.installation_schemas import (
    CompanyDeviceInstallationRecord,
    InstallationEndReason,
    InstallationRecord,
)
from app.schemas.live_schemas import (
    ActiveInstalledDeviceRecord,
    ActiveTelemetryTarget,
    LiveTelemetryPayload,
    TelemetryReadingCreate,
)
from app.schemas.shipment_schemas import (
    OpenShipmentSummary,
    ShipmentRecord,
    ShipmentStatus,
    ShipmentStatusFilter,
)
from app.schemas.stock_schemas import DeviceRecord, DeviceStatus, PurchaseRecord
from app.schemas.truck_schemas import TruckRecord


@runtime_checkable
class AdminRepository(Protocol):
    """Persistence contract for admin users, sign-in lockouts, and revoked JWTs."""

    def get_by_id(self, admin_id: int) -> AdminUserRecord | None: ...
    def get_by_email(self, email: str) -> AdminUserRecord | None: ...
    def list_all(self) -> list[AdminUserRecord]: ...
    def create_admin(
        self, *, full_name: str, email: str, password_hash: str
    ) -> AdminUserRecord: ...
    def set_password(
        self, *, admin_id: int, password_hash: str, changed_at: datetime
    ) -> AdminUserRecord: ...
    def deactivate_admin(self, *, admin_id: int, updated_at: datetime) -> AdminUserRecord: ...

    # Sign-in attempts / lockout
    def get_sign_in_attempt(self, email: str) -> SignInAttemptRecord | None: ...
    def record_failed_attempt(
        self, *, email: str, failed_count: int, locked_until: datetime | None, now: datetime
    ) -> SignInAttemptRecord: ...
    def reset_sign_in_attempts(self, email: str) -> None: ...

    # Revoked tokens (logout)
    def revoke_token(self, *, jti: UUID, expires_at: datetime) -> None: ...
    def is_token_revoked(self, jti: UUID) -> bool: ...
    def prune_revoked_tokens(self, *, before: datetime) -> int: ...


@runtime_checkable
class ActivityRepository(Protocol):
    """Persistence contract for the append-only hash-chained activity_log."""

    def append_chained(
        self,
        *,
        entry: ActivityEntryCreate,
        occurred_at: datetime,
        genesis_hash: str,
        compute_hash: Callable[[str], str],
    ) -> ActivityLogRecord: ...
    def list_all_ordered(self) -> list[ActivityLogRecord]: ...
    def query(
        self,
        query: ActivityLogQuery,
    ) -> tuple[list[ActivityLogRecord], int, ActivityFilterOptions]: ...


@runtime_checkable
class CompanyRepository(Protocol):
    """Persistence contract for companies, contracts, stored files, and subscriptions."""

    def create_company(
        self,
        *,
        name: str,
        contract_signed_on: date,
        contract_starts_on: date,
        contact_name: str,
        contact_phone: str,
        contact_email: str,
        contact_address: str,
        is_active: bool,
        now: datetime,
    ) -> CompanyRecord: ...
    def get_by_id(self, company_id: int) -> CompanyRecord | None: ...
    def list_companies(
        self,
        *,
        search: str | None,
        status: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[CompanyRecord], int]: ...
    def update_company(
        self,
        *,
        company_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> CompanyRecord: ...
    def get_summary_counts(
        self, company_ids: Sequence[int]
    ) -> dict[int, tuple[int, int, int, int]]: ...

    # Stored files
    def save_stored_file(
        self,
        *,
        file_id: UUID,
        original_name: str,
        content_type: str,
        size_bytes: int,
        uploaded_by: int,
        uploaded_at: datetime,
    ) -> StoredFileRecord: ...
    def get_stored_file(self, file_id: UUID) -> StoredFileRecord | None: ...
    def delete_stored_file(self, file_id: UUID) -> None: ...

    # Contracts
    def create_contract(
        self,
        *,
        company_id: int,
        number: str,
        contractor_name: str,
        signed_on: date,
        starts_on: date,
        ends_on: date | None,
        pdf_file_id: UUID,
        now: datetime,
    ) -> ContractWithFileRecord: ...
    def list_contracts(self, company_id: int) -> list[ContractWithFileRecord]: ...
    def get_contract(
        self, *, company_id: int, contract_id: int
    ) -> ContractWithFileRecord | None: ...
    def update_contract(
        self,
        *,
        company_id: int,
        contract_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> ContractWithFileRecord: ...

    # Read-only subscriptions
    def list_subscriptions(self, company_id: int) -> list[SubscriptionResponse]: ...


@runtime_checkable
class TruckRepository(Protocol):
    """Persistence contract for company trucks."""

    def create_truck(
        self,
        *,
        company_id: int,
        plate: str,
        model: str | None,
        note: str | None,
        now: datetime,
    ) -> TruckRecord: ...
    def get_by_id(self, *, company_id: int, truck_id: int) -> TruckRecord | None: ...
    def get_by_id_any_company(self, truck_id: int) -> TruckRecord | None: ...
    def list_trucks(
        self,
        *,
        company_id: int,
        search: str | None,
        include_archived: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[TruckRecord], int]: ...
    def update_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> TruckRecord: ...
    def archive_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        admin_id: int,
        now: datetime,
    ) -> TruckRecord: ...
    def restore_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        now: datetime,
    ) -> TruckRecord: ...
    def purge_archived_before(self, *, cutoff: datetime) -> list[TruckRecord]: ...


@runtime_checkable
class DriverRepository(Protocol):
    """Persistence contract for company drivers."""

    def create_driver(
        self,
        *,
        company_id: int,
        full_name: str,
        phone: str,
        now: datetime,
    ) -> DriverRecord: ...
    def get_by_id(self, *, company_id: int, driver_id: int) -> DriverRecord | None: ...
    def list_drivers(
        self,
        *,
        company_id: int,
        search: str | None,
        include_archived: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[DriverRecord], int]: ...
    def update_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DriverRecord: ...
    def archive_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        admin_id: int,
        now: datetime,
    ) -> DriverRecord: ...
    def restore_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        now: datetime,
    ) -> DriverRecord: ...
    def purge_archived_before(self, *, cutoff: datetime) -> list[DriverRecord]: ...


@runtime_checkable
class StockRepository(Protocol):
    """Persistence contract for device purchases and device stock."""

    def create_purchase(
        self,
        *,
        purchased_on: date,
        model: str,
        quantity: int,
        bought_by: str,
        received_by: str,
        supplier: str | None,
        total_cost: Decimal | None,
        receipt_file_id: UUID | None,
        now: datetime,
    ) -> PurchaseRecord: ...
    def get_purchase(self, purchase_id: int) -> PurchaseRecord | None: ...
    def list_purchases(
        self,
        *,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[PurchaseRecord], int]: ...
    def update_purchase(
        self,
        *,
        purchase_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> PurchaseRecord: ...

    def create_device(
        self,
        *,
        purchase_id: int,
        code: str,
        serial_number: str,
        now: datetime,
    ) -> DeviceRecord: ...
    def get_device(self, device_id: int) -> DeviceRecord | None: ...
    def list_devices(
        self,
        *,
        status: DeviceStatus | None,
        include_archived: bool,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[DeviceRecord], int]: ...
    def update_device(
        self,
        *,
        device_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DeviceRecord: ...
    def set_device_status(
        self,
        *,
        device_id: int,
        status: DeviceStatus,
        fault_on: date | None,
        fault_note: str | None,
        archived_at: datetime | None,
        archived_by: int | None,
        now: datetime,
    ) -> DeviceRecord: ...


@runtime_checkable
class InstallationRepository(Protocol):
    """Persistence contract for device installations and auto-subscriptions."""

    def create_installation(
        self,
        *,
        company_id: int,
        truck_id: int,
        device_id: int,
        installer_name: str,
        installer_phone: str,
        installed_on: date,
        now: datetime,
    ) -> InstallationRecord: ...
    def get_active_by_device(self, device_id: int) -> InstallationRecord | None: ...
    def get_active_by_truck(self, truck_id: int) -> InstallationRecord | None: ...
    def get_active_installed_device_for_truck(
        self, truck_id: int
    ) -> ActiveInstalledDeviceRecord | None: ...
    def list_company_installations(
        self,
        *,
        company_id: int,
        active_only: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[CompanyDeviceInstallationRecord], int]: ...
    def end_installation(
        self,
        *,
        installation_id: int,
        end_reason: InstallationEndReason,
        removed_on: date,
        removed_by_name: str,
        removed_by_phone: str,
        now: datetime,
    ) -> InstallationRecord: ...
    def earliest_install_date_for_purchase(self, purchase_id: int) -> date | None: ...


@runtime_checkable
class AlertRepository(Protocol):
    """Persistence contract for company device fault alerts (P014)."""

    def create_alert(
        self,
        *,
        company_id: int,
        installation_id: int,
        device_id: int,
        truck_id: int,
        fault_on: date,
        fault_note: str,
        now: datetime,
    ) -> AlertRecord: ...
    def get_by_id(self, alert_id: int) -> AlertRecord | None: ...
    def list_company_alerts(
        self,
        *,
        company_id: int,
        status: AlertStatusFilter,
        page: int,
        page_size: int,
    ) -> tuple[list[AlertRecord], int]: ...
    def acknowledge_alert(
        self,
        *,
        alert_id: int,
        admin_id: int,
        now: datetime,
    ) -> AlertRecord: ...
    def resolve_open_alerts_for_device(self, *, device_id: int, now: datetime) -> int: ...


@runtime_checkable
class ShipmentRepository(Protocol):
    """Persistence contract for shipments (P008)."""

    def create_shipment(
        self,
        *,
        status: ShipmentStatus,
        company_id: int | None,
        truck_id: int | None,
        driver_id: int | None,
        origin: str | None,
        destination: str | None,
        temp_min_c: Decimal | None,
        temp_max_c: Decimal | None,
        planned_start: datetime | None,
        planned_end: datetime | None,
        now: datetime,
    ) -> ShipmentRecord: ...
    def get_by_id(self, shipment_id: int) -> ShipmentRecord | None: ...
    def list_shipments(
        self,
        *,
        company_id: int | None,
        status: ShipmentStatusFilter,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[ShipmentRecord], int]: ...
    def update_shipment(
        self,
        *,
        shipment_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> ShipmentRecord: ...
    def find_open_shipment_for_truck(
        self, truck_id: int, *, exclude_shipment_id: int | None = None
    ) -> OpenShipmentSummary | None: ...
    def find_open_shipment_for_driver(
        self, driver_id: int, *, exclude_shipment_id: int | None = None
    ) -> OpenShipmentSummary | None: ...
    def list_active_telemetry_targets(self) -> list[ActiveTelemetryTarget]: ...


@runtime_checkable
class TelemetryRepository(Protocol):
    """Persistence contract for telemetry readings and 7-day company activity stats."""

    def add_reading(self, payload: TelemetryReadingCreate) -> LiveTelemetryPayload: ...
    def get_latest_reading(
        self, device_id: int, *, since: datetime | None = None
    ) -> LiveTelemetryPayload | None: ...
    def compute_company_7day_stats(
        self,
        *,
        company_id: int,
        now: datetime,
        offline_minutes: int,
    ) -> ActivityStatsResponse: ...
