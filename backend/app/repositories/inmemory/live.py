"""In-memory ``TelemetryRepository``: telemetry readings and live-view visits in RAM.

Mirrors ``app.repositories.postgres.live`` and the rules of
``alembic/versions/0010_live_tracking.py`` (CHECKs, foreign keys, ``numeric`` scales).
"""

from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from app.core.errors import ValidationFailedError
from app.repositories.inmemory._helpers import utc_now
from app.repositories.inmemory.store import (
    DeviceRow,
    InMemoryStore,
    InstallationRow,
    LiveViewVisitRow,
    ShipmentRow,
    TelemetryReadingRow,
)
from app.schemas.live_schemas import (
    ActiveInstalledDeviceRecord,
    ActiveTelemetryTarget,
    LiveDeviceSummary,
    LiveTelemetryPayload,
    TelemetryReadingCreate,
)

LIVE_VISIT_RETENTION_HOURS: int = 12

_CHECK_FAILED = "Database validation constraint failed"
_FK_FAILED = "Referenced record does not exist or violates company isolation"


def _numeric(value: Decimal, scale: int) -> Decimal:
    """Round like a PostgreSQL ``numeric(p, scale)`` column (half away from zero)."""
    return value.quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP)


def _payload(row: TelemetryReadingRow) -> LiveTelemetryPayload:
    return LiveTelemetryPayload(
        recorded_at=row.recorded_at,
        latitude=row.latitude,
        longitude=row.longitude,
        temperature_c=row.temperature_c,
        device_status=row.device_status,
        warning_note=row.warning_note,
    )


def _target(shipment: ShipmentRow, device: DeviceRow) -> ActiveTelemetryTarget | None:
    if shipment.company_id is None or shipment.temp_min_c is None or shipment.temp_max_c is None:
        return None
    return ActiveTelemetryTarget(
        shipment_id=shipment.id,
        shipment_code=shipment.code,
        company_id=shipment.company_id,
        device_id=device.id,
        device_code=device.code,
        temp_min_c=shipment.temp_min_c,
        temp_max_c=shipment.temp_max_c,
    )


