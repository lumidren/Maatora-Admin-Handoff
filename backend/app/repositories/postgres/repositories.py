"""PostgreSQL implementations of all 10 Maatora Repository Protocols.

Each class accepts a SQLAlchemy ``Session`` via constructor Dependency Injection
and matches the exact ``Protocol`` contracts in ``app.repositories.protocols``.
Methods raise ``NotImplementedError`` until the final PostgreSQL schema is
merged into ``engineering/database.md`` and Alembic migrations are added.
"""

from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, NoReturn
from uuid import UUID

from sqlalchemy.orm import Session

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

_PENDING_SCHEMA_MSG = (
    "PostgreSQL repository awaiting finalized schema in engineering/database.md; "
    "use REPO_BACKEND=inmemory until migrations are added."
)


def _pending() -> NoReturn:
    raise NotImplementedError(_PENDING_SCHEMA_MSG)


class _PostgresBaseRepository:
    def __init__(self, session: Session) -> None:
        self._session = session


class PostgresAdminRepository(_PostgresBaseRepository):
    def get_by_id(self, admin_id: int) -> AdminUserRecord | None:
        _pending()

    def get_by_email(self, email: str) -> AdminUserRecord | None:
        _pending()

    def list_all(self) -> list[AdminUserRecord]:
        _pending()

    def create_admin(self, *, full_name: str, email: str, password_hash: str) -> AdminUserRecord:
        _pending()

    def set_password(
        self, *, admin_id: int, password_hash: str, changed_at: datetime
    ) -> AdminUserRecord:
        _pending()

    def deactivate_admin(self, *, admin_id: int, updated_at: datetime) -> AdminUserRecord:
        _pending()

    def get_sign_in_attempt(self, email: str) -> SignInAttemptRecord | None:
        _pending()

    def record_failed_attempt(
        self, *, email: str, failed_count: int, locked_until: datetime | None, now: datetime
    ) -> SignInAttemptRecord:
        _pending()

    def reset_sign_in_attempts(self, email: str) -> None:
        _pending()

    def revoke_token(self, *, jti: UUID, expires_at: datetime) -> None:
        _pending()

    def is_token_revoked(self, jti: UUID) -> bool:
        _pending()

    def prune_revoked_tokens(self, *, before: datetime) -> int:
        _pending()


class PostgresActivityRepository(_PostgresBaseRepository):
    def append_chained(
        self,
        *,
        entry: ActivityEntryCreate,
        occurred_at: datetime,
        genesis_hash: str,
        compute_hash: Callable[[str], str],
    ) -> ActivityLogRecord:
        _pending()

    def list_all_ordered(self) -> list[ActivityLogRecord]:
        _pending()

    def query(
        self,
        query: ActivityLogQuery,
    ) -> tuple[list[ActivityLogRecord], int, ActivityFilterOptions]:
        _pending()


class PostgresCompanyRepository(_PostgresBaseRepository):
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
    ) -> CompanyRecord:
        _pending()

    def get_by_id(self, company_id: int) -> CompanyRecord | None:
        _pending()

    def list_companies(
        self,
        *,
        search: str | None,
        status: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[CompanyRecord], int]:
        _pending()

    def update_company(
        self,
        *,
        company_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> CompanyRecord:
        _pending()

    def get_summary_counts(
        self, company_ids: Sequence[int]
    ) -> dict[int, tuple[int, int, int, int]]:
        _pending()

    def save_stored_file(
        self,
        *,
        file_id: UUID,
        original_name: str,
        content_type: str,
        size_bytes: int,
        uploaded_by: int,
        uploaded_at: datetime,
    ) -> StoredFileRecord:
        _pending()

    def get_stored_file(self, file_id: UUID) -> StoredFileRecord | None:
        _pending()

    def delete_stored_file(self, file_id: UUID) -> None:
        _pending()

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
    ) -> ContractWithFileRecord:
        _pending()

    def list_contracts(self, company_id: int) -> list[ContractWithFileRecord]:
        _pending()

    def get_contract(self, *, company_id: int, contract_id: int) -> ContractWithFileRecord | None:
        _pending()

    def update_contract(
        self,
        *,
        company_id: int,
        contract_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> ContractWithFileRecord:
        _pending()

    def list_subscriptions(self, company_id: int) -> list[SubscriptionResponse]:
        _pending()


class PostgresTruckRepository(_PostgresBaseRepository):
    def create_truck(
        self,
        *,
        company_id: int,
        plate: str,
        model: str | None,
        note: str | None,
        now: datetime,
    ) -> TruckRecord:
        _pending()

    def get_by_id(self, *, company_id: int, truck_id: int) -> TruckRecord | None:
        _pending()

    def get_by_id_any_company(self, truck_id: int) -> TruckRecord | None:
        _pending()

    def list_trucks(
        self,
        *,
        company_id: int,
        search: str | None,
        include_archived: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[TruckRecord], int]:
        _pending()

    def update_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> TruckRecord:
        _pending()

    def archive_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        admin_id: int,
        now: datetime,
    ) -> TruckRecord:
        _pending()

    def restore_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        now: datetime,
    ) -> TruckRecord:
        _pending()

    def purge_archived_before(self, *, cutoff: datetime) -> list[TruckRecord]:
        _pending()


