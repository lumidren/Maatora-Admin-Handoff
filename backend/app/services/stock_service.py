"""Layer-3 service for device stock, Fault devices, and hardware purchases."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.errors import (
    DeviceInstalledError,
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories import (
    alert_repository,
    company_repository,
    installation_repository,
    stock_repository,
    subscription_repository,
)
from app.schemas.activity_schemas import ActivityEntryCreate, build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.company_schemas import StoredFileRecord
from app.schemas.stock_schemas import (
    DeviceCreate,
    DeviceRecord,
    DeviceResponse,
    DeviceUpdate,
    MarkFaultRequest,
    PurchaseCreate,
    PurchaseRecord,
    PurchaseResponse,
    PurchaseUpdate,
)
from app.services import activity_service

_PURCHASE_DIFF_FIELDS: tuple[str, ...] = (
    "purchased_on",
    "model",
    "quantity",
    "bought_by",
    "received_by",
    "supplier",
    "total_cost",
    "receipt_file_id",
)
_DEVICE_DIFF_FIELDS: tuple[str, ...] = ("code", "serial_number")

# Extensibility hooks (defaulting to T007 repositories; overridable in unit tests).
type EarliestInstallDateHook = Callable[[Session, int], date | None]
type InstalledDeviceFaultHook = Callable[
    [Session, DeviceRecord, MarkFaultRequest, int, datetime],
    tuple[int, dict[str, Any]],
]
type ResolveDeviceAlertsHook = Callable[[Session, int, int, datetime], None]

_EARLIEST_INSTALL_DATE_HOOK: EarliestInstallDateHook | None = None
_INSTALLED_DEVICE_FAULT_HOOK: InstalledDeviceFaultHook | None = None
_RESOLVE_DEVICE_ALERTS_HOOK: ResolveDeviceAlertsHook | None = None


def register_earliest_install_date_hook(hook: EarliestInstallDateHook | None) -> None:
    """Register hook returning earliest ``installed_on`` for devices in a purchase."""
    global _EARLIEST_INSTALL_DATE_HOOK
    _EARLIEST_INSTALL_DATE_HOOK = hook


def register_installed_device_fault_hook(hook: InstalledDeviceFaultHook | None) -> None:
    """Register hook ending an active installation + subscription + opening an alert."""
    global _INSTALLED_DEVICE_FAULT_HOOK
    _INSTALLED_DEVICE_FAULT_HOOK = hook


def register_resolve_device_alerts_hook(hook: ResolveDeviceAlertsHook | None) -> None:
    """Register hook resolving open company alerts on mark_repaired or archive."""
    global _RESOLVE_DEVICE_ALERTS_HOOK
    _RESOLVE_DEVICE_ALERTS_HOOK = hook


def _default_installed_device_fault(
    session: Session,
    device: DeviceRecord,
    payload: MarkFaultRequest,
    _admin_id: int,
    now: datetime,
) -> tuple[int, dict[str, Any]]:
    """Close active installation + subscription and open a company fault alert (T007)."""
    active = installation_repository.lock_active_by_device(session, device.id)
    if active is None:
        raise InvalidTransitionError("Device is not currently installed in a truck")
    if payload.company_id is not None and active.company_id != payload.company_id:
        raise EditConflictError(
            "This device is no longer installed for this company. Reload and try again."
        )
    if not payload.removed_by_name or not payload.removed_by_phone:
        raise ValidationFailedError(
            "Remover name and phone are required when reporting a fault on an installed device"
        )
    if payload.fault_on < active.installed_on:
        raise ValidationFailedError("Fault date cannot be before the installation date")

    closed = installation_repository.close_installation(
        session,
        installation_id=active.id,
        end_reason="fault",
        removed_on=payload.fault_on,
        removed_by_name=payload.removed_by_name,
        removed_by_phone=payload.removed_by_phone,
        now=now,
    )
    subscription_repository.close_subscription_by_installation(
        session,
        installation_id=closed.id,
        ends_on=payload.fault_on,
        now=now,
    )
    alert_id = alert_repository.create_alert(
        session,
        company_id=closed.company_id,
        installation_id=closed.id,
        fault_on=payload.fault_on,
        fault_note=payload.fault_note,
    )
    return closed.company_id, {
        "installation_id": closed.id,
        "truck_id": closed.truck_id,
        "alert_id": alert_id,
        "removed_by_name": payload.removed_by_name,
        "removed_by_phone": payload.removed_by_phone,
    }


def _to_purchase_response(record: PurchaseRecord) -> PurchaseResponse:
    return PurchaseResponse(
        id=record.id,
        purchased_on=record.purchased_on,
        model=record.model,
        quantity=record.quantity,
        registered_count=record.registered_count,
        bought_by=record.bought_by,
        received_by=record.received_by,
        supplier=record.supplier,
        total_cost=record.total_cost,
        currency=record.currency,
        receipt_file_id=record.receipt_file_id,
        receipt_original_name=record.receipt_original_name,
        receipt_size_bytes=record.receipt_size_bytes,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _to_device_response(record: DeviceRecord) -> DeviceResponse:
    return DeviceResponse(
        id=record.id,
        code=record.code,
        serial_number=record.serial_number,
        purchase_id=record.purchase_id,
        model=record.model,
        purchased_on=record.purchased_on,
        purchase_quantity=record.purchase_quantity,
        status=record.status,
        fault_on=record.fault_on,
        fault_note=record.fault_note,
        archived_at=record.archived_at,
        archived_by=record.archived_by,
        company_id=record.company_id,
        company_name=record.company_name,
        truck_id=record.truck_id,
        truck_plate=record.truck_plate,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def list_purchases(
    session: Session,
    *,
    search: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> PaginatedResponse[PurchaseResponse]:
    """List purchases newest-first."""
    records, total = stock_repository.list_purchases(
        session,
        search=search,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[PurchaseResponse](
        items=[_to_purchase_response(row) for row in records],
        total=total,
        page=page,
        page_size=page_size,
    )


def get_purchase(session: Session, *, purchase_id: int) -> PurchaseResponse:
    """Return one purchase or raise 404 ``Purchase not found``."""
    record = stock_repository.get_purchase_by_id(session, purchase_id)
    if record is None:
        raise NotFoundError("Purchase not found")
    return _to_purchase_response(record)


def get_purchase_receipt_meta(session: Session, *, purchase_id: int) -> StoredFileRecord:
    """Return the receipt ``StoredFileRecord`` for a purchase or raise 404."""
    purchase = stock_repository.get_purchase_by_id(session, purchase_id)
    if purchase is None:
        raise NotFoundError("Purchase not found")
    if purchase.receipt_file_id is None:
        raise NotFoundError("Purchase has no receipt PDF")
    stored = stock_repository.get_purchase_receipt_file(session, purchase_id)
    if stored is None:
        raise NotFoundError("Purchase receipt not found")
    return stored


def create_purchase(
    session: Session,
    *,
    payload: PurchaseCreate,
    admin_id: int,
    receipt_file_id: UUID | None = None,
    receipt_original_name: str | None = None,
    receipt_content_type: str | None = None,
    receipt_size_bytes: int | None = None,
) -> PurchaseResponse:
    """Record a single-model hardware purchase (+ optional receipt PDF) and log it."""
    try:
        if receipt_file_id is not None:
            assert receipt_original_name is not None
            assert receipt_content_type is not None
            assert receipt_size_bytes is not None
            company_repository.create_stored_file(
                session,
                file_id=receipt_file_id,
                original_name=receipt_original_name,
                content_type=receipt_content_type,
                size_bytes=receipt_size_bytes,
                uploaded_by=admin_id,
            )

        record = stock_repository.create_purchase(
            session,
            purchased_on=payload.purchased_on,
            model=payload.model,
            quantity=payload.quantity,
            bought_by=payload.bought_by,
            received_by=payload.received_by,
            supplier=payload.supplier,
            total_cost=payload.total_cost,
            receipt_file_id=receipt_file_id,
            receipt_original_name=receipt_original_name,
            receipt_size_bytes=receipt_size_bytes,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="purchase.created",
                record_type="purchase",
                record_id=str(record.id),
                admin_id=admin_id,
                details={
                    "purchased_on": record.purchased_on,
                    "model": record.model,
                    "quantity": record.quantity,
                    "bought_by": record.bought_by,
                    "received_by": record.received_by,
                    "supplier": record.supplier,
                    "total_cost": record.total_cost,
                    "receipt_file_id": record.receipt_file_id,
                },
            ),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_purchase_response(record)


def update_purchase(
    session: Session,
    *,
    purchase_id: int,
    payload: PurchaseUpdate,
    admin_id: int,
    new_receipt_file_id: UUID | None = None,
    new_receipt_original_name: str | None = None,
    new_receipt_content_type: str | None = None,
    new_receipt_size_bytes: int | None = None,
) -> PurchaseResponse:
    """Update a purchase under row lock with version, quantity, date, and optional PDF checks."""
    try:
        existing = stock_repository.lock_purchase_for_update(session, purchase_id)
        if existing is None:
            raise NotFoundError("Purchase not found")
        if existing.version != payload.version:
            raise EditConflictError()

        updates: dict[str, Any] = {}
        for field_name in (
            "purchased_on",
            "model",
            "quantity",
            "bought_by",
            "received_by",
            "supplier",
            "total_cost",
        ):
            if field_name in payload.model_fields_set:
                updates[field_name] = getattr(payload, field_name)

        new_quantity = updates.get("quantity")
        if new_quantity is not None and new_quantity < existing.registered_count:
            raise InvalidTransitionError(
                f"Cannot lower quantity to {new_quantity}; "
                f"{existing.registered_count} device(s) are already registered"
            )

        new_purchased_on: date | None = updates.get("purchased_on")
        if new_purchased_on is not None:
            earliest_fault = stock_repository.get_earliest_device_fault_on(session, purchase_id)
            if earliest_fault is not None and new_purchased_on > earliest_fault:
                raise ValidationFailedError(
                    "Purchase date cannot be after a registered device's fault date"
                )
            earliest_install = (
                _EARLIEST_INSTALL_DATE_HOOK(session, purchase_id)
                if _EARLIEST_INSTALL_DATE_HOOK is not None
                else stock_repository.get_earliest_installed_on_for_purchase(session, purchase_id)
            )
            if earliest_install is not None and new_purchased_on > earliest_install:
                raise ValidationFailedError(
                    "Purchase date cannot be after a registered device's installation date"
                )

        if new_receipt_file_id is not None:
            assert new_receipt_original_name is not None
            assert new_receipt_content_type is not None
            assert new_receipt_size_bytes is not None
            company_repository.create_stored_file(
                session,
                file_id=new_receipt_file_id,
                original_name=new_receipt_original_name,
                content_type=new_receipt_content_type,
                size_bytes=new_receipt_size_bytes,
                uploaded_by=admin_id,
            )
            updates["receipt_file_id"] = new_receipt_file_id

        before_snapshot = {field: getattr(existing, field) for field in _PURCHASE_DIFF_FIELDS}
        after_snapshot = {**before_snapshot, **updates}
        diff = build_field_diff(before_snapshot, after_snapshot)
        if not diff and new_receipt_file_id is None:
            session.rollback()
            return _to_purchase_response(existing)

        now = datetime.now(UTC)
        updated = stock_repository.update_purchase_with_version(
            session,
            purchase_id=purchase_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="purchase.updated",
                record_type="purchase",
                record_id=str(updated.id),
                admin_id=admin_id,
                details={"changes": diff},
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_purchase_response(updated)


def list_devices(
    session: Session,
    *,
    search: str | None = None,
    status: Literal["all", "in_stock", "installed", "fault", "archived"] = "all",
    show_archived: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> PaginatedResponse[DeviceResponse]:
    """List devices joined with purchases."""
    records, total = stock_repository.list_devices(
        session,
        search=search,
        status=status,
        show_archived=show_archived,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[DeviceResponse](
        items=[_to_device_response(row) for row in records],
        total=total,
        page=page,
        page_size=page_size,
    )


def get_device(session: Session, *, device_id: int) -> DeviceResponse:
    """Return one device or raise 404 ``Device not found``."""
    record = stock_repository.get_device_by_id(session, device_id)
    if record is None:
        raise NotFoundError("Device not found")
    return _to_device_response(record)


def register_device(
    session: Session,
    *,
    payload: DeviceCreate,
    admin_id: int,
) -> DeviceResponse:
    """Register a device from a purchase under ``SELECT ... FOR UPDATE`` quantity guard."""
    try:
        purchase = stock_repository.lock_purchase_for_update(session, payload.purchase_id)
        if purchase is None:
            raise NotFoundError("Purchase not found")

        if payload.model is not None and payload.model != purchase.model:
            raise ValidationFailedError(
                f"Device model must match the purchase's single model ({purchase.model!r})"
            )

        if purchase.registered_count >= purchase.quantity:
            raise InvalidTransitionError(
                f"All {purchase.quantity} unit(s) from this purchase are already registered"
            )

        device = stock_repository.create_device(
            session,
            purchase_id=purchase.id,
            code=payload.code,
            serial_number=payload.serial_number,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="device.created",
                record_type="device",
                record_id=str(device.id),
                admin_id=admin_id,
                details={
                    "code": device.code,
                    "serial_number": device.serial_number,
                    "purchase_id": device.purchase_id,
                    "model": device.model,
                },
            ),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_device_response(device)


def update_device(
    session: Session,
    *,
    device_id: int,
    payload: DeviceUpdate,
    admin_id: int,
) -> DeviceResponse:
    """Update device code/serial_number with optimistic version locking and diff logging."""
    try:
        existing = stock_repository.lock_device_for_update(session, device_id)
        if existing is None:
            raise NotFoundError("Device not found")
        if existing.version != payload.version:
            raise EditConflictError()

        updates: dict[str, Any] = {}
        for field_name in _DEVICE_DIFF_FIELDS:
            if field_name in payload.model_fields_set:
                updates[field_name] = getattr(payload, field_name)

        before_snapshot = {field: getattr(existing, field) for field in _DEVICE_DIFF_FIELDS}
        after_snapshot = {**before_snapshot, **updates}
        diff = build_field_diff(before_snapshot, after_snapshot)
        if not diff:
            session.rollback()
            return _to_device_response(existing)

        now = datetime.now(UTC)
        updated = stock_repository.update_device_with_version(
            session,
            device_id=device_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="device.updated",
                record_type="device",
                record_id=str(updated.id),
                admin_id=admin_id,
                details={"changes": diff},
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_device_response(updated)


def mark_fault(
    session: Session,
    *,
    device_id: int,
    payload: MarkFaultRequest,
    admin_id: int,
) -> DeviceResponse:
    """Move an ``in_stock`` or ``installed`` device to ``fault``."""
    try:
        existing = stock_repository.lock_device_for_update(session, device_id)
        if existing is None:
            raise NotFoundError("Device not found")

        now = datetime.now(UTC)
        company_id: int | None = None
        action_name = "device.marked_fault"
        extra_details: dict[str, Any] = {}

        if existing.status == "installed":
            if payload.fault_on < existing.purchased_on:
                # Stale company_id still takes precedence inside fault_handler
                pass
            fault_handler = _INSTALLED_DEVICE_FAULT_HOOK or _default_installed_device_fault
            company_id, extra_details = fault_handler(session, existing, payload, admin_id, now)
            action_name = "device.fault_reported"
        else:
            if payload.company_id is not None:
                raise EditConflictError(
                    "This device is no longer installed for this company. Reload and try again."
                )
            if existing.status != "in_stock":
                raise InvalidTransitionError(
                    f"Cannot mark a device in status {existing.status!r} as fault"
                )
            if payload.fault_on < existing.purchased_on:
                raise ValidationFailedError("Fault date cannot be before the purchase date")

        if payload.fault_on < existing.purchased_on:
            raise ValidationFailedError("Fault date cannot be before the purchase date")

        updated = stock_repository.update_device_status(
            session,
            device_id=device_id,
            status="fault",
            fault_on=payload.fault_on,
            fault_note=payload.fault_note,
            archived_at=None,
            archived_by=None,
            now=now,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action=action_name,
                record_type="device",
                record_id=str(updated.id),
                admin_id=admin_id,
                company_id=company_id,
                details={
                    "code": updated.code,
                    "fault_on": payload.fault_on,
                    "fault_note": payload.fault_note,
                    **extra_details,
                },
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_device_response(updated)


def mark_repaired(
    session: Session,
    *,
    device_id: int,
    admin_id: int,
) -> DeviceResponse:
    """Return a ``fault`` device to ``in_stock``, clearing fault_on/fault_note."""
    try:
        existing = stock_repository.lock_device_for_update(session, device_id)
        if existing is None:
            raise NotFoundError("Device not found")
        if existing.status != "fault":
            raise InvalidTransitionError("Only devices in Fault status can be marked repaired")

        now = datetime.now(UTC)
        updated = stock_repository.update_device_status(
            session,
            device_id=device_id,
            status="in_stock",
            fault_on=None,
            fault_note=None,
            archived_at=None,
            archived_by=None,
            now=now,
        )
        if _RESOLVE_DEVICE_ALERTS_HOOK is not None:
            _RESOLVE_DEVICE_ALERTS_HOOK(session, device_id, admin_id, now)
        else:
            alert_repository.resolve_open_alerts_for_device(session, device_id=device_id, now=now)

        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="device.marked_repaired",
                record_type="device",
                record_id=str(updated.id),
                admin_id=admin_id,
                details={"code": updated.code},
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_device_response(updated)


def archive_device(
    session: Session,
    *,
    device_id: int,
    admin_id: int,
) -> DeviceResponse:
    """Archive an ``in_stock`` or ``fault`` device (refuses ``installed`` -> DEVICE_INSTALLED)."""
    try:
        existing = stock_repository.lock_device_for_update(session, device_id)
        if existing is None:
            raise NotFoundError("Device not found")
        if existing.status == "installed":
            raise DeviceInstalledError("Cannot archive a device while it is installed in a truck")
        if existing.status == "archived":
            raise InvalidTransitionError("Device is already archived")

        now = datetime.now(UTC)
        updated = stock_repository.update_device_status(
            session,
            device_id=device_id,
            status="archived",
            fault_on=None,
            fault_note=None,
            archived_at=now,
            archived_by=admin_id,
            now=now,
        )
        if _RESOLVE_DEVICE_ALERTS_HOOK is not None:
            _RESOLVE_DEVICE_ALERTS_HOOK(session, device_id, admin_id, now)
        else:
            alert_repository.resolve_open_alerts_for_device(session, device_id=device_id, now=now)

        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="device.archived",
                record_type="device",
                record_id=str(updated.id),
                admin_id=admin_id,
                details={"code": updated.code, "previous_status": existing.status},
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_device_response(updated)


def restore_device(
    session: Session,
    *,
    device_id: int,
    admin_id: int,
) -> DeviceResponse:
    """Restore an ``archived`` device back to ``in_stock`` (P009 rule 8)."""
    try:
        existing = stock_repository.lock_device_for_update(session, device_id)
        if existing is None:
            raise NotFoundError("Device not found")
        if existing.status != "archived":
            raise InvalidTransitionError("Only archived devices can be restored")

        now = datetime.now(UTC)
        updated = stock_repository.update_device_status(
            session,
            device_id=device_id,
            status="in_stock",
            fault_on=None,
            fault_note=None,
            archived_at=None,
            archived_by=None,
            now=now,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="device.restored",
                record_type="device",
                record_id=str(updated.id),
                admin_id=admin_id,
                details={"code": updated.code},
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_device_response(updated)
