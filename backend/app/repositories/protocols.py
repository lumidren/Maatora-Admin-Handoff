"""Repository contracts shared by the PostgreSQL and in-memory implementations.

Services depend only on these ``Protocol``s (constructor injection through
``app.services.container``). ``Postgres*Repository`` classes in
``app.repositories.postgres`` run the real SQL; ``InMemory*Repository`` classes in
``app.repositories.inmemory`` keep the same behaviour in RAM for fast unit tests.
"""

from collections.abc import Iterator, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import UUID

from app.schemas.activity_schemas import (
    ActivityFilterOptions,
    ActivityLogItem,
    ActivityLogRecord,
    CleanupRemoval,
)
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
class UnitOfWork(Protocol):
    """Transaction boundary: services commit or roll back through this, never a Session."""

    def commit(self) -> None:
        """Make every write since the last commit durable."""

    def rollback(self) -> None:
        """Discard every write since the last commit."""


@runtime_checkable
class AdminRepository(Protocol):
    """Storage contract for admins, sign-in attempts and revoked tokens."""

    def get_admin_by_email(self, email: str) -> AdminUserRecord | None:
        """Lookup an admin account by normalized lowercase email."""

    def get_admin_by_id(self, admin_id: int) -> AdminUserRecord | None:
        """Lookup an admin account by primary key ID."""

    def create_admin(self, *, full_name: str, email: str, password_hash: str) -> AdminUserRecord:
        """Insert a new active admin account via ``session.flush()`` (never commits)."""

    def deactivate_admin(self, *, admin_id: int, now: datetime) -> AdminUserRecord:
        """Mark an admin inactive and update ``updated_at`` via ``session.flush()``."""

    def update_admin_password(
        self, *, admin_id: int, password_hash: str, now: datetime
    ) -> AdminUserRecord:
        """Replace an admin's password hash and stamp ``password_changed_at`` + ``updated_at``."""

    def lock_sign_in_attempt(self, *, email: str, now: datetime) -> SignInAttemptRecord:
        """Atomically ensure a ``sign_in_attempts`` row exists and hold a row lock on it."""

    def update_sign_in_attempt(
        self, *, email: str, failed_count: int, locked_until: datetime | None, now: datetime
    ) -> SignInAttemptRecord:
        """Update the locked ``sign_in_attempts`` row via ``session.flush()``."""

    def prune_stale_sign_in_attempts(self, now: datetime) -> int:
        """Delete unlocked ``sign_in_attempts`` rows untouched for more than 1 day."""

    def revoke_token(self, *, jti: UUID, expires_at: datetime) -> None:
        """Record a signed-out JWT ``jti`` until its 12-hour hard cap."""

    def is_token_revoked(self, *, jti: UUID) -> bool:
        """Return True if ``jti`` is present in ``revoked_tokens``."""

    def prune_expired_revoked_tokens(self, *, now: datetime) -> int:
        """Delete ``revoked_tokens`` rows whose 12-hour hard cap has already passed."""


@runtime_checkable
class ActivityRepository(Protocol):
    """Storage contract for the append-only, hash-chained activity log."""

    def acquire_activity_log_lock(self) -> None:
        """Acquire the transaction-scoped PostgreSQL advisory lock for activity_log hash
        chaining."""

    def get_latest_hash(self) -> str:
        """Return the latest committed/flushed activity_log hash, or the 64-zero genesis hash."""

    def insert_entry(
        self,
        *,
        occurred_at: datetime,
        admin_id: int | None,
        action: str,
        record_type: str,
        record_id: str,
        company_id: int | None,
        details: dict[str, Any],
        prev_hash: str,
        entry_hash: str,
    ) -> ActivityLogRecord:
        """Insert one activity_log row via ``session.flush()`` (never commits)."""

    def iter_entries_ordered(self, *, batch_size: int = 500) -> Iterator[ActivityLogRecord]:
        """Stream all activity_log rows in ``id ASC`` order using keyset pagination."""

    def list_activity_log(
        self,
        *,
        admin_id: int | None = None,
        action: str | None = None,
        company_id: int | None = None,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        to_exclusive: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[ActivityLogItem], int]:
        """Read-only newest-first paginated activity_log query left-joining admin and
        company names."""

    def get_filter_options(self) -> ActivityFilterOptions:
        """Return complete dropdown options for admins, companies, and distinct actions."""


