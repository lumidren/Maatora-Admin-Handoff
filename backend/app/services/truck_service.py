"""Layer-3 service for per-company truck management (P005, P013)."""

from datetime import UTC, datetime
from typing import Any

from app.core.errors import (
    ConfirmRequiredError,
    DeviceInstalledError,
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
)
from app.repositories.protocols import (
    CompanyRepository,
    InstallationRepository,
    ShipmentRepository,
    TruckRepository,
    UnitOfWork,
)
from app.schemas.activity_schemas import ActivityEntryCreate, build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.shipment_schemas import OpenShipmentSummary
from app.schemas.truck_schemas import TruckCreate, TruckRecord, TruckResponse, TruckUpdate
from app.services.activity_service import ActivityService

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


class TruckService:
    """Business rules for a company's trucks (P005)."""

    def __init__(
        self,
        *,
        uow: UnitOfWork,
        companies: CompanyRepository,
        installations: InstallationRepository,
        shipments: ShipmentRepository,
        trucks: TruckRepository,
        activity: ActivityService,
    ) -> None:
        self._uow = uow
        self._companies = companies
        self._installations = installations
        self._shipments = shipments
        self._trucks = trucks
        self._activity = activity

    def _require_company(self, company_id: int) -> None:
        if self._companies.get_company_by_id(company_id) is None:
            raise NotFoundError("Company not found")

    def _has_active_device_installation(self, truck_id: int) -> bool:
        """Return True if ``truck_id`` currently has an active installed device (P005 rule 6)."""
        return self._installations.get_active_by_truck(truck_id) is not None

    def _find_open_shipment_for_truck(self, truck_id: int) -> OpenShipmentSummary | None:
        """Return the Planned/In Progress shipment holding ``truck_id``, if any (P005 rule 4)."""
        return self._shipments.find_open_shipment_for_truck(truck_id)

    def list_trucks(
        self,
        *,
        company_id: int,
        search: str | None = None,
        show_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[TruckResponse]:
        """Return paginated trucks for one company."""
        self._require_company(company_id)
        records, total = self._trucks.list_trucks(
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
        self,
        *,
        company_id: int,
        payload: TruckCreate,
        admin_id: int,
    ) -> TruckResponse:
        """Create a truck under ``company_id`` and log ``truck.created`` atomically."""
        self._require_company(company_id)
        try:
            created = self._trucks.create_truck(
                company_id=company_id,
                plate=payload.plate,
                model=payload.model,
                note=payload.note,
            )
            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_truck_response(created)

    def update_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        payload: TruckUpdate,
        admin_id: int,
    ) -> TruckResponse:
        """Update an active truck with optimistic ``version`` locking and field-diff logging."""
        self._require_company(company_id)
        try:
            current = self._trucks.lock_truck_for_update(company_id=company_id, truck_id=truck_id)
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
                self._uow.rollback()
                return _to_truck_response(current)

            now = datetime.now(UTC)
            updated = self._trucks.update_truck_with_version(
                company_id=company_id,
                truck_id=truck_id,
                expected_version=payload.version,
                updates=updates,
                now=now,
            )

            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_truck_response(updated)

    def archive_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        admin_id: int,
        confirm: bool = False,
    ) -> TruckResponse:
        """Soft-delete (archive) a truck with installed-device and active-shipment guard hooks."""
        self._require_company(company_id)
        try:
            current = self._trucks.lock_truck_for_update(company_id=company_id, truck_id=truck_id)
            if current is None:
                raise NotFoundError("Truck not found")
            if current.archived_at is not None:
                raise InvalidTransitionError("Truck is already archived")

            if self._has_active_device_installation(truck_id):
                raise DeviceInstalledError(
                    "Remove the installed device before deleting this truck."
                )

            open_shipment = self._find_open_shipment_for_truck(truck_id)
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
            archived = self._trucks.archive_truck(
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
            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_truck_response(archived)

    def restore_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        admin_id: int,
    ) -> TruckResponse:
        """Restore an archived truck (fails with 409 ALREADY_EXISTS if plate is taken)."""
        self._require_company(company_id)
        try:
            current = self._trucks.lock_truck_for_update(company_id=company_id, truck_id=truck_id)
            if current is None:
                raise NotFoundError("Truck not found")
            if current.archived_at is None:
                raise InvalidTransitionError("Truck is already active")

            now = datetime.now(UTC)
            restored = self._trucks.restore_truck(
                company_id=company_id,
                truck_id=truck_id,
                now=now,
            )
            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_truck_response(restored)
