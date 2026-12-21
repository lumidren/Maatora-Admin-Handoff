"""Layer-4 repository for telemetry readings and live view visits (P011, tdrs/T005)."""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.installation import DeviceInstallation
from app.models.live import LiveViewVisit, TelemetryReading
from app.models.shipment import Shipment
from app.models.stock import Device, Purchase
from app.repositories.query_utils import translate_integrity_error
from app.schemas.live_schemas import (
    ActiveInstalledDeviceRecord,
    ActiveTelemetryTarget,
    LiveDeviceSummary,
    LiveTelemetryPayload,
    TelemetryReadingCreate,
)

LIVE_VISIT_RETENTION_HOURS: int = 12


class PostgresTelemetryRepository:
    """PostgreSQL implementation of ``TelemetryRepository`` for live telemetry readings and live-
    view visits."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_active_installed_device_for_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
    ) -> ActiveInstalledDeviceRecord | None:
        """Return the active installed device + installation timestamp for ``truck_id``."""
        row = self._session.execute(
            select(
                Device.id,
                Device.code,
                Device.serial_number,
                Purchase.model,
                DeviceInstallation.created_at,
            )
            .join(Device, DeviceInstallation.device_id == Device.id)
            .join(Purchase, Device.purchase_id == Purchase.id)
            .where(
                DeviceInstallation.company_id == company_id,
                DeviceInstallation.truck_id == truck_id,
                DeviceInstallation.removed_on.is_(None),
            )
        ).one_or_none()
        if row is None:
            return None
        device_id, code, serial_number, model, installed_at = row
        return ActiveInstalledDeviceRecord(
            device=LiveDeviceSummary(
                id=int(device_id),
                code=str(code),
                serial_number=str(serial_number),
                model=str(model),
            ),
            installed_at=installed_at,
        )

    def get_latest_reading_for_device(
        self,
        *,
        device_id: int,
        since: datetime,
    ) -> LiveTelemetryPayload | None:
        """Return the newest telemetry reading at or after ``since`` (prevents cross-
        company leak)."""
        row = self._session.execute(
            select(TelemetryReading)
            .where(
                TelemetryReading.device_id == device_id,
                TelemetryReading.recorded_at >= since,
            )
            .order_by(TelemetryReading.recorded_at.desc(), TelemetryReading.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row is None:
            return None
        return LiveTelemetryPayload(
            recorded_at=row.recorded_at,
            latitude=row.latitude,
            longitude=row.longitude,
            temperature_c=row.temperature_c,
            device_status=row.device_status,
            warning_note=row.warning_note,
        )

    def insert_telemetry_reading(
        self,
        payload: TelemetryReadingCreate,
    ) -> LiveTelemetryPayload:
        """Append one validated telemetry reading (used by tests and T010 generator)."""
        row = TelemetryReading(
            device_id=payload.device_id,
            recorded_at=payload.recorded_at,
            latitude=payload.latitude,
            longitude=payload.longitude,
            temperature_c=payload.temperature_c,
            device_status=payload.device_status,
            warning_note=payload.warning_note,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc)
        return LiveTelemetryPayload(
            recorded_at=row.recorded_at,
            latitude=row.latitude,
            longitude=row.longitude,
            temperature_c=row.temperature_c,
            device_status=row.device_status,
            warning_note=row.warning_note,
        )

    def record_visit_and_get_previous(
        self,
        *,
        admin_id: int,
        shipment_id: int,
        session_jti: UUID,
        called_at: datetime,
    ) -> datetime | None:
        """Record a live-view call race-free and return the prior ``last_called_at`` (or None)."""
        for _attempt in range(3):
            insert_stmt = (
                pg_insert(LiveViewVisit)
                .values(
                    admin_id=admin_id,
                    shipment_id=shipment_id,
                    session_jti=session_jti,
                    last_called_at=called_at,
                )
                .on_conflict_do_nothing(index_elements=["admin_id", "shipment_id", "session_jti"])
                .returning(LiveViewVisit.admin_id)
            )
            try:
                inserted = self._session.execute(insert_stmt).scalar_one_or_none()
                self._session.flush()
            except IntegrityError as exc:
                translate_integrity_error(exc)

            if inserted is not None:
                return None

            prev_called_at = self._session.execute(
                select(LiveViewVisit.last_called_at)
                .where(
                    LiveViewVisit.admin_id == admin_id,
                    LiveViewVisit.shipment_id == shipment_id,
                    LiveViewVisit.session_jti == session_jti,
                )
                .with_for_update()
            ).scalar_one_or_none()
            if prev_called_at is None:
                # Concurrent logout or cleanup deleted the row between INSERT and SELECT; retry.
                continue

            self._session.execute(
                update(LiveViewVisit)
                .where(
                    LiveViewVisit.admin_id == admin_id,
                    LiveViewVisit.shipment_id == shipment_id,
                    LiveViewVisit.session_jti == session_jti,
                )
                .values(last_called_at=func.greatest(LiveViewVisit.last_called_at, called_at))
            )
            self._session.flush()
            return prev_called_at

        return None

    def delete_visits_for_session(self, admin_id: int, session_jti: UUID) -> None:
        """Delete live-view visit rows for a signing-out admin session (auth_service
        logout hook)."""
        self._session.execute(
            delete(LiveViewVisit).where(
                LiveViewVisit.admin_id == admin_id,
                LiveViewVisit.session_jti == session_jti,
            )
        )
        self._session.flush()

    def prune_stale_visits(self, now: datetime) -> int:
        """Delete ``live_view_visits`` older than 12 hours (cleanup_service pruning hook)."""
        cutoff = now - timedelta(hours=LIVE_VISIT_RETENTION_HOURS)
        deleted = (
            self._session.execute(
                delete(LiveViewVisit)
                .where(LiveViewVisit.last_called_at < cutoff)
                .returning(LiveViewVisit.admin_id)
            )
            .scalars()
            .all()
        )
        self._session.flush()
        return len(deleted)

    def has_reading_at(self, *, device_id: int, recorded_at: datetime) -> bool:
        """Return True if a reading already exists for ``(device_id, recorded_at)``."""
        row = self._session.execute(
            select(TelemetryReading.id)
            .where(
                TelemetryReading.device_id == device_id,
                TelemetryReading.recorded_at == recorded_at,
            )
            .limit(1)
        ).scalar_one_or_none()
        return row is not None

    def has_reading_since(self, *, device_id: int, since: datetime) -> bool:
        """Return True if any reading exists for ``device_id`` at or after ``since``."""
        row = self._session.execute(
            select(TelemetryReading.id)
            .where(
                TelemetryReading.device_id == device_id,
                TelemetryReading.recorded_at >= since,
            )
            .limit(1)
        ).scalar_one_or_none()
        return row is not None

    def list_active_telemetry_targets(self) -> list[ActiveTelemetryTarget]:
        """Return all In Progress shipments whose truck currently has an installed device."""
        rows = self._session.execute(
            select(
                Shipment.id,
                Shipment.code,
                Shipment.company_id,
                Device.id,
                Device.code,
                Shipment.temp_min_c,
                Shipment.temp_max_c,
            )
            .join(
                DeviceInstallation,
                (DeviceInstallation.company_id == Shipment.company_id)
                & (DeviceInstallation.truck_id == Shipment.truck_id)
                & DeviceInstallation.removed_on.is_(None),
            )
            .join(Device, DeviceInstallation.device_id == Device.id)
            .where(Shipment.status == "in_progress")
            .order_by(Shipment.id.asc())
        ).all()
        targets: list[ActiveTelemetryTarget] = []
        for r in rows:
            sid, scode, company_id, device_id, device_code, temp_min_c, temp_max_c = r
            if company_id is None or temp_min_c is None or temp_max_c is None:
                continue
            targets.append(
                ActiveTelemetryTarget(
                    shipment_id=int(sid),
                    shipment_code=str(scode),
                    company_id=int(company_id),
                    device_id=int(device_id),
                    device_code=str(device_code),
                    temp_min_c=temp_min_c,
                    temp_max_c=temp_max_c,
                )
            )
        return targets

    def get_shipment_telemetry_info_by_code(
        self,
        *,
        code: str,
    ) -> tuple[str, ActiveTelemetryTarget | None] | None:
        """Return ``(status, target_or_none)`` for ``code``, or ``None`` if shipment does
        not exist."""
        row = self._session.execute(
            select(
                Shipment.id,
                Shipment.code,
                Shipment.status,
                Shipment.company_id,
                Device.id,
                Device.code,
                Shipment.temp_min_c,
                Shipment.temp_max_c,
            )
            .outerjoin(
                DeviceInstallation,
                (DeviceInstallation.company_id == Shipment.company_id)
                & (DeviceInstallation.truck_id == Shipment.truck_id)
                & DeviceInstallation.removed_on.is_(None),
            )
            .outerjoin(Device, DeviceInstallation.device_id == Device.id)
            .where(Shipment.code == code)
        ).one_or_none()
        if row is None:
            return None
        sid, scode, status_val, company_id, device_id, device_code, temp_min_c, temp_max_c = row
        if (
            status_val != "in_progress"
            or company_id is None
            or device_id is None
            or device_code is None
            or temp_min_c is None
            or temp_max_c is None
        ):
            return str(status_val), None
        return (
            str(status_val),
            ActiveTelemetryTarget(
                shipment_id=int(sid),
                shipment_code=str(scode),
                company_id=int(company_id),
                device_id=int(device_id),
                device_code=str(device_code),
                temp_min_c=temp_min_c,
                temp_max_c=temp_max_c,
            ),
        )