class PostgresDriverRepository(_PostgresBaseRepository):
    def create_driver(
        self,
        *,
        company_id: int,
        full_name: str,
        phone: str,
        now: datetime,
    ) -> DriverRecord:
        _pending()

    def get_by_id(self, *, company_id: int, driver_id: int) -> DriverRecord | None:
        _pending()

    def list_drivers(
        self,
        *,
        company_id: int,
        search: str | None,
        include_archived: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[DriverRecord], int]:
        _pending()

    def update_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DriverRecord:
        _pending()

    def archive_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        admin_id: int,
        now: datetime,
    ) -> DriverRecord:
        _pending()

    def restore_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        now: datetime,
    ) -> DriverRecord:
        _pending()

    def purge_archived_before(self, *, cutoff: datetime) -> list[DriverRecord]:
        _pending()


class PostgresStockRepository(_PostgresBaseRepository):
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
    ) -> PurchaseRecord:
        _pending()

    def get_purchase(self, purchase_id: int) -> PurchaseRecord | None:
        _pending()

    def list_purchases(
        self,
        *,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[PurchaseRecord], int]:
        _pending()

    def update_purchase(
        self,
        *,
        purchase_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> PurchaseRecord:
        _pending()

    def create_device(
        self,
        *,
        purchase_id: int,
        code: str,
        serial_number: str,
        now: datetime,
    ) -> DeviceRecord:
        _pending()

    def get_device(self, device_id: int) -> DeviceRecord | None:
        _pending()

    def list_devices(
        self,
        *,
        status: DeviceStatus | None,
        include_archived: bool,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[DeviceRecord], int]:
        _pending()

    def update_device(
        self,
        *,
        device_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DeviceRecord:
        _pending()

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
    ) -> DeviceRecord:
        _pending()


class PostgresInstallationRepository(_PostgresBaseRepository):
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
    ) -> InstallationRecord:
        _pending()

    def get_active_by_device(self, device_id: int) -> InstallationRecord | None:
        _pending()

    def get_active_by_truck(self, truck_id: int) -> InstallationRecord | None:
        _pending()

    def get_active_installed_device_for_truck(
        self, truck_id: int
    ) -> ActiveInstalledDeviceRecord | None:
        _pending()

    def list_company_installations(
        self,
        *,
        company_id: int,
        active_only: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[CompanyDeviceInstallationRecord], int]:
        _pending()

    def end_installation(
        self,
        *,
        installation_id: int,
        end_reason: InstallationEndReason,
        removed_on: date,
        removed_by_name: str,
        removed_by_phone: str,
        now: datetime,
    ) -> InstallationRecord:
        _pending()

    def earliest_install_date_for_purchase(self, purchase_id: int) -> date | None:
        _pending()


class PostgresAlertRepository(_PostgresBaseRepository):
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
    ) -> AlertRecord:
        _pending()

    def get_by_id(self, alert_id: int) -> AlertRecord | None:
        _pending()

    def list_company_alerts(
        self,
        *,
        company_id: int,
        status: AlertStatusFilter,
        page: int,
        page_size: int,
    ) -> tuple[list[AlertRecord], int]:
        _pending()

    def acknowledge_alert(
        self,
        *,
        alert_id: int,
        admin_id: int,
        now: datetime,
    ) -> AlertRecord:
        _pending()

    def resolve_open_alerts_for_device(self, *, device_id: int, now: datetime) -> int:
        _pending()


class PostgresShipmentRepository(_PostgresBaseRepository):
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
    ) -> ShipmentRecord:
        _pending()

    def get_by_id(self, shipment_id: int) -> ShipmentRecord | None:
        _pending()

    def list_shipments(
        self,
        *,
        company_id: int | None,
        status: ShipmentStatusFilter,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[ShipmentRecord], int]:
        _pending()

    def update_shipment(
        self,
        *,
        shipment_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> ShipmentRecord:
        _pending()

    def find_open_shipment_for_truck(
        self, truck_id: int, *, exclude_shipment_id: int | None = None
    ) -> OpenShipmentSummary | None:
        _pending()

    def find_open_shipment_for_driver(
        self, driver_id: int, *, exclude_shipment_id: int | None = None
    ) -> OpenShipmentSummary | None:
        _pending()

    def list_active_telemetry_targets(self) -> list[ActiveTelemetryTarget]:
        _pending()


class PostgresTelemetryRepository(_PostgresBaseRepository):
    def add_reading(self, payload: TelemetryReadingCreate) -> LiveTelemetryPayload:
        _pending()

    def get_latest_reading(
        self, device_id: int, *, since: datetime | None = None
    ) -> LiveTelemetryPayload | None:
        _pending()

    def compute_company_7day_stats(
        self,
        *,
        company_id: int,
        now: datetime,
        offline_minutes: int,
    ) -> ActivityStatsResponse:
        _pending()