@runtime_checkable
class ActivityStatsRepository(Protocol):
    """Storage contract for the 7-day company activity counters."""

    def count_shipments_by_cairo_day_and_status(
        self, *, company_id: int, window_start_utc: datetime, window_end_utc: datetime
    ) -> list[tuple[date, str, int]]:
        """Count a company's shipments with ``planned_start`` in the 7-day Cairo window."""

    def count_readings_out_of_limits(
        self,
        *,
        company_id: int,
        window_start_utc: datetime,
        window_end_utc: datetime,
        now: datetime,
    ) -> int:
        """Count in-window telemetry readings outside the truck's active shipment temperature
        limits."""

    def count_trucks_with_data(
        self, *, company_id: int, window_start_utc: datetime, window_end_utc: datetime
    ) -> int:
        """Count distinct company trucks with >= 1 reading during their installation interval."""

    def count_devices_online_offline(
        self, *, company_id: int, online_since_utc: datetime
    ) -> tuple[int, int]:
        """Return ``(online_count, offline_count)`` for the company's currently installed
        devices."""


@runtime_checkable
class CleanupRepository(Protocol):
    """Storage contract for the cleanup advisory lock."""

    def try_acquire_cleanup_lock(self) -> bool:
        """Try to acquire the transaction-scoped cleanup advisory lock without blocking."""


