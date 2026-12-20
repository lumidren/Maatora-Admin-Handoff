"""Company drivers service with constructor DI (P006)."""

from datetime import UTC, datetime
from typing import Any

from app.core.errors import (
    ConfirmRequiredError,
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
)
from app.repositories.protocols import CompanyRepository, DriverRepository, ShipmentRepository
from app.schemas.activity_schemas import build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.driver_schemas import DriverCreate, DriverRecord, DriverResponse, DriverUpdate
from app.services.activity_service import ActivityService


def _to_response(rec: DriverRecord) -> DriverResponse:
    return DriverResponse(
        id=rec.id,
        company_id=rec.company_id,
        full_name=rec.full_name,
        phone=rec.phone,
        archived_at=rec.archived_at,
        version=rec.version,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


class DriverService:
    """Service layer for company drivers."""

    def __init__(
        self,
        driver_repo: DriverRepository,
        company_repo: CompanyRepository,
        shipment_repo: ShipmentRepository,
        activity_service: ActivityService,
    ) -> None:
        self._driver_repo = driver_repo
        self._company_repo = company_repo
        self._shipment_repo = shipment_repo
        self._activity = activity_service

    def create_driver(
        self, *, company_id: int, payload: DriverCreate, admin_id: int
    ) -> DriverResponse:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        now = datetime.now(UTC)
        rec = self._driver_repo.create_driver(
            company_id=company_id,
            full_name=payload.full_name,
            phone=payload.phone,
            now=now,
        )
        self._activity.log(
            action="driver.created",
            record_type="driver",
            record_id=rec.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"full_name": rec.full_name, "phone": rec.phone},
            occurred_at=now,
        )
        return _to_response(rec)

    def get_driver(self, *, company_id: int, driver_id: int) -> DriverResponse:
        rec = self._driver_repo.get_by_id(company_id=company_id, driver_id=driver_id)
        if rec is None:
            raise NotFoundError("Driver not found")
        return _to_response(rec)

    def list_drivers(
        self,
        *,
        company_id: int,
        search: str | None = None,
        include_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[DriverResponse]:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        rows, total = self._driver_repo.list_drivers(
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

    def update_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        payload: DriverUpdate,
        admin_id: int,
    ) -> DriverResponse:
        existing = self._driver_repo.get_by_id(company_id=company_id, driver_id=driver_id)
        if existing is None:
            raise NotFoundError("Driver not found")
        if existing.version != payload.version:
            raise EditConflictError()
        fields = payload.model_fields_set - {"version"}
        updates: dict[str, Any] = {f: getattr(payload, f) for f in fields}
        before = {f: getattr(existing, f) for f in updates}
        diff = build_field_diff(before, updates)
        if not diff:
            return _to_response(existing)
        now = datetime.now(UTC)
        updated = self._driver_repo.update_driver(
            company_id=company_id,
            driver_id=driver_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        self._activity.log(
            action="driver.updated",
            record_type="driver",
            record_id=updated.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"changes": diff},
            occurred_at=now,
        )
        return _to_response(updated)

    def archive_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        version: int,
        confirm: bool,
        admin_id: int,
    ) -> DriverResponse:
        existing = self._driver_repo.get_by_id(company_id=company_id, driver_id=driver_id)
        if existing is None:
            raise NotFoundError("Driver not found")
        if existing.archived_at is not None:
            raise InvalidTransitionError("Driver is already archived")
        open_shipment = self._shipment_repo.find_open_shipment_for_driver(driver_id)
        if open_shipment is not None and not confirm:
            raise ConfirmRequiredError(
                f"This driver is on {open_shipment.status} shipment {open_shipment.code}. "
                "Confirm to archive anyway.",
                details={
                    "shipment_id": open_shipment.id,
                    "shipment_code": open_shipment.code,
                    "shipment_status": open_shipment.status,
                },
            )
        now = datetime.now(UTC)
        archived = self._driver_repo.archive_driver(
            company_id=company_id,
            driver_id=driver_id,
            expected_version=version,
            admin_id=admin_id,
            now=now,
        )
        self._activity.log(
            action="driver.archived",
            record_type="driver",
            record_id=archived.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"full_name": archived.full_name},
            occurred_at=now,
        )
        return _to_response(archived)

    def restore_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        version: int,
        admin_id: int,
    ) -> DriverResponse:
        existing = self._driver_repo.get_by_id(company_id=company_id, driver_id=driver_id)
        if existing is None:
            raise NotFoundError("Driver not found")
        if existing.archived_at is None:
            raise InvalidTransitionError("Driver is already active")
        now = datetime.now(UTC)
        restored = self._driver_repo.restore_driver(
            company_id=company_id,
            driver_id=driver_id,
            expected_version=version,
            now=now,
        )
        self._activity.log(
            action="driver.restored",
            record_type="driver",
            record_id=restored.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"full_name": restored.full_name},
            occurred_at=now,
        )
        return _to_response(restored)
