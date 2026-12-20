"""Shipments lifecycle service with constructor DI (P008, T012, T013)."""

from datetime import UTC, datetime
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
)
from app.schemas.activity_schemas import build_field_diff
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

_ALLOWED_TRANSITIONS: dict[ShipmentStatus, frozenset[ShipmentStatus]] = {
    "draft": frozenset({"planned", "cancelled"}),
    "planned": frozenset({"in_progress", "cancelled"}),
    "in_progress": frozenset({"completed", "cancelled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}


def _to_response(rec: ShipmentRecord, *, warning: str | None = None) -> ShipmentResponse:
    return ShipmentResponse(**rec.model_dump(), warning=warning)


class ShipmentService:
    """Service layer for Draft/Planned/In Progress/Completed/Cancelled shipments."""

    def __init__(
        self,
        shipment_repo: ShipmentRepository,
        company_repo: CompanyRepository,
        truck_repo: TruckRepository,
        driver_repo: DriverRepository,
        activity_service: ActivityService,
    ) -> None:
        self._shipment_repo = shipment_repo
        self._company_repo = company_repo
        self._truck_repo = truck_repo
        self._driver_repo = driver_repo
        self._activity = activity_service

    def _validate_references(
        self,
        *,
        status: ShipmentStatus,
        company_id: int | None,
        truck_id: int | None,
        driver_id: int | None,
        allow_archived_truck_id: int | None = None,
        allow_archived_driver_id: int | None = None,
    ) -> str | None:
        warning: str | None = None
        if company_id is None:
            if truck_id is not None or driver_id is not None:
                raise ValidationFailedError(
                    "A shipment without a company cannot have a truck or driver"
                )
            return None

        company = self._company_repo.get_by_id(company_id)
        if company is None:
            raise NotFoundError("Company not found")
        if not company.is_active:
            if status == "draft":
                warning = f"Company '{company.name}' is currently inactive."
            else:
                raise ValidationFailedError(
                    f"Company '{company.name}' is inactive and cannot have a Planned or "
                    "In Progress shipment"
                )

        if truck_id is not None:
            truck = self._truck_repo.get_by_id(company_id=company_id, truck_id=truck_id)
            if truck is None:
                raise ValidationFailedError("Truck does not belong to the selected company")
            if truck.archived_at is not None and truck.id != allow_archived_truck_id:
                raise ValidationFailedError("Cannot assign an archived truck to a shipment")

        if driver_id is not None:
            driver = self._driver_repo.get_by_id(company_id=company_id, driver_id=driver_id)
            if driver is None:
                raise ValidationFailedError("Driver does not belong to the selected company")
            if driver.archived_at is not None and driver.id != allow_archived_driver_id:
                raise ValidationFailedError("Cannot assign an archived driver to a shipment")

        return warning

    def _validate_planned_completeness(self, data: dict[str, Any]) -> None:
        missing = [f for f in _PLANNED_REQUIRED_FIELDS if data.get(f) is None]
        if missing:
            raise ValidationFailedError(
                "Missing required fields for a Planned shipment",
                details=[
                    {"loc": ["body", field], "msg": "Field is required", "type": "missing"}
                    for field in missing
                ],
            )
        if data["temp_min_c"] > data["temp_max_c"]:
            raise ValidationFailedError("Minimum temperature cannot be above maximum temperature")
        if data["planned_end"] <= data["planned_start"]:
            raise ValidationFailedError("Planned end time must be after planned start time")

    def create_shipment(self, *, payload: ShipmentCreate, admin_id: int) -> ShipmentResponse:
        if payload.status == "planned":
            self._validate_planned_completeness(payload.model_dump())

        warning = self._validate_references(
            status=payload.status,
            company_id=payload.company_id,
            truck_id=payload.truck_id,
            driver_id=payload.driver_id,
        )
        now = datetime.now(UTC)
        rec = self._shipment_repo.create_shipment(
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
            now=now,
        )
        self._activity.log(
            action="shipment.created",
            record_type="shipment",
            record_id=rec.id,
            admin_id=admin_id,
            company_id=rec.company_id,
            details={"code": rec.code, "status": rec.status},
            occurred_at=now,
        )
        return _to_response(rec, warning=warning)

    def get_shipment(self, shipment_id: int) -> ShipmentResponse:
        rec = self._shipment_repo.get_by_id(shipment_id)
        if rec is None:
            raise NotFoundError("Shipment not found")
        return _to_response(rec)

    def list_shipments(
        self,
        *,
        company_id: int | None = None,
        status: ShipmentStatusFilter = "all",
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[ShipmentResponse]:
        rows, total = self._shipment_repo.list_shipments(
            company_id=company_id,
            status=status,
            search=search,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse(
            items=[_to_response(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    def update_shipment(
        self, *, shipment_id: int, payload: ShipmentUpdate, admin_id: int
    ) -> ShipmentResponse:
        existing = self._shipment_repo.get_by_id(shipment_id)
        if existing is None:
            raise NotFoundError("Shipment not found")
        if existing.version != payload.version:
            raise EditConflictError()
        if existing.status in {"completed", "cancelled"}:
            raise InvalidTransitionError("Completed or cancelled shipments cannot be edited")

        fields = payload.model_fields_set - {"version"}
        if existing.status == "in_progress":
            disallowed = fields - {"truck_id", "driver_id"}
            if disallowed:
                raise InvalidTransitionError(
                    "Only truck or driver swaps are allowed while a shipment is In Progress"
                )

        updates: dict[str, Any] = {f: getattr(payload, f) for f in fields}
        if "company_id" in updates and updates["company_id"] != existing.company_id:
            if "truck_id" not in updates:
                updates["truck_id"] = None
            if "driver_id" not in updates:
                updates["driver_id"] = None

        merged: dict[str, Any] = {
            "company_id": updates.get("company_id", existing.company_id),
            "truck_id": updates.get("truck_id", existing.truck_id),
            "driver_id": updates.get("driver_id", existing.driver_id),
            "origin": updates.get("origin", existing.origin),
            "destination": updates.get("destination", existing.destination),
            "temp_min_c": updates.get("temp_min_c", existing.temp_min_c),
            "temp_max_c": updates.get("temp_max_c", existing.temp_max_c),
            "planned_start": updates.get("planned_start", existing.planned_start),
            "planned_end": updates.get("planned_end", existing.planned_end),
        }

        if existing.status in {"planned", "in_progress"}:
            self._validate_planned_completeness(merged)
        else:
            if (
                merged["temp_min_c"] is not None
                and merged["temp_max_c"] is not None
                and merged["temp_min_c"] > merged["temp_max_c"]
            ):
                raise ValidationFailedError(
                    "Minimum temperature cannot be above maximum temperature"
                )
            if (
                merged["planned_start"] is not None
                and merged["planned_end"] is not None
                and merged["planned_end"] <= merged["planned_start"]
            ):
                raise ValidationFailedError("Planned end time must be after planned start time")

        warning = self._validate_references(
            status=existing.status,
            company_id=merged["company_id"],
            truck_id=merged["truck_id"],
            driver_id=merged["driver_id"],
            allow_archived_truck_id=existing.truck_id,
            allow_archived_driver_id=existing.driver_id,
        )

        before = {f: getattr(existing, f) for f in updates}
        diff = build_field_diff(before, updates)
        if not diff:
            return _to_response(existing, warning=warning)

        now = datetime.now(UTC)
        updated = self._shipment_repo.update_shipment(
            shipment_id=shipment_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        self._activity.log(
            action="shipment.updated",
            record_type="shipment",
            record_id=updated.id,
            admin_id=admin_id,
            company_id=updated.company_id,
            details={"code": updated.code, "changes": diff},
            occurred_at=now,
        )
        return _to_response(updated, warning=warning)

    def transition_shipment(
        self,
        *,
        shipment_id: int,
        payload: ShipmentTransitionRequest,
        admin_id: int,
    ) -> ShipmentResponse:
        existing = self._shipment_repo.get_by_id(shipment_id)
        if existing is None:
            raise NotFoundError("Shipment not found")
        if payload.to not in _ALLOWED_TRANSITIONS[existing.status]:
            raise InvalidTransitionError(
                f"Cannot transition shipment from '{existing.status}' to '{payload.to}'"
            )

        now = datetime.now(UTC)
        updates: dict[str, Any] = {"status": payload.to}
        if payload.to == "planned":
            self._validate_planned_completeness(existing.model_dump())
            self._validate_references(
                status="planned",
                company_id=existing.company_id,
                truck_id=existing.truck_id,
                driver_id=existing.driver_id,
            )
        elif payload.to == "in_progress":
            self._validate_planned_completeness(existing.model_dump())
            self._validate_references(
                status="in_progress",
                company_id=existing.company_id,
                truck_id=existing.truck_id,
                driver_id=existing.driver_id,
            )
            updates["actual_start"] = now
        elif payload.to == "completed":
            updates["actual_end"] = now
        elif payload.to == "cancelled":
            updates["cancel_reason"] = payload.reason
            updates["cancelled_by"] = admin_id
            updates["cancelled_at"] = now

        updated = self._shipment_repo.update_shipment(
            shipment_id=shipment_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        self._activity.log(
            action=f"shipment.{payload.to}",
            record_type="shipment",
            record_id=updated.id,
            admin_id=admin_id,
            company_id=updated.company_id,
            details={
                "code": updated.code,
                "from": existing.status,
                "to": payload.to,
                **({"reason": payload.reason} if payload.reason else {}),
            },
            occurred_at=now,
        )
        return _to_response(updated)