@runtime_checkable
class CompanyRepository(Protocol):
    """Storage contract for companies, contracts and stored files."""

    def list_companies(
        self,
        *,
        search: str | None = None,
        status: Literal["all", "active", "inactive"] = "all",
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[CompanyRecord], int]:
        """List companies sorted Active-first then A-Z with EXISTS contractor search (no
        duplicates)."""

    def count_active_trucks_by_company_ids(self, company_ids: Sequence[int]) -> dict[int, int]:
        """Return active (non-archived) truck counts per company ID (P003 rule 2)."""

    def count_active_drivers_by_company_ids(self, company_ids: Sequence[int]) -> dict[int, int]:
        """Return active (non-archived) driver counts per company ID (P003 rule 2)."""

    def count_active_devices_by_company_ids(self, company_ids: Sequence[int]) -> dict[int, int]:
        """Return active installed device counts per company ID (P003 rule 2)."""

    def count_active_shipments_by_company_ids(self, company_ids: Sequence[int]) -> dict[int, int]:
        """Return open (Planned + In Progress) shipment counts per company ID (P003 rule 2)."""

    def get_company_by_id(self, company_id: int) -> CompanyRecord | None:
        """Lookup one company by ID."""

    def lock_company_for_share(self, company_id: int) -> CompanyRecord | None:
        """Acquire ``FOR SHARE`` on a company row (prevents deactivation TOCTOU during booking)."""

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
    ) -> CompanyRecord:
        """Insert a company via ``session.flush()`` (maps duplicate name to ALREADY_EXISTS)."""

    def update_company(
        self, *, company_id: int, expected_version: int, updates: dict[str, Any], now: datetime
    ) -> CompanyRecord:
        """Update a company with optimistic ``version`` locking and explicit ``updated_at``."""

    def create_stored_file(
        self,
        *,
        file_id: UUID,
        original_name: str,
        content_type: str,
        size_bytes: int,
        uploaded_by: int,
    ) -> StoredFileRecord:
        """Insert uploaded PDF metadata into ``stored_files`` via ``session.flush()``."""

    def get_stored_file_by_id(self, file_id: UUID) -> StoredFileRecord | None:
        """Lookup one stored_files row by UUID."""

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
        pdf_original_name: str,
        pdf_size_bytes: int,
    ) -> ContractWithFileRecord:
        """Insert a contract via ``session.flush()`` (maps duplicate number to ALREADY_EXISTS)."""

    def list_contracts(
        self, *, company_id: int, page: int = 1, page_size: int = 25
    ) -> tuple[list[ContractWithFileRecord], int]:
        """List one company's contracts newest-first (``signed_on DESC, id DESC``)."""

    def get_contract_for_company(
        self, *, company_id: int, contract_id: int
    ) -> tuple[ContractWithFileRecord, StoredFileRecord] | None:
        """Fetch a contract + stored PDF metadata strictly scoped to ``company_id``."""

    def lock_contract_for_update(
        self, *, company_id: int, contract_id: int
    ) -> ContractWithFileRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a contract strictly scoped to ``company_id``."""

    def update_contract_with_version(
        self,
        *,
        company_id: int,
        contract_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> ContractWithFileRecord:
        """Update a contract with optimistic ``version`` locking and explicit ``updated_at``."""


@runtime_checkable
class SubscriptionRepository(Protocol):
    """Storage contract for company subscriptions."""

    def create_subscription(self, *, company_id: int, installation_id: int, starts_on: date) -> int:
        """Create a 1:1 monthly subscription linked to ``(company_id, installation_id)``."""

    def close_subscription_by_installation(
        self, *, installation_id: int, ends_on: date, now: datetime
    ) -> None:
        """End the active subscription for ``installation_id`` on ``ends_on``."""

    def list_company_subscriptions(
        self, *, company_id: int, page: int = 1, page_size: int = 25
    ) -> tuple[list[SubscriptionResponse], int]:
        """List read-only subscriptions for ``company_id``: active first, then newest."""


@runtime_checkable
class TruckRepository(Protocol):
    """Storage contract for company trucks."""

    def list_trucks(
        self,
        *,
        company_id: int,
        search: str | None = None,
        show_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[TruckRecord], int]:
        """List trucks strictly scoped to ``company_id``, ordered deterministically by plate."""

    def get_truck_for_company(self, *, company_id: int, truck_id: int) -> TruckRecord | None:
        """Lookup one truck strictly scoped to ``company_id``."""

    def lock_truck_for_share(self, *, company_id: int, truck_id: int) -> TruckRecord | None:
        """Acquire ``FOR SHARE`` on a truck scoped to ``company_id`` (prevents archive TOCTOU)."""

    def lock_truck_for_update(self, *, company_id: int, truck_id: int) -> TruckRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a truck strictly scoped to ``company_id``."""

    def lock_truck_by_id_for_update(self, truck_id: int) -> TruckRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a truck by ID (deterministic truck->device lock)."""

    def create_truck(
        self, *, company_id: int, plate: str, model: str | None, note: str | None
    ) -> TruckRecord:
        """Insert a truck via ``session.flush()`` (maps duplicate active plate to
        ALREADY_EXISTS)."""

    def update_truck_with_version(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> TruckRecord:
        """Update an active truck with optimistic ``version`` locking and explicit
        ``updated_at``."""

    def archive_truck(
        self, *, company_id: int, truck_id: int, admin_id: int, now: datetime
    ) -> TruckRecord:
        """Soft-delete (archive) a truck, bumping ``version`` and ``updated_at``."""

    def restore_truck(self, *, company_id: int, truck_id: int, now: datetime) -> TruckRecord:
        """Restore an archived truck, bumping ``version`` and ``updated_at``."""

    def purge_archived_trucks(self, cutoff: datetime) -> list[CleanupRemoval]:
        """Hard-delete unused trucks archived before ``cutoff`` (tdrs/T009, tasks/T005,
        T007, T012)."""


@runtime_checkable
class DriverRepository(Protocol):
    """Storage contract for company drivers."""

    def list_drivers(
        self,
        *,
        company_id: int,
        search: str | None = None,
        show_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[DriverRecord], int]:
        """List drivers strictly scoped to ``company_id``, ordered A-Z by ``lower(full_name)``."""

    def get_driver_for_company(self, *, company_id: int, driver_id: int) -> DriverRecord | None:
        """Lookup one driver strictly scoped to ``company_id``."""

    def lock_driver_for_share(self, *, company_id: int, driver_id: int) -> DriverRecord | None:
        """Acquire ``FOR SHARE`` on a driver scoped to ``company_id`` (prevents archive TOCTOU)."""

    def lock_driver_for_update(self, *, company_id: int, driver_id: int) -> DriverRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a driver strictly scoped to ``company_id``."""

    def create_driver(self, *, company_id: int, full_name: str, phone: str) -> DriverRecord:
        """Insert a driver via ``session.flush()`` (maps duplicate active phone to
        ALREADY_EXISTS)."""

    def update_driver_with_version(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DriverRecord:
        """Update an active driver with optimistic ``version`` locking and explicit
        ``updated_at``."""

    def archive_driver(
        self, *, company_id: int, driver_id: int, admin_id: int, now: datetime
    ) -> DriverRecord:
        """Soft-delete (archive) a driver, bumping ``version`` and ``updated_at``."""

    def restore_driver(self, *, company_id: int, driver_id: int, now: datetime) -> DriverRecord:
        """Restore an archived driver, bumping ``version`` and ``updated_at``."""

    def purge_archived_drivers(self, cutoff: datetime) -> list[CleanupRemoval]:
        """Hard-delete unused drivers archived before ``cutoff`` (tdrs/T009, tasks/T011, T012)."""


@runtime_checkable
class StockRepository(Protocol):
    """Storage contract for device purchases and devices."""

    def list_purchases(
        self, *, search: str | None = None, page: int = 1, page_size: int = 25
    ) -> tuple[list[PurchaseRecord], int]:
        """List purchases newest-first with correlated registered_count (never duplicates rows)."""

    def get_purchase_by_id(self, purchase_id: int) -> PurchaseRecord | None:
        """Lookup one purchase with its registered device count and optional receipt metadata."""

    def lock_purchase_for_update(self, purchase_id: int) -> PurchaseRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a purchase row before
        quantity/registration checks."""

    def count_registered_devices(self, purchase_id: int) -> int:
        """Count all devices registered under ``purchase_id`` (including archived)."""

    def get_earliest_device_fault_on(self, purchase_id: int) -> date | None:
        """Return the earliest ``fault_on`` date among devices from ``purchase_id``."""

    def get_earliest_installed_on_for_purchase(self, purchase_id: int) -> date | None:
        """Return the earliest ``installed_on`` date among devices from ``purchase_id``."""

    def get_purchase_receipt_file(self, purchase_id: int) -> StoredFileRecord | None:
        """Return the ``StoredFileRecord`` for a purchase's receipt PDF, or None if absent."""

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
        receipt_original_name: str | None,
        receipt_size_bytes: int | None,
    ) -> PurchaseRecord:
        """Insert a purchase via ``session.flush()`` (never commits)."""

    def update_purchase_with_version(
        self, *, purchase_id: int, expected_version: int, updates: dict[str, Any], now: datetime
    ) -> PurchaseRecord:
        """Update a purchase with optimistic ``version`` check and explicit ``updated_at``."""

    def list_devices(
        self,
        *,
        search: str | None = None,
        status: Literal["all", "in_stock", "installed", "fault", "archived"] = "all",
        show_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[DeviceRecord], int]:
        """List devices joined with purchases; hides archived unless requested."""

    def get_device_by_id(self, device_id: int) -> DeviceRecord | None:
        """Lookup one device joined with its purchase and optional active installation."""

    def lock_device_for_update(self, device_id: int) -> DeviceRecord | None:
        """Acquire ``FOR UPDATE`` on a device row and ``FOR SHARE`` on its parent purchase row."""

    def create_device(self, *, purchase_id: int, code: str, serial_number: str) -> DeviceRecord:
        """Insert a new ``in_stock`` device via ``session.flush()``."""

    def update_device_with_version(
        self, *, device_id: int, expected_version: int, updates: dict[str, Any], now: datetime
    ) -> DeviceRecord:
        """Update device ``code``/``serial_number`` with optimistic ``version`` lock."""

    def update_device_status(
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
        """Transition device status while always incrementing ``version`` and ``updated_at``."""


@runtime_checkable
class InstallationRepository(Protocol):
    """Storage contract for device installations."""

    def create_installation(
        self,
        *,
        company_id: int,
        truck_id: int,
        device_id: int,
        installer_name: str,
        installer_phone: str,
        installed_on: date,
    ) -> InstallationRecord:
        """Insert an active installation; maps active device/truck unique violations to 409."""

    def close_installation(
        self,
        *,
        installation_id: int,
        end_reason: InstallationEndReason,
        removed_on: date,
        removed_by_name: str,
        removed_by_phone: str,
        now: datetime,
    ) -> InstallationRecord:
        """Close an active installation with removal or fault details."""

    def get_active_by_device(self, device_id: int) -> InstallationRecord | None:
        """Return the active installation for ``device_id``, or None."""

    def lock_active_by_device(self, device_id: int) -> InstallationRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on the active installation for ``device_id``."""

    def get_active_by_truck(self, truck_id: int) -> InstallationRecord | None:
        """Return the active installation for ``truck_id``, or None."""

    def get_latest_removed_on(self, device_id: int) -> date | None:
        """Return the most recent ``removed_on`` date for ``device_id`` (P007 rule 3)."""

    def get_company_installation_by_id(
        self, *, installation_id: int
    ) -> CompanyDeviceInstallationRecord | None:
        """Fetch one enriched installation joined with truck, device, and purchase."""

    def list_company_installations(
        self, *, company_id: int, page: int = 1, page_size: int = 25
    ) -> tuple[list[CompanyDeviceInstallationRecord], int]:
        """List one company's active installations first, then history newest-first."""


@runtime_checkable
class AlertRepository(Protocol):
    """Storage contract for company device alerts."""

    def create_alert(
        self, *, company_id: int, installation_id: int, fault_on: date, fault_note: str
    ) -> int:
        """Create an open fault alert linked to ``(company_id, installation_id)``."""

    def list_company_alerts(
        self,
        *,
        company_id: int,
        status: AlertStatusFilter = "open",
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[AlertRecord], int]:
        """List company fault alerts filtered by open/resolved/all, newest first."""

    def get_alert_by_id(self, alert_id: int) -> AlertRecord | None:
        """Lookup one enriched alert by ID."""

    def lock_alert_for_update(self, alert_id: int) -> AlertRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on an alert row before acknowledging."""

    def acknowledge_alert(self, *, alert_id: int, admin_id: int, now: datetime) -> AlertRecord:
        """Record ``acknowledged_by`` and ``acknowledged_at`` on an alert."""

    def resolve_open_alerts_for_device(self, *, device_id: int, now: datetime) -> int:
        """Resolve all open alerts for ``device_id`` when the device is repaired or archived."""


@runtime_checkable
class ShipmentRepository(Protocol):
    """Storage contract for shipments."""

    def list_shipments(
        self,
        *,
        company_id: int | None = None,
        status: ShipmentStatusFilter = "all",
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[ShipmentRecord], int]:
        """List shipments newest-first (all or scoped to one company)."""

    def get_shipment_by_id(self, shipment_id: int) -> ShipmentRecord | None:
        """Fetch one enriched shipment by ID."""

    def lock_shipment_for_update(self, shipment_id: int) -> ShipmentRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a shipment row, then return enriched DTO."""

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
    ) -> ShipmentRecord:
        """Insert a shipment inside a savepoint so double-booking conflicts can report the
        blocker."""

    def update_shipment_with_version(
        self,
        *,
        shipment_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
        effective_truck_id: int | None,
        effective_driver_id: int | None,
    ) -> ShipmentRecord:
        """Update a shipment with optimistic ``version`` locking and double-booking translation."""

    def find_open_shipment_for_truck(self, truck_id: int) -> OpenShipmentSummary | None:
        """Return the open (Planned or In Progress) shipment using ``truck_id``, if any."""

    def find_open_shipment_for_driver(self, driver_id: int) -> OpenShipmentSummary | None:
        """Return the open (Planned or In Progress) shipment using ``driver_id``, if any."""


