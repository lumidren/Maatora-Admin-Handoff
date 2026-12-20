"""Device stock and purchases service with constructor DI (P009)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.errors import (
    DeviceInstalledError,
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.protocols import (
    AlertRepository,
    InstallationRepository,
    StockRepository,
)
from app.schemas.activity_schemas import build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.stock_schemas import (
    DeviceCreate,
    DeviceRecord,
    DeviceResponse,
    DeviceStatus,
    DeviceUpdate,
    MarkFaultRequest,
    PurchaseCreate,
    PurchaseRecord,
    PurchaseResponse,
    PurchaseUpdate,
)
from app.services.activity_service import ActivityService


def _to_purchase_response(rec: PurchaseRecord) -> PurchaseResponse:
    return PurchaseResponse(**rec.model_dump())


def _to_device_response(rec: DeviceRecord) -> DeviceResponse:
    return DeviceResponse(**rec.model_dump())


class StockService:
    """Service layer for device purchases, stock items, and fault/repair lifecycle."""

    def __init__(
        self,
        stock_repo: StockRepository,
        installation_repo: InstallationRepository,
        alert_repo: AlertRepository,
        activity_service: ActivityService,
    ) -> None:
        self._stock_repo = stock_repo
        self._installation_repo = installation_repo
        self._alert_repo = alert_repo
        self._activity = activity_service

    def create_purchase(
        self,
        *,
        payload: PurchaseCreate,
        receipt_file_id: UUID | None,
        admin_id: int,
    ) -> PurchaseResponse:
        now = datetime.now(UTC)
        rec = self._stock_repo.create_purchase(
            purchased_on=payload.purchased_on,
            model=payload.model,
            quantity=payload.quantity,
            bought_by=payload.bought_by,
            received_by=payload.received_by,
            supplier=payload.supplier,
            total_cost=payload.total_cost,
            receipt_file_id=receipt_file_id,
            now=now,
        )
        self._activity.log(
            action="purchase.created",
            record_type="purchase",
            record_id=rec.id,
            admin_id=admin_id,
            details={"model": rec.model, "quantity": rec.quantity},
            occurred_at=now,
        )
        return _to_purchase_response(rec)

    def get_purchase(self, purchase_id: int) -> PurchaseResponse:
        rec = self._stock_repo.get_purchase(purchase_id)
        if rec is None:
            raise NotFoundError("Purchase not found")
        return _to_purchase_response(rec)

    def list_purchases(
        self, *, search: str | None = None, page: int = 1, page_size: int = 25
    ) -> PaginatedResponse[PurchaseResponse]:
        rows, total = self._stock_repo.list_purchases(search=search, page=page, page_size=page_size)
        return PaginatedResponse(
            items=[_to_purchase_response(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    def update_purchase(
        self,
        *,
        purchase_id: int,
        payload: PurchaseUpdate,
        admin_id: int,
    ) -> PurchaseResponse:
        existing = self._stock_repo.get_purchase(purchase_id)
        if existing is None:
            raise NotFoundError("Purchase not found")
        if existing.version != payload.version:
            raise EditConflictError()
        fields = payload.model_fields_set - {"version"}
        updates: dict[str, Any] = {f: getattr(payload, f) for f in fields}
        if "quantity" in updates and updates["quantity"] < existing.registered_count:
            raise ValidationFailedError(
                f"Quantity cannot be below registered device count ({existing.registered_count})"
            )
        if "purchased_on" in updates:
            earliest_install = self._installation_repo.earliest_install_date_for_purchase(
                purchase_id
            )
            if earliest_install is not None and updates["purchased_on"] > earliest_install:
                raise ValidationFailedError(
                    "Purchase date cannot be after an existing installation date"
                )
        before = {f: getattr(existing, f) for f in updates}
        diff = build_field_diff(before, updates)
        if not diff:
            return _to_purchase_response(existing)
        now = datetime.now(UTC)
        updated = self._stock_repo.update_purchase(
            purchase_id=purchase_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        self._activity.log(
            action="purchase.updated",
            record_type="purchase",
            record_id=updated.id,
            admin_id=admin_id,
            details={"changes": diff},
            occurred_at=now,
        )
        return _to_purchase_response(updated)

    def create_device(self, *, payload: DeviceCreate, admin_id: int) -> DeviceResponse:
        purchase = self._stock_repo.get_purchase(payload.purchase_id)
        if purchase is None:
            raise NotFoundError("Purchase not found")
        if payload.model is not None and payload.model != purchase.model:
            raise ValidationFailedError(
                f"Device model must match purchase model ({purchase.model})"
            )
        if purchase.registered_count >= purchase.quantity:
            raise ValidationFailedError(
                f"Purchase batch is full ({purchase.registered_count}/{purchase.quantity})"
            )
        now = datetime.now(UTC)
        rec = self._stock_repo.create_device(
            purchase_id=payload.purchase_id,
            code=payload.code,
            serial_number=payload.serial_number,
            now=now,
        )
        self._activity.log(
            action="device.created",
            record_type="device",
            record_id=rec.id,
            admin_id=admin_id,
            details={"code": rec.code, "serial_number": rec.serial_number},
            occurred_at=now,
        )
        return _to_device_response(rec)

    def get_device(self, device_id: int) -> DeviceResponse:
        rec = self._stock_repo.get_device(device_id)
        if rec is None:
            raise NotFoundError("Device not found")
        return _to_device_response(rec)

    def list_devices(
        self,
        *,
        status: DeviceStatus | None = None,
        include_archived: bool = False,
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[DeviceResponse]:
        rows, total = self._stock_repo.list_devices(
            status=status,
            include_archived=include_archived,
            search=search,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse(
            items=[_to_device_response(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    def update_device(
        self, *, device_id: int, payload: DeviceUpdate, admin_id: int
    ) -> DeviceResponse:
        existing = self._stock_repo.get_device(device_id)
        if existing is None:
            raise NotFoundError("Device not found")
        if existing.version != payload.version:
            raise EditConflictError()
        fields = payload.model_fields_set - {"version"}
        updates: dict[str, Any] = {f: getattr(payload, f) for f in fields}
        before = {f: getattr(existing, f) for f in updates}
        diff = build_field_diff(before, updates)
        if not diff:
            return _to_device_response(existing)
        now = datetime.now(UTC)
        updated = self._stock_repo.update_device(
            device_id=device_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        self._activity.log(
            action="device.updated",
            record_type="device",
            record_id=updated.id,
            admin_id=admin_id,
            details={"changes": diff},
            occurred_at=now,
        )
        return _to_device_response(updated)

    def mark_fault(
        self, *, device_id: int, payload: MarkFaultRequest, admin_id: int
    ) -> DeviceResponse:
        existing = self._stock_repo.get_device(device_id)
        if existing is None:
            raise NotFoundError("Device not found")
        if existing.status not in {"in_stock", "installed"}:
            raise InvalidTransitionError("Only in-stock or installed devices can be marked fault")
        if payload.fault_on < existing.purchased_on:
            raise ValidationFailedError("Fault date cannot be before purchase date")

        now = datetime.now(UTC)
        company_id: int | None = None
        if existing.status == "installed":
            active_inst = self._installation_repo.get_active_by_device(device_id)
            if active_inst is None:
                raise InvalidTransitionError("Active installation record not found")
            if payload.company_id is not None and payload.company_id != active_inst.company_id:
                raise InvalidTransitionError("Device is no longer installed at this company")
            if not payload.removed_by_name or not payload.removed_by_phone:
                raise ValidationFailedError(
                    "removed_by_name and removed_by_phone are required when reporting a fault "
                    "on an installed device"
                )
            if payload.fault_on < active_inst.installed_on:
                raise ValidationFailedError("Fault date cannot be before installation date")
            self._installation_repo.end_installation(
                installation_id=active_inst.id,
                end_reason="fault",
                removed_on=payload.fault_on,
                removed_by_name=payload.removed_by_name,
                removed_by_phone=payload.removed_by_phone,
                now=now,
            )
            self._alert_repo.create_alert(
                company_id=active_inst.company_id,
                installation_id=active_inst.id,
                device_id=device_id,
                truck_id=active_inst.truck_id,
                fault_on=payload.fault_on,
                fault_note=payload.fault_note,
                now=now,
            )
            company_id = active_inst.company_id

        updated = self._stock_repo.set_device_status(
            device_id=device_id,
            status="fault",
            fault_on=payload.fault_on,
            fault_note=payload.fault_note,
            archived_at=None,
            archived_by=None,
            now=now,
        )
        self._activity.log(
            action="device.marked_fault",
            record_type="device",
            record_id=updated.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"code": updated.code, "fault_note": payload.fault_note},
            occurred_at=now,
        )
        return _to_device_response(updated)

    def mark_repaired(self, *, device_id: int, admin_id: int) -> DeviceResponse:
        existing = self._stock_repo.get_device(device_id)
        if existing is None:
            raise NotFoundError("Device not found")
        if existing.status != "fault":
            raise InvalidTransitionError("Only fault devices can be marked repaired")
        now = datetime.now(UTC)
        self._alert_repo.resolve_open_alerts_for_device(device_id=device_id, now=now)
        updated = self._stock_repo.set_device_status(
            device_id=device_id,
            status="in_stock",
            fault_on=None,
            fault_note=None,
            archived_at=None,
            archived_by=None,
            now=now,
        )
        self._activity.log(
            action="device.repaired",
            record_type="device",
            record_id=updated.id,
            admin_id=admin_id,
            details={"code": updated.code},
            occurred_at=now,
        )
        return _to_device_response(updated)

    def archive_device(self, *, device_id: int, admin_id: int) -> DeviceResponse:
        existing = self._stock_repo.get_device(device_id)
        if existing is None:
            raise NotFoundError("Device not found")
        if existing.status == "installed":
            raise DeviceInstalledError("Remove the device from its truck before archiving")
        if existing.status == "archived":
            raise InvalidTransitionError("Device is already archived")
        now = datetime.now(UTC)
        self._alert_repo.resolve_open_alerts_for_device(device_id=device_id, now=now)
        updated = self._stock_repo.set_device_status(
            device_id=device_id,
            status="archived",
            fault_on=existing.fault_on,
            fault_note=existing.fault_note,
            archived_at=now,
            archived_by=admin_id,
            now=now,
        )
        self._activity.log(
            action="device.archived",
            record_type="device",
            record_id=updated.id,
            admin_id=admin_id,
            details={"code": updated.code},
            occurred_at=now,
        )
        return _to_device_response(updated)