class InMemoryTelemetryRepository:
    """In-memory implementation of ``TelemetryRepository``."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _active_installations_for(self, shipment: ShipmentRow) -> Iterator[InstallationRow]:
        """``JOIN device_installations ON company_id, truck_id AND removed_on IS NULL``."""
        if shipment.company_id is None or shipment.truck_id is None:
            return
        for inst in sorted(self._store.installations.values(), key=lambda i: i.id):
            if (
                inst.company_id == shipment.company_id
                and inst.truck_id == shipment.truck_id
                and inst.removed_on is None
            ):
                yield inst

    def get_active_installed_device_for_truck(
        self, *, company_id: int, truck_id: int
    ) -> ActiveInstalledDeviceRecord | None:
        """Return the active installed device + installation timestamp for ``truck_id``."""
        for inst in sorted(self._store.installations.values(), key=lambda i: i.id):
            if inst.company_id != company_id or inst.truck_id != truck_id:
                continue
            if inst.removed_on is not None:
                continue
            device = self._store.devices.get(inst.device_id)
            if device is None:
                continue
            purchase = self._store.purchases.get(device.purchase_id)
            if purchase is None:
                continue
            return ActiveInstalledDeviceRecord(
                device=LiveDeviceSummary(
                    id=device.id,
                    code=device.code,
                    serial_number=device.serial_number,
                    model=purchase.model,
                ),
                installed_at=inst.created_at,
            )
        return None

    def get_latest_reading_for_device(
        self, *, device_id: int, since: datetime
    ) -> LiveTelemetryPayload | None:
        """Newest reading (``recorded_at DESC, id DESC``) with ``recorded_at >= since``."""
        candidates = [
            row
            for row in self._store.telemetry_readings.values()
            if row.device_id == device_id and row.recorded_at >= since
        ]
        if not candidates:
            return None
        return _payload(max(candidates, key=lambda r: (r.recorded_at, r.id)))

    def insert_telemetry_reading(self, payload: TelemetryReadingCreate) -> LiveTelemetryPayload:
        """Append one telemetry reading (CHECK and device FK rules enforced)."""
        new_id = self._store.next_id("telemetry_readings")  # IDENTITY consumed even on failure
        latitude = _numeric(payload.latitude, 6)
        longitude = _numeric(payload.longitude, 6)
        temperature_c = _numeric(payload.temperature_c, 2)
        note = payload.warning_note
        checks = (
            ("telemetry_readings_device_status_check", 1 <= len(payload.device_status) <= 100),
            ("telemetry_readings_latitude_check", Decimal(-90) <= latitude <= Decimal(90)),
            ("telemetry_readings_longitude_check", Decimal(-180) <= longitude <= Decimal(180)),
            ("telemetry_readings_warning_note_check", note is None or 1 <= len(note) <= 500),
        )
        for constraint, ok in checks:
            if not ok:
                raise ValidationFailedError(_CHECK_FAILED, details={"constraint": constraint})
        if payload.device_id not in self._store.devices:
            raise ValidationFailedError(
                _FK_FAILED, details={"constraint": "telemetry_readings_device_id_fkey"}
            )
        row = TelemetryReadingRow(
            id=new_id,
            device_id=payload.device_id,
            recorded_at=payload.recorded_at,
            latitude=latitude,
            longitude=longitude,
            temperature_c=temperature_c,
            device_status=payload.device_status,
            warning_note=note,
            created_at=utc_now(),
        )
        self._store.telemetry_readings[new_id] = row
        return _payload(row)

    def record_visit_and_get_previous(
        self, *, admin_id: int, shipment_id: int, session_jti: UUID, called_at: datetime
    ) -> datetime | None:
        """Insert the visit (returning None) or bump it to ``GREATEST(old, called_at)``.

        Returns the ``last_called_at`` stored before this call when the row existed.
        """
        key = (admin_id, shipment_id, session_jti)
        table = self._store.live_view_visits
        existing = table.get(key)
        if existing is None:
            if admin_id not in self._store.admin_users:
                raise ValidationFailedError(
                    _FK_FAILED, details={"constraint": "live_view_visits_admin_id_fkey"}
                )
            if shipment_id not in self._store.shipments:
                raise ValidationFailedError(
                    _FK_FAILED, details={"constraint": "live_view_visits_shipment_id_fkey"}
                )
            table[key] = LiveViewVisitRow(
                admin_id=admin_id,
                shipment_id=shipment_id,
                session_jti=session_jti,
                last_called_at=called_at,
            )
            return None
        previous = existing.last_called_at
        existing.last_called_at = max(previous, called_at)
        return previous

    def delete_visits_for_session(self, admin_id: int, session_jti: UUID) -> None:
        """Delete live-view visit rows for a signing-out admin session."""
        table = self._store.live_view_visits
        doomed = [
            k for k, v in table.items() if v.admin_id == admin_id and v.session_jti == session_jti
        ]
        for key in doomed:
            del table[key]

    def prune_stale_visits(self, now: datetime) -> int:
        """Delete ``live_view_visits`` with ``last_called_at`` older than 12 hours."""
        cutoff = now - timedelta(hours=LIVE_VISIT_RETENTION_HOURS)
        table = self._store.live_view_visits
        doomed = [k for k, v in table.items() if v.last_called_at < cutoff]
        for key in doomed:
            del table[key]
        return len(doomed)

    def has_reading_at(self, *, device_id: int, recorded_at: datetime) -> bool:
        """Return True if a reading already exists for ``(device_id, recorded_at)``."""
        return any(
            row.device_id == device_id and row.recorded_at == recorded_at
            for row in self._store.telemetry_readings.values()
        )

    def has_reading_since(self, *, device_id: int, since: datetime) -> bool:
        """Return True if any reading exists for ``device_id`` at or after ``since``."""
        return any(
            row.device_id == device_id and row.recorded_at >= since
            for row in self._store.telemetry_readings.values()
        )

    def list_active_telemetry_targets(self) -> list[ActiveTelemetryTarget]:
        """In Progress shipments (``id ASC``) whose truck currently has an installed device."""
        targets: list[ActiveTelemetryTarget] = []
        for shipment in sorted(self._store.shipments.values(), key=lambda s: s.id):
            if shipment.status != "in_progress":
                continue
            for inst in self._active_installations_for(shipment):
                device = self._store.devices.get(inst.device_id)
                if device is None:
                    continue
                target = _target(shipment, device)
                if target is not None:
                    targets.append(target)
        return targets

    def get_shipment_telemetry_info_by_code(
        self, *, code: str
    ) -> tuple[str, ActiveTelemetryTarget | None] | None:
        """``(status, target_or_none)`` for ``code``, or None if no such shipment exists."""
        shipment = next((s for s in self._store.shipments.values() if s.code == code), None)
        if shipment is None:
            return None
        device: DeviceRow | None = None
        for inst in self._active_installations_for(shipment):
            device = self._store.devices.get(inst.device_id)
            break
        if shipment.status != "in_progress" or device is None:
            return shipment.status, None
        return shipment.status, _target(shipment, device)