@runtime_checkable
class TelemetryRepository(Protocol):
    """Storage contract for live telemetry readings and live-view visits."""

    def get_active_installed_device_for_truck(
        self, *, company_id: int, truck_id: int
    ) -> ActiveInstalledDeviceRecord | None:
        """Return the active installed device + installation timestamp for ``truck_id``."""

    def get_latest_reading_for_device(
        self, *, device_id: int, since: datetime
    ) -> LiveTelemetryPayload | None:
        """Return the newest telemetry reading at or after ``since`` (prevents cross-
        company leak)."""

    def insert_telemetry_reading(self, payload: TelemetryReadingCreate) -> LiveTelemetryPayload:
        """Append one validated telemetry reading (used by tests and T010 generator)."""

    def record_visit_and_get_previous(
        self, *, admin_id: int, shipment_id: int, session_jti: UUID, called_at: datetime
    ) -> datetime | None:
        """Record a live-view call race-free and return the prior ``last_called_at`` (or None)."""

    def delete_visits_for_session(self, admin_id: int, session_jti: UUID) -> None:
        """Delete live-view visit rows for a signing-out admin session (auth_service
        logout hook)."""

    def prune_stale_visits(self, now: datetime) -> int:
        """Delete ``live_view_visits`` older than 12 hours (cleanup_service pruning hook)."""

    def has_reading_at(self, *, device_id: int, recorded_at: datetime) -> bool:
        """Return True if a reading already exists for ``(device_id, recorded_at)``."""

    def has_reading_since(self, *, device_id: int, since: datetime) -> bool:
        """Return True if any reading exists for ``device_id`` at or after ``since``."""

    def list_active_telemetry_targets(self) -> list[ActiveTelemetryTarget]:
        """Return all In Progress shipments whose truck currently has an installed device."""

    def get_shipment_telemetry_info_by_code(
        self, *, code: str
    ) -> tuple[str, ActiveTelemetryTarget | None] | None:
        """Return ``(status, target_or_none)`` for ``code``, or ``None`` if shipment does
        not exist."""
