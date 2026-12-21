"""Layer-3 service for shipment creation, editing, listing, and Draft <-> Planned transitions."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.core.errors import (
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.protocols import (
    CompanyRepository,
    DriverRepository,
    ShipmentRepository,
    TruckRepository,
    UnitOfWork,
)
from app.schemas.activity_schemas import ActivityEntryCreate, build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.shipment_schemas import (
    ShipmentCreate,
    ShipmentRecord,
    ShipmentResponse,
    ShipmentStatus,
    ShipmentStatusFilter,
    ShipmentTransitionRequest,
    ShipmentUpdate,
)
from app.services.activity_service import ActivityService

_INACTIVE_COMPANY_WARNING = (
    "This company is inactive. Activate the company before planning this shipment."
)
_EDITABLE_FIELDS: tuple[str, ...] = (
    "company_id",
    "truck_id",
    "driver_id",
    "origin",
    "destination",
    "temp_min_c",
    "temp_max_c",
    "planned_start",
    "planned_end",
)
_PLANNED_REQUIRED_FIELDS: tuple[str, ...] = (
    "company_id",
    "truck_id",
    "driver_id",
    "origin",
    "destination",
    "temp_min_c",
    "temp_max_c",
    "planned_start",
    "planned_end",
)


def _to_shipment_response(
    record: ShipmentRecord,
    *,
    warning: str | None = None,
) -> ShipmentResponse:
    return ShipmentResponse(
        id=record.id,
        code=record.code,
        status=record.status,
        company_id=record.company_id,
        company_name=record.company_name,
        company_is_active=record.company_is_active,
        truck_id=record.truck_id,
        truck_plate=record.truck_plate,
        truck_archived=record.truck_archived,
        driver_id=record.driver_id,
        driver_name=record.driver_name,
        driver_archived=record.driver_archived,
        device_id=record.device_id,
        device_code=record.device_code,
        origin=record.origin,
        destination=record.destination,
        temp_min_c=record.temp_min_c,
        temp_max_c=record.temp_max_c,
        planned_start=record.planned_start,
        planned_end=record.planned_end,
        actual_start=record.actual_start,
        actual_end=record.actual_end,
        cancel_reason=record.cancel_reason,
        cancelled_by=record.cancelled_by,
        cancelled_by_name=record.cancelled_by_name,
        cancelled_at=record.cancelled_at,
        warning=warning,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


_SWAP_ONLY_FIELDS: frozenset[str] = frozenset({"truck_id", "driver_id"})
_ALLOWED_TRANSITIONS: frozenset[tuple[ShipmentStatus, ShipmentStatus]] = frozenset(
    {
        ("draft", "planned"),
        ("draft", "cancelled"),
        ("planned", "draft"),
        ("planned", "in_progress"),
        ("planned", "cancelled"),
        ("in_progress", "completed"),
        ("in_progress", "cancelled"),
    }
)


class ShipmentService:
    """Business rules for shipments and their status changes (P011)."""

    def __init__(
        self,
        *,
        uow: UnitOfWork,
        companies: CompanyRepository,
        drivers: DriverRepository,
        shipments: ShipmentRepository,
        trucks: TruckRepository,
        activity: ActivityService,
    ) -> None:
        self._uow = uow
        self._companies = companies
        self._drivers = drivers
        self._shipments = shipments
        self._trucks = trucks
        self._activity = activity

    def _validate_shipment_state(
        self,
        *,
        target_status: ShipmentStatus,
        company_id: int | None,
        truck_id: int | None,
        driver_id: int | None,
        origin: str | None,
        destination: str | None,
        temp_min_c: Decimal | None,
        temp_max_c: Decimal | None,
        planned_start: datetime | None,
        planned_end: datetime | None,
        check_truck_active: bool,
        check_driver_active: bool,
        require_active_company: bool,
    ) -> str | None:
        """Validate cross-field, company, truck, and driver rules under FOR SHARE locks."""
        if company_id is None and (truck_id is not None or driver_id is not None):
            raise ValidationFailedError(
                "A shipment without a company cannot have a truck or driver"
            )
        if temp_min_c is not None and temp_max_c is not None and temp_min_c > temp_max_c:
            raise ValidationFailedError("Minimum temperature cannot be above maximum temperature")
        if planned_start is not None and planned_end is not None and planned_end <= planned_start:
            raise ValidationFailedError("Planned end time must be after planned start time")

        if target_status == "planned":
            values = {
                "company_id": company_id,
                "truck_id": truck_id,
                "driver_id": driver_id,
                "origin": origin,
                "destination": destination,
                "temp_min_c": temp_min_c,
                "temp_max_c": temp_max_c,
                "planned_start": planned_start,
                "planned_end": planned_end,
            }
            missing = [name for name in _PLANNED_REQUIRED_FIELDS if values[name] is None]
            if missing:
                raise ValidationFailedError(
                    "Planned shipments require all fields",
                    details=[
                        {
                            "loc": ["body", name],
                            "msg": "Field is required for Planned",
                            "type": "missing",
                        }
                        for name in missing
                    ],
                )

        # Deterministic FOR SHARE lock order: company -> truck -> driver (prevents TOCTOU races)
        warning: str | None = None
        if company_id is not None:
            company = self._companies.lock_company_for_share(company_id)
            if company is None:
                raise NotFoundError("Company not found")
            if not company.is_active:
                if require_active_company:
                    raise InvalidTransitionError(
                        "An inactive company cannot have Planned shipments. Activate it first."
                    )
                if target_status == "draft":
                    warning = _INACTIVE_COMPANY_WARNING

        if truck_id is not None:
            assert company_id is not None
            truck = self._trucks.lock_truck_for_share(company_id=company_id, truck_id=truck_id)
            if truck is None:
                raise ValidationFailedError(
                    "Selected truck does not belong to this company",
                    details={"field": "truck_id"},
                )
            if check_truck_active and truck.archived_at is not None:
                raise InvalidTransitionError("Cannot assign an archived truck to a shipment")

        if driver_id is not None:
            assert company_id is not None
            driver = self._drivers.lock_driver_for_share(company_id=company_id, driver_id=driver_id)
            if driver is None:
                raise ValidationFailedError(
                    "Selected driver does not belong to this company",
                    details={"field": "driver_id"},
                )
            if check_driver_active and driver.archived_at is not None:
                raise InvalidTransitionError("Cannot assign an archived driver to a shipment")

        return warning

    def list_shipments(
        self,
        *,
        company_id: int | None = None,
        status: ShipmentStatusFilter = "all",
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[ShipmentResponse]:
        """List shipments newest-first (all or scoped to one company)."""
        if company_id is not None and self._companies.get_company_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        records, total = self._shipments.list_shipments(
            company_id=company_id,
            status=status,
            search=search,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse[ShipmentResponse](
            items=[_to_shipment_response(row) for row in records],
            total=total,
            page=page,
            page_size=page_size,
        )

    def get_shipment(self, *, shipment_id: int) -> ShipmentResponse:
        """Fetch one shipment by ID or raise 404."""
        record = self._shipments.get_shipment_by_id(shipment_id)
        if record is None:
            raise NotFoundError("Shipment not found")
        return _to_shipment_response(record)

    def create_shipment(
        self,
        *,
        payload: ShipmentCreate,
        admin_id: int,
    ) -> ShipmentResponse:
        """Create a Draft or Planned shipment and log ``shipment.created`` atomically."""
        try:
            warning = self._validate_shipment_state(
                target_status=payload.status,
                company_id=payload.company_id,
                truck_id=payload.truck_id,
                driver_id=payload.driver_id,
                origin=payload.origin,
                destination=payload.destination,
                temp_min_c=payload.temp_min_c,
                temp_max_c=payload.temp_max_c,
                planned_start=payload.planned_start,
                planned_end=payload.planned_end,
                check_truck_active=True,
                check_driver_active=True,
                require_active_company=(payload.status == "planned"),
            )
            created = self._shipments.create_shipment(
                status=payload.status,
                company_id=payload.company_id,
                truck_id=payload.truck_id,
                driver_id=payload.driver_id,
                origin=payload.origin,
                destination=payload.destination,
                temp_min_c=payload.temp_min_c,
                temp_max_c=payload.temp_max_c,
                planned_start=payload.planned_start,
                planned_end=payload.planned_end,
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="shipment.created",
                    record_type="shipment",
                    record_id=str(created.id),
                    admin_id=admin_id,
                    company_id=created.company_id,
                    details={
                        "code": created.code,
                        "status": created.status,
                        "truck_id": created.truck_id,
                        "driver_id": created.driver_id,
                        "origin": created.origin,
                        "destination": created.destination,
                    },
                ),
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_shipment_response(created, warning=warning)

    def update_shipment(
        self,
        *,
        shipment_id: int,
        payload: ShipmentUpdate,
        admin_id: int,
    ) -> ShipmentResponse:
        """Edit a Draft/Planned shipment or swap truck/driver on an In Progress shipment."""
        try:
            current = self._shipments.lock_shipment_for_update(shipment_id)
            if current is None:
                raise NotFoundError("Shipment not found")
            if current.version != payload.version:
                raise EditConflictError()
            if current.status not in ("draft", "planned", "in_progress"):
                raise InvalidTransitionError(
                    f"Shipments in status {current.status!r} cannot be edited."
                )

            provided = payload.model_fields_set - {"version"}
            if current.status == "in_progress":
                disallowed = provided - _SWAP_ONLY_FIELDS
                if disallowed:
                    raise InvalidTransitionError(
                        "Only the truck or driver can be swapped while a shipment is In Progress.",
                        details={"disallowed_fields": sorted(disallowed)},
                    )

            updates: dict[str, Any] = {
                field_name: getattr(payload, field_name)
                for field_name in provided
                if field_name in _EDITABLE_FIELDS
            }

            if current.status == "in_progress" and (
                ("truck_id" in updates and updates["truck_id"] is None)
                or ("driver_id" in updates and updates["driver_id"] is None)
            ):
                raise ValidationFailedError(
                    "Truck and driver cannot be cleared while a shipment is In Progress."
                )

            # Changing company clears truck/driver unless new ones are supplied (P008 rule 2)
            company_changed = (
                "company_id" in updates and updates["company_id"] != current.company_id
            )
            if company_changed:
                if "truck_id" not in updates:
                    updates["truck_id"] = None
                if "driver_id" not in updates:
                    updates["driver_id"] = None

            merged = {
                field: updates.get(field, getattr(current, field)) for field in _EDITABLE_FIELDS
            }
            truck_changed = "truck_id" in updates and updates["truck_id"] != current.truck_id
            driver_changed = "driver_id" in updates and updates["driver_id"] != current.driver_id

            warning = self._validate_shipment_state(
                target_status=current.status,
                company_id=merged["company_id"],
                truck_id=merged["truck_id"],
                driver_id=merged["driver_id"],
                origin=merged["origin"],
                destination=merged["destination"],
                temp_min_c=merged["temp_min_c"],
                temp_max_c=merged["temp_max_c"],
                planned_start=merged["planned_start"],
                planned_end=merged["planned_end"],
                check_truck_active=truck_changed,
                check_driver_active=driver_changed,
                require_active_company=(current.status == "planned" and company_changed),
            )

            before_map = {field: getattr(current, field) for field in _EDITABLE_FIELDS}
            diff = build_field_diff(before_map, merged)
            if not diff:
                self._uow.rollback()
                return _to_shipment_response(current, warning=warning)

            now = datetime.now(UTC)
            updated = self._shipments.update_shipment_with_version(
                shipment_id=shipment_id,
                expected_version=payload.version,
                updates=updates,
                now=now,
                effective_truck_id=merged["truck_id"],
                effective_driver_id=merged["driver_id"],
            )

            after_map = {field: getattr(updated, field) for field in _EDITABLE_FIELDS}
            diff = build_field_diff(before_map, after_map)

            self._activity.record_activity(
                ActivityEntryCreate(
                    action="shipment.updated",
                    record_type="shipment",
                    record_id=str(updated.id),
                    admin_id=admin_id,
                    company_id=updated.company_id,
                    details={"changes": diff},
                ),
                occurred_at=now,
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_shipment_response(updated, warning=warning)

    def transition_shipment(
        self,
        *,
        shipment_id: int,
        payload: ShipmentTransitionRequest,
        admin_id: int,
    ) -> ShipmentResponse:
        """Move a shipment along allowed P008 rule 5 transitions with atomic audit logging."""
        try:
            current = self._shipments.lock_shipment_for_update(shipment_id)
            if current is None:
                raise NotFoundError("Shipment not found")
            if current.version != payload.version:
                raise EditConflictError()

            pair = (current.status, payload.to)
            if pair not in _ALLOWED_TRANSITIONS:
                raise InvalidTransitionError(
                    f"Cannot transition shipment from {current.status!r} to {payload.to!r}"
                )

            now = datetime.now(UTC)
            warning: str | None = None
            updates: dict[str, Any] = {"status": payload.to}

            if payload.to == "planned":
                warning = self._validate_shipment_state(
                    target_status="planned",
                    company_id=current.company_id,
                    truck_id=current.truck_id,
                    driver_id=current.driver_id,
                    origin=current.origin,
                    destination=current.destination,
                    temp_min_c=current.temp_min_c,
                    temp_max_c=current.temp_max_c,
                    planned_start=current.planned_start,
                    planned_end=current.planned_end,
                    check_truck_active=True,
                    check_driver_active=True,
                    require_active_company=True,
                )
            elif payload.to == "in_progress":
                # Lock truck then driver FOR SHARE to prevent TOCTOU race with archive (P008 rule 8)
                assert current.company_id is not None
                assert current.truck_id is not None
                assert current.driver_id is not None
                truck = self._trucks.lock_truck_for_share(
                    company_id=current.company_id, truck_id=current.truck_id
                )
                if truck is None or truck.archived_at is not None:
                    plate = truck.plate if truck is not None else (current.truck_plate or "")
                    raise InvalidTransitionError(
                        f"Cannot start shipment: truck {plate} is archived. "
                        "Swap the truck or cancel the shipment.",
                        details={"field": "truck_id", "truck_plate": plate},
                    )
                driver = self._drivers.lock_driver_for_share(
                    company_id=current.company_id, driver_id=current.driver_id
                )
                if driver is None or driver.archived_at is not None:
                    name = driver.full_name if driver is not None else (current.driver_name or "")
                    raise InvalidTransitionError(
                        f"Cannot start shipment: driver {name} is archived. "
                        "Swap the driver or cancel the shipment.",
                        details={"field": "driver_id", "driver_name": name},
                    )
                updates["actual_start"] = now
            elif payload.to == "completed":
                actual_end = (
                    max(now, current.actual_start) if current.actual_start is not None else now
                )
                updates["actual_end"] = actual_end
            elif payload.to == "cancelled":
                assert payload.reason is not None
                updates["cancel_reason"] = payload.reason
                updates["cancelled_by"] = admin_id
                updates["cancelled_at"] = now

            updated = self._shipments.update_shipment_with_version(
                shipment_id=shipment_id,
                expected_version=payload.version,
                updates=updates,
                now=now,
                effective_truck_id=current.truck_id,
                effective_driver_id=current.driver_id,
            )

            if payload.to == "cancelled":
                action = "shipment.cancelled"
                details: dict[str, Any] = {
                    "code": updated.code,
                    "old_status": current.status,
                    "new_status": updated.status,
                    "reason": payload.reason,
                }
            else:
                action = "shipment.status_changed"
                details = {
                    "code": updated.code,
                    "old_status": current.status,
                    "new_status": updated.status,
                }

            self._activity.record_activity(
                ActivityEntryCreate(
                    action=action,
                    record_type="shipment",
                    record_id=str(updated.id),
                    admin_id=admin_id,
                    company_id=updated.company_id,
                    details=details,
                ),
                occurred_at=now,
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_shipment_response(updated, warning=warning)
