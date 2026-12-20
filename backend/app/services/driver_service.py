"""Layer-3 service for per-company driver management (P006, P013)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import (
    ConfirmRequiredError,
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
)
from app.repositories import company_repository, driver_repository, shipment_repository
from app.schemas.activity_schemas import ActivityEntryCreate, build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.driver_schemas import DriverCreate, DriverRecord, DriverResponse, DriverUpdate
from app.schemas.shipment_schemas import OpenShipmentSummary
from app.services import activity_service

_DRIVER_DIFF_FIELDS: tuple[str, ...] = ("full_name", "phone")


def _to_driver_response(record: DriverRecord) -> DriverResponse:
    return DriverResponse(
        id=record.id,
        company_id=record.company_id,
        full_name=record.full_name,
        phone=record.phone,
        archived_at=record.archived_at,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _require_company(session: Session, company_id: int) -> None:
    if company_repository.get_company_by_id(session, company_id) is None:
        raise NotFoundError("Company not found")


def _find_open_shipment_for_driver(session: Session, driver_id: int) -> OpenShipmentSummary | None:
    """Return the Planned/In Progress shipment holding ``driver_id``, if any (P006 rule 4)."""
    return shipment_repository.find_open_shipment_for_driver(session, driver_id)


def list_drivers(
    session: Session,
    *,
    company_id: int,
    search: str | None = None,
    show_archived: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> PaginatedResponse[DriverResponse]:
    """Return paginated drivers for one company ordered A-Z by full_name."""
    _require_company(session, company_id)
    records, total = driver_repository.list_drivers(
        session,
        company_id=company_id,
        search=search,
        show_archived=show_archived,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[DriverResponse](
        items=[_to_driver_response(row) for row in records],
        total=total,
        page=page,
        page_size=page_size,
    )


def create_driver(
    session: Session,
    *,
    company_id: int,
    payload: DriverCreate,
    admin_id: int,
) -> DriverResponse:
    """Create a driver under ``company_id`` and log ``driver.created`` atomically."""
    _require_company(session, company_id)
    try:
        created = driver_repository.create_driver(
            session,
            company_id=company_id,
            full_name=payload.full_name,
            phone=payload.phone,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="driver.created",
                record_type="driver",
                record_id=str(created.id),
                admin_id=admin_id,
                company_id=company_id,
                details={"full_name": created.full_name, "phone": created.phone},
            ),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_driver_response(created)


def update_driver(
    session: Session,
    *,
    company_id: int,
    driver_id: int,
    payload: DriverUpdate,
    admin_id: int,
) -> DriverResponse:
    """Update an active driver with optimistic ``version`` locking and field-diff logging."""
    _require_company(session, company_id)
    try:
        current = driver_repository.lock_driver_for_update(
            session, company_id=company_id, driver_id=driver_id
        )
        if current is None:
            raise NotFoundError("Driver not found")
        if current.version != payload.version:
            raise EditConflictError()
        if current.archived_at is not None:
            raise InvalidTransitionError(
                "Archived drivers cannot be edited. Restore the driver first."
            )

        provided_fields = payload.model_fields_set - {"version"}
        updates: dict[str, Any] = {
            field_name: getattr(payload, field_name)
            for field_name in provided_fields
            if field_name in _DRIVER_DIFF_FIELDS
        }

        before_map = {field: getattr(current, field) for field in _DRIVER_DIFF_FIELDS}
        after_map = {**before_map, **updates}
        diff = build_field_diff(before_map, after_map)
        if not diff:
            session.rollback()
            return _to_driver_response(current)

        now = datetime.now(UTC)
        updated = driver_repository.update_driver_with_version(
            session,
            company_id=company_id,
            driver_id=driver_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )

        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="driver.updated",
                record_type="driver",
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
    return _to_driver_response(updated)


def archive_driver(
    session: Session,
    *,
    company_id: int,
    driver_id: int,
    admin_id: int,
    confirm: bool = False,
) -> DriverResponse:
    """Soft-delete (archive) a driver with active-shipment confirmation guard hook."""
    _require_company(session, company_id)
    try:
        current = driver_repository.lock_driver_for_update(
            session, company_id=company_id, driver_id=driver_id
        )
        if current is None:
            raise NotFoundError("Driver not found")
        if current.archived_at is not None:
            raise InvalidTransitionError("Driver is already archived")

        open_shipment = _find_open_shipment_for_driver(session, driver_id)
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
        archived = driver_repository.archive_driver(
            session,
            company_id=company_id,
            driver_id=driver_id,
            admin_id=admin_id,
            now=now,
        )
        archive_details: dict[str, Any] = {
            "full_name": archived.full_name,
            "phone": archived.phone,
            "confirmed": confirm,
        }
        if open_shipment is not None:
            archive_details["open_shipment"] = {
                "id": open_shipment.id,
                "code": open_shipment.code,
                "status": open_shipment.status,
            }
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="driver.archived",
                record_type="driver",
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
    return _to_driver_response(archived)


def restore_driver(
    session: Session,
    *,
    company_id: int,
    driver_id: int,
    admin_id: int,
) -> DriverResponse:
    """Restore an archived driver (fails with 409 ALREADY_EXISTS if phone is taken)."""
    _require_company(session, company_id)
    try:
        current = driver_repository.lock_driver_for_update(
            session, company_id=company_id, driver_id=driver_id
        )
        if current is None:
            raise NotFoundError("Driver not found")
        if current.archived_at is None:
            raise InvalidTransitionError("Driver is already active")

        now = datetime.now(UTC)
        restored = driver_repository.restore_driver(
            session,
            company_id=company_id,
            driver_id=driver_id,
            now=now,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="driver.restored",
                record_type="driver",
                record_id=str(restored.id),
                admin_id=admin_id,
                company_id=company_id,
                details={"full_name": restored.full_name, "phone": restored.phone},
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_driver_response(restored)
