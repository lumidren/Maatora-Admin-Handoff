"""Company trucks service with constructor DI (P005)."""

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
)
from app.schemas.activity_schemas import build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.truck_schemas import TruckCreate, TruckRecord, TruckResponse, TruckUpdate
from app.services.activity_service import ActivityService


def _to_response(rec: TruckRecord) -> TruckResponse:
    return TruckResponse(
        id=rec.id,
        company_id=rec.company_id,
        plate=rec.plate,
        model=rec.model,
        note=rec.note,
        archived_at=rec.archived_at,
        version=rec.version,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


class TruckService:
    """Service layer for company trucks."""

    def __init__(
        self,
        truck_repo: TruckRepository,
        company_repo: CompanyRepository,
        installation_repo: InstallationRepository,
        shipment_repo: ShipmentRepository,
        activity_service: ActivityService,
    ) -> None:
        self._truck_repo = truck_repo
        self._company_repo = company_repo
        self._installation_repo = installation_repo
        self._shipment_repo = shipment_repo
        self._activity = activity_service

    def create_truck(
        self, *, company_id: int, payload: TruckCreate, admin_id: int
    ) -> TruckResponse:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        now = datetime.now(UTC)
        rec = self._truck_repo.create_truck(
            company_id=company_id,
            plate=payload.plate,
            model=payload.model,
            note=payload.note,
            now=now,
        )
        self._activity.log(
            action="truck.created",
            record_type="truck",
            record_id=rec.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"plate": rec.plate, "model": rec.model},
            occurred_at=now,
        )
        return _to_response(rec)

    def get_truck(self, *, company_id: int, truck_id: int) -> TruckResponse:
        rec = self._truck_repo.get_by_id(company_id=company_id, truck_id=truck_id)
        if rec is None:
            raise NotFoundError("Truck not found")
        return _to_response(rec)

    def list_trucks(
        self,
        *,
        company_id: int,
        search: str | None = None,
        include_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[TruckResponse]:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        rows, total = self._truck_repo.list_trucks(
            company_id=company_id,
            search=search,
            include_archived=include_archived,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse(
            items=[_to_response(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    def update_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        payload: TruckUpdate,
        admin_id: int,
    ) -> TruckResponse:
        existing = self._truck_repo.get_by_id(company_id=company_id, truck_id=truck_id)
        if existing is None:
            raise NotFoundError("Truck not found")
        if existing.version != payload.version:
            raise EditConflictError()
        fields = payload.model_fields_set - {"version"}
        updates: dict[str, Any] = {f: getattr(payload, f) for f in fields}
        before = {f: getattr(existing, f) for f in updates}
        diff = build_field_diff(before, updates)
        if not diff:
            return _to_response(existing)
        now = datetime.now(UTC)
        updated = self._truck_repo.update_truck(
            company_id=company_id,
            truck_id=truck_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        self._activity.log(
            action="truck.updated",
            record_type="truck",
            record_id=updated.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"changes": diff},
            occurred_at=now,
        )
        return _to_response(updated)

    def archive_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        version: int,
        confirm: bool,
        admin_id: int,
    ) -> TruckResponse:
        existing = self._truck_repo.get_by_id(company_id=company_id, truck_id=truck_id)
        if existing is None:
            raise NotFoundError("Truck not found")
        if existing.archived_at is not None:
            raise InvalidTransitionError("Truck is already archived")
        if self._installation_repo.get_active_by_truck(truck_id) is not None:
            raise DeviceInstalledError("Remove the installed device before archiving this truck")
        open_shipment = self._shipment_repo.find_open_shipment_for_truck(truck_id)
        if open_shipment is not None and not confirm:
            raise ConfirmRequiredError(
                f"This truck is on {open_shipment.status} shipment {open_shipment.code}. "
                "Confirm to archive it anyway.",
                details={
                    "shipment_id": open_shipment.id,
                    "shipment_code": open_shipment.code,
                    "shipment_status": open_shipment.status,
                },
            )
        now = datetime.now(UTC)
        archived = self._truck_repo.archive_truck(
            company_id=company_id,
            truck_id=truck_id,
            expected_version=version,
            admin_id=admin_id,
            now=now,
        )
        self._activity.log(
            action="truck.archived",
            record_type="truck",
            record_id=archived.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"plate": archived.plate},
            occurred_at=now,
        )
        return _to_response(archived)

    def restore_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        version: int,
        admin_id: int,
    ) -> TruckResponse:
        existing = self._truck_repo.get_by_id(company_id=company_id, truck_id=truck_id)
        if existing is None:
            raise NotFoundError("Truck not found")
        if existing.archived_at is None:
            raise InvalidTransitionError("Truck is already active")
        now = datetime.now(UTC)
        restored = self._truck_repo.restore_truck(
            company_id=company_id,
            truck_id=truck_id,
            expected_version=version,
            now=now,
        )
        self._activity.log(
            action="truck.restored",
            record_type="truck",
            record_id=restored.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"plate": restored.plate},
            occurred_at=now,
        )
        return _to_response(restored)
