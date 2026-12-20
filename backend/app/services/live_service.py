"""Layer-3 service for In Progress shipment live data tracking (P011, P013, tdrs/T005)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, NotInProgressError, ValidationFailedError
from app.core.settings import get_settings
from app.repositories import live_repository, shipment_repository
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.live_schemas import (
    ActiveTelemetryTarget,
    LiveReadingResponse,
    LiveTelemetryPayload,
    TelemetryReadingCreate,
)
from app.services import activity_service, auth_service

LIVE_VIEW_GAP_SECONDS: int = 90

# Wire logout cleanup of live_view_visits for this session (T009 step 2)
auth_service.register_session_logout_hook(
    "live_view_visits",
    live_repository.delete_visits_for_session,
)


def get_shipment_live_data(
    session: Session,
    *,
    shipment_id: int,
    admin_id: int,
    session_jti: UUID,
    opened: bool = False,
    now: datetime | None = None,
) -> LiveReadingResponse:
    """Return latest live telemetry for an In Progress shipment and audit new viewings."""
    if now is None:
        current_time = datetime.now(UTC)
    elif now.tzinfo is None:
        current_time = now.replace(tzinfo=UTC)
    else:
        current_time = now.astimezone(UTC)
    shipment = shipment_repository.get_shipment_by_id(session, shipment_id)
    if shipment is None:
        raise NotFoundError("Shipment not found")
    if shipment.status != "in_progress":
        raise NotInProgressError("Live tracking is only available for In Progress shipments.")

    assert shipment.company_id is not None
    assert shipment.truck_id is not None
    assert shipment.temp_min_c is not None
    assert shipment.temp_max_c is not None

    try:
        prev_called_at = live_repository.record_visit_and_get_previous(
            session,
            admin_id=admin_id,
            shipment_id=shipment.id,
            session_jti=session_jti,
            called_at=current_time,
        )
        should_log = (
            opened
            or prev_called_at is None
            or (current_time - prev_called_at) > timedelta(seconds=LIVE_VIEW_GAP_SECONDS)
        )
        if should_log:
            activity_service.record_activity(
                session,
                ActivityEntryCreate(
                    action="live_data.opened",
                    record_type="shipment",
                    record_id=str(shipment.id),
                    admin_id=admin_id,
                    company_id=shipment.company_id,
                    details={
                        "shipment_code": shipment.code,
                        "trigger": "explicit" if opened else "gap_safety_net",
                    },
                ),
                occurred_at=current_time,
            )

        installed = live_repository.get_active_installed_device_for_truck(
            session,
            company_id=shipment.company_id,
            truck_id=shipment.truck_id,
        )
        if installed is None:
            session.commit()
            return LiveReadingResponse(
                shipment_id=shipment.id,
                shipment_code=shipment.code,
                temp_min_c=shipment.temp_min_c,
                temp_max_c=shipment.temp_max_c,
                device=None,
                reading=None,
                out_of_range=False,
                is_offline=False,
                warnings=[],
                checked_at=current_time,
            )

        reading = live_repository.get_latest_reading_for_device(
            session,
            device_id=installed.device.id,
            since=installed.installed_at,
        )
        offline_minutes = get_settings().device_offline_minutes
        out_of_range = reading is not None and (
            reading.temperature_c < shipment.temp_min_c
            or reading.temperature_c > shipment.temp_max_c
        )
        is_offline = reading is None or (current_time - reading.recorded_at) >= timedelta(
            minutes=offline_minutes
        )

        warnings: list[str] = []
        if out_of_range and reading is not None:
            warnings.append(
                f"Temperature {reading.temperature_c} °C is outside limits "
                f"({shipment.temp_min_c} to {shipment.temp_max_c} °C)."
            )
        if is_offline:
            warnings.append(
                f"Device is offline (no reading in the last {offline_minutes} minutes)."
            )
        if reading is not None and reading.warning_note:
            warnings.append(reading.warning_note)

        session.commit()
    except Exception:
        session.rollback()
        raise

    return LiveReadingResponse(
        shipment_id=shipment.id,
        shipment_code=shipment.code,
        temp_min_c=shipment.temp_min_c,
        temp_max_c=shipment.temp_max_c,
        device=installed.device,
        reading=reading,
        out_of_range=out_of_range,
        is_offline=is_offline,
        warnings=warnings,
        checked_at=current_time,
    )


def record_telemetry_reading(
    session: Session,
    *,
    payload: TelemetryReadingCreate,
) -> LiveTelemetryPayload:
    """Insert one validated telemetry reading and commit (used by T010 generator/seed)."""
    try:
        reading = live_repository.insert_telemetry_reading(session, payload)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return reading


def record_telemetry_reading_if_absent(
    session: Session,
    *,
    payload: TelemetryReadingCreate,
) -> bool:
    """Idempotently insert a historical reading keyed by ``(device_id, recorded_at)``."""
    try:
        if live_repository.has_reading_at(
            session, device_id=payload.device_id, recorded_at=payload.recorded_at
        ):
            return False
        live_repository.insert_telemetry_reading(session, payload)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return True


def record_initial_live_reading_if_absent(
    session: Session,
    *,
    payload: TelemetryReadingCreate,
    since: datetime,
) -> bool:
    """Insert one fresh reading only if no reading exists at or after ``since``."""
    try:
        if live_repository.has_reading_since(session, device_id=payload.device_id, since=since):
            return False
        live_repository.insert_telemetry_reading(session, payload)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return True


def list_active_telemetry_targets(session: Session) -> list[ActiveTelemetryTarget]:
    """Return all In Progress shipments whose truck currently has an installed device."""
    return live_repository.list_active_telemetry_targets(session)


def get_active_telemetry_target_by_code(
    session: Session,
    *,
    shipment_code: str,
) -> ActiveTelemetryTarget:
    """Resolve one In Progress shipment with an installed device by code or raise a domain error."""
    info = live_repository.get_shipment_telemetry_info_by_code(session, code=shipment_code.strip())
    if info is None:
        raise NotFoundError(f"Shipment {shipment_code!r} not found.")
    status_val, target = info
    if status_val != "in_progress":
        raise NotInProgressError(
            f"Shipment {shipment_code!r} is in status {status_val!r}, not 'in_progress'."
        )
    if target is None:
        raise ValidationFailedError(
            f"Shipment {shipment_code!r} has no device installed on its truck."
        )
    return target
