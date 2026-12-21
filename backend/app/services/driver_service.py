"""Layer-3 service for per-company driver management (P006, P013)."""

from datetime import UTC, datetime
from typing import Any

from app.core.errors import (
    ConfirmRequiredError,
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
)
from app.repositories.protocols import (
    CompanyRepository,
    DriverRepository,
    ShipmentRepository,
    UnitOfWork,
)
from app.schemas.activity_schemas import ActivityEntryCreate, build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.driver_schemas import DriverCreate, DriverRecord, DriverResponse, DriverUpdate
from app.schemas.shipment_schemas import OpenShipmentSummary
from app.services.activity_service import ActivityService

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


class DriverService:
    """Business rules for a company's drivers (P006)."""

    def __init__(
        self,
        *,
        uow: UnitOfWork,
        companies: CompanyRepository,
        drivers: DriverRepository,
        shipments: ShipmentRepository,
        activity: ActivityService,
    ) -> None:
        self._uow = uow
        self._companies = companies
        self._drivers = drivers
        self._shipments = shipments
        self._activity = activity

    def _require_company(self, company_id: int) -> None:
        if self._companies.get_company_by_id(company_id) is None:
            raise NotFoundError("Company not found")

    def _find_open_shipment_for_driver(self, driver_id: int) -> OpenShipmentSummary | None:
        """Return the Planned/In Progress shipment holding ``driver_id``, if any (P006 rule 4)."""
        return self._shipments.find_open_shipment_for_driver(driver_id)

    def list_drivers(
        self,
        *,
        company_id: int,
        search: str | None = None,
        show_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[DriverResponse]:
        """Return paginated drivers for one company ordered A-Z by full_name."""
        self._require_company(company_id)
        records, total = self._drivers.list_drivers(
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
        self,
        *,
        company_id: int,
        payload: DriverCreate,
        admin_id: int,
    ) -> DriverResponse:
        """Create a driver under ``company_id`` and log ``driver.created`` atomically."""
        self._require_company(company_id)
        try:
            created = self._drivers.create_driver(
                company_id=company_id,
                full_name=payload.full_name,
                phone=payload.phone,
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="driver.created",
                    record_type="driver",
                    record_id=str(created.id),
                    admin_id=admin_id,
                    company_id=company_id,
                    details={"full_name": created.full_name, "phone": created.phone},
                ),
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_driver_response(created)

    def update_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        payload: DriverUpdate,
        admin_id: int,
    ) -> DriverResponse:
        """Update an active driver with optimistic ``version`` locking and field-diff logging."""
        self._require_company(company_id)
        try:
            current = self._drivers.lock_driver_for_update(
                company_id=company_id, driver_id=driver_id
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
                self._uow.rollback()
                return _to_driver_response(current)

            now = datetime.now(UTC)
            updated = self._drivers.update_driver_with_version(
                company_id=company_id,
                driver_id=driver_id,
                expected_version=payload.version,
                updates=updates,
                now=now,
            )

            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_driver_response(updated)

    def archive_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        admin_id: int,
        confirm: bool = False,
    ) -> DriverResponse:
        """Soft-delete (archive) a driver with active-shipment confirmation guard hook."""
        self._require_company(company_id)
        try:
            current = self._drivers.lock_driver_for_update(
                company_id=company_id, driver_id=driver_id
            )
            if current is None:
                raise NotFoundError("Driver not found")
            if current.archived_at is not None:
                raise InvalidTransitionError("Driver is already archived")

            open_shipment = self._find_open_shipment_for_driver(driver_id)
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
            archived = self._drivers.archive_driver(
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
            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_driver_response(archived)

    def restore_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        admin_id: int,
    ) -> DriverResponse:
        """Restore an archived driver (fails with 409 ALREADY_EXISTS if phone is taken)."""
        self._require_company(company_id)
        try:
            current = self._drivers.lock_driver_for_update(
                company_id=company_id, driver_id=driver_id
            )
            if current is None:
                raise NotFoundError("Driver not found")
            if current.archived_at is None:
                raise InvalidTransitionError("Driver is already active")

            now = datetime.now(UTC)
            restored = self._drivers.restore_driver(
                company_id=company_id,
                driver_id=driver_id,
                now=now,
            )
            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_driver_response(restored)
