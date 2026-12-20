"""Layer-3 service for per-company truck management (P005, P013)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import (
    ConfirmRequiredError,
    DeviceInstalledError,
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
)
from app.repositories import (
    company_repository,
    installation_repository,
    shipment_repository,
    truck_repository,
)
from app.schemas.activity_schemas import ActivityEntryCreate, build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.shipment_schemas import OpenShipmentSummary
from app.schemas.truck_schemas import TruckCreate, TruckRecord, TruckResponse, TruckUpdate
from app.services import activity_service

_TRUCK_DIFF_FIELDS: tuple[str, ...] = ("plate", "model", "note")


def _to_truck_response(record: TruckRecord) -> TruckResponse:
    return TruckResponse(
        id=record.id,
        company_id=record.company_id,
        plate=record.plate,
        model=record.model,
        note=record.note,
        archived_at=record.archived_at,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _require_company(session: Session, company_id: int) -> None:
    if company_repository.get_company_by_id(session, company_id) is None:
        raise NotFoundError("Company not found")


def _has_active_device_installation(session: Session, truck_id: int) -> bool:
    """Return True if ``truck_id`` currently has an active installed device (P005 rule 6)."""
    return installation_repository.get_active_by_truck(session, truck_id) is not None


def _find_open_shipment_for_truck(session: Session, truck_id: int) -> OpenShipmentSummary | None:
    """Return the Planned/In Progress shipment holding ``truck_id``, if any (P005 rule 4)."""
    return shipment_repository.find_open_shipment_for_truck(session, truck_id)


def list_trucks(
    session: Session,
    *,
    company_id: int,
    search: str | None = None,
    show_archived: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> PaginatedResponse[TruckResponse]:
    """Return paginated trucks for one company."""
    _require_company(session, company_id)
    records, total = truck_repository.list_trucks(
        session,
        company_id=company_id,
        search=search,
        show_archived=show_archived,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[TruckResponse](
        items=[_to_truck_response(row) for row in records],
        total=total,
        page=page,
        page_size=page_size,
    )


def create_truck(
    session: Session,
    *,
    company_id: int,
    payload: TruckCreate,
    admin_id: int,
) -> TruckResponse:
    """Create a truck under ``company_id`` and log ``truck.created`` atomically."""
    _require_company(session, company_id)
    try:
        created = truck_repository.create_truck(
            session,
            company_id=company_id,
            plate=payload.plate,
            model=payload.model,
            note=payload.note,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="truck.created",
                record_type="truck",
                record_id=str(created.id),
                admin_id=admin_id,
                company_id=company_id,
                details={
                    "plate": created.plate,
                    "model": created.model,
                    "note": created.note,
                },
            ),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_truck_response(created)


def update_truck(
    session: Session,
    *,
    company_id: int,
    truck_id: int,
    payload: TruckUpdate,
    admin_id: int,
) -> TruckResponse:
    """Update an active truck with optimistic ``version`` locking and field-diff logging."""
    _require_company(session, company_id)
    try:
        current = truck_repository.lock_truck_for_update(
            session, company_id=company_id, truck_id=truck_id
        )
        if current is None:
            raise NotFoundError("Truck not found")
        if current.version != payload.version:
            raise EditConflictError()
        if current.archived_at is not None:
            raise InvalidTransitionError(
                "Archived trucks cannot be edited. Restore the truck first."
            )

        provided_fields = payload.model_fields_set - {"version"}
        updates: dict[str, Any] = {
            field_name: getattr(payload, field_name)
            for field_name in provided_fields
            if field_name in _TRUCK_DIFF_FIELDS
        }

        before_map = {field: getattr(current, field) for field in _TRUCK_DIFF_FIELDS}
        after_map = {**before_map, **updates}
        diff = build_field_diff(before_map, after_map)
        if not diff:
            session.rollback()
            return _to_truck_response(current)

        now = datetime.now(UTC)
        updated = truck_repository.update_truck_with_version(
            session,
            company_id=company_id,
            truck_id=truck_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )

        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="truck.updated",
                record_type="truck",
                record_id=str(updated.id),
                admin_id=admin_id,
                company_id=company_id,
                details={"changes": diff},
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_truck_response(updated)


def archive_truck(
    session: Session,
    *,
    company_id: int,
    truck_id: int,
    admin_id: int,
    confirm: bool = False,
) -> TruckResponse:
    """Soft-delete (archive) a truck with installed-device and active-shipment guard hooks."""
    _require_company(session, company_id)
    try:
        current = truck_repository.lock_truck_for_update(
            session, company_id=company_id, truck_id=truck_id
        )
        if current is None:
            raise NotFoundError("Truck not found")
        if current.archived_at is not None:
            raise InvalidTransitionError("Truck is already archived")

        if _has_active_device_installation(session, truck_id):
            raise DeviceInstalledError("Remove the installed device before deleting this truck.")

        open_shipment = _find_open_shipment_for_truck(session, truck_id)
        if open_shipment is not None and not confirm:
            status_label = "Planned" if open_shipment.status == "planned" else "In Progress"
            raise ConfirmRequiredError(
                f"Are you sure? Shipment {open_shipment.code} is {status_label}.",
                details={
                    "shipment_id": open_shipment.id,
                    "shipment_code": open_shipment.code,
                    "shipment_status": open_shipment.status,
                },
            )

        now = datetime.now(UTC)
        archived = truck_repository.archive_truck(
            session,
            company_id=company_id,
            truck_id=truck_id,
            admin_id=admin_id,
            now=now,
        )
        archive_details: dict[str, Any] = {"plate": archived.plate, "confirmed": confirm}
        if open_shipment is not None:
            archive_details["open_shipment"] = {
                "id": open_shipment.id,
                "code": open_shipment.code,
                "status": open_shipment.status,
            }
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="truck.archived",
                record_type="truck",
                record_id=str(archived.id),
                admin_id=admin_id,
                company_id=company_id,
                details=archive_details,
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_truck_response(archived)


def restore_truck(
    session: Session,
    *,
    company_id: int,
    truck_id: int,
    admin_id: int,
) -> TruckResponse:
    """Restore an archived truck (fails with 409 ALREADY_EXISTS if plate is taken)."""
    _require_company(session, company_id)
    try:
        current = truck_repository.lock_truck_for_update(
            session, company_id=company_id, truck_id=truck_id
        )
        if current is None:
            raise NotFoundError("Truck not found")
        if current.archived_at is None:
            raise InvalidTransitionError("Truck is already active")

        now = datetime.now(UTC)
        restored = truck_repository.restore_truck(
            session,
            company_id=company_id,
            truck_id=truck_id,
            now=now,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="truck.restored",
                record_type="truck",
                record_id=str(restored.id),
                admin_id=admin_id,
                company_id=company_id,
                details={"plate": restored.plate},
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_truck_response(restored)
