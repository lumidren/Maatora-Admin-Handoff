"""Live tracking, 7-day company activity stats, and 90-day cleanup services (P010, P011, T009)."""

from datetime import UTC, datetime, timedelta

from app.core.errors import NotFoundError, NotInProgressError
from app.core.settings import get_settings
from app.repositories.protocols import (
    AdminRepository,
    CompanyRepository,
    DriverRepository,
    InstallationRepository,
    ShipmentRepository,
    TelemetryRepository,
    TruckRepository,
)
from app.schemas.activity_schemas import CleanupSummary
from app.schemas.activity_stats_schemas import ActivityStatsResponse
from app.schemas.live_schemas import (
    LiveReadingResponse,
    LiveTelemetryPayload,
    TelemetryReadingCreate,
)
from app.services.activity_service import ActivityService


class LiveTrackingService:
    """Service layer for 30-second live tracking inside In Progress shipments (P011)."""

    def __init__(
        self,
        shipment_repo: ShipmentRepository,
        installation_repo: InstallationRepository,
        telemetry_repo: TelemetryRepository,
    ) -> None:
        self._shipment_repo = shipment_repo
        self._installation_repo = installation_repo
        self._telemetry_repo = telemetry_repo

    def ingest_reading(self, payload: TelemetryReadingCreate) -> LiveTelemetryPayload:
        return self._telemetry_repo.add_reading(payload)

    def get_shipment_live(
        self, *, shipment_id: int, now: datetime | None = None
    ) -> LiveReadingResponse:
        shipment = self._shipment_repo.get_by_id(shipment_id)
        if shipment is None:
            raise NotFoundError("Shipment not found")
        if shipment.status != "in_progress":
            raise NotInProgressError("Live data is only available for In Progress shipments")
        if shipment.temp_min_c is None or shipment.temp_max_c is None:
            raise NotInProgressError("Shipment temperature limits are not configured")

        checked_at = (now or datetime.now(UTC)).astimezone(UTC)
        offline_minutes = get_settings().device_offline_minutes
        offline_cutoff = checked_at - timedelta(minutes=offline_minutes)

        active_dev = (
            self._installation_repo.get_active_installed_device_for_truck(shipment.truck_id)
            if shipment.truck_id is not None
            else None
        )
        if active_dev is None:
            return LiveReadingResponse(
                shipment_id=shipment.id,
                shipment_code=shipment.code,
                temp_min_c=shipment.temp_min_c,
                temp_max_c=shipment.temp_max_c,
                device=None,
                reading=None,
                out_of_range=False,
                is_offline=True,
                warnings=["No device installed on this truck"],
                checked_at=checked_at,
            )

        reading = self._telemetry_repo.get_latest_reading(
            active_dev.device.id, since=active_dev.installed_at
        )
        warnings: list[str] = []
        is_offline = reading is None or reading.recorded_at < offline_cutoff
        out_of_range = False

        if reading is None:
            warnings.append("No telemetry readings received yet")
        else:
            if is_offline:
                warnings.append(f"Device offline (no reading in last {offline_minutes} minutes)")
            if (
                reading.temperature_c < shipment.temp_min_c
                or reading.temperature_c > shipment.temp_max_c
            ):
                out_of_range = True
                warnings.append(
                    f"Temperature {reading.temperature_c}°C is outside allowed range "
                    f"[{shipment.temp_min_c}°C, {shipment.temp_max_c}°C]"
                )
            if reading.warning_note:
                warnings.append(reading.warning_note)

        return LiveReadingResponse(
            shipment_id=shipment.id,
            shipment_code=shipment.code,
            temp_min_c=shipment.temp_min_c,
            temp_max_c=shipment.temp_max_c,
            device=active_dev.device,
            reading=reading,
            out_of_range=out_of_range,
            is_offline=is_offline,
            warnings=warnings,
            checked_at=checked_at,
        )


class ActivityStatsService:
    """Service layer for 7-day company activity stats (P010, T014)."""

    def __init__(
        self,
        company_repo: CompanyRepository,
        telemetry_repo: TelemetryRepository,
    ) -> None:
        self._company_repo = company_repo
        self._telemetry_repo = telemetry_repo

    def get_company_7day_stats(
        self, *, company_id: int, now: datetime | None = None
    ) -> ActivityStatsResponse:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        current = (now or datetime.now(UTC)).astimezone(UTC)
        return self._telemetry_repo.compute_company_7day_stats(
            company_id=company_id,
            now=current,
            offline_minutes=get_settings().device_offline_minutes,
        )


class CleanupService:
    """Service layer for 90-day archived entity purge and expired revoked-token pruning."""

    def __init__(
        self,
        truck_repo: TruckRepository,
        driver_repo: DriverRepository,
        admin_repo: AdminRepository,
        activity_service: ActivityService,
    ) -> None:
        self._truck_repo = truck_repo
        self._driver_repo = driver_repo
        self._admin_repo = admin_repo
        self._activity = activity_service

    def run_cleanup(self, *, now: datetime | None = None) -> CleanupSummary:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        cutoff = current - timedelta(days=90)
        removed_trucks = self._truck_repo.purge_archived_before(cutoff=cutoff)
        for t in removed_trucks:
            self._activity.log(
                action="truck.removed_for_good",
                record_type="truck",
                record_id=t.id,
                admin_id=None,
                company_id=t.company_id,
                details={"plate": t.plate},
                occurred_at=current,
            )
        removed_drivers = self._driver_repo.purge_archived_before(cutoff=cutoff)
        for d in removed_drivers:
            self._activity.log(
                action="driver.removed_for_good",
                record_type="driver",
                record_id=d.id,
                admin_id=None,
                company_id=d.company_id,
                details={"full_name": d.full_name},
                occurred_at=current,
            )
        pruned_tokens = self._admin_repo.prune_revoked_tokens(before=current)
        return CleanupSummary(
            acquired_lock=True,
            removed_counts={"trucks": len(removed_trucks), "drivers": len(removed_drivers)},
            pruned_counts={"revoked_tokens": pruned_tokens},
        )
