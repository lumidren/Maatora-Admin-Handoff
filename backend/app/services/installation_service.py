"""Layer-3 service for device installations and auto-managed subscriptions (P007, P004)."""

from datetime import UTC, datetime

from app.core.errors import (
    DeviceInstalledError,
    EditConflictError,
    InvalidTransitionError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.protocols import (
    CompanyRepository,
    InstallationRepository,
    StockRepository,
    SubscriptionRepository,
    TruckRepository,
    UnitOfWork,
)
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.base import PaginatedResponse
from app.schemas.installation_schemas import (
    CompanyDeviceInstallationRecord,
    DeviceInstallRequest,
    DeviceRemoveRequest,
    InstallationResponse,
)
from app.services.activity_service import ActivityService


def _to_installation_response(record: CompanyDeviceInstallationRecord) -> InstallationResponse:
    return InstallationResponse(
        id=record.id,
        company_id=record.company_id,
        truck_id=record.truck_id,
        truck_plate=record.truck_plate,
        device_id=record.device_id,
        device_code=record.device_code,
        device_serial_number=record.device_serial_number,
        device_model=record.device_model,
        purchase_id=record.purchase_id,
        purchased_on=record.purchased_on,
        purchase_quantity=record.purchase_quantity,
        device_status=record.device_status,
        installer_name=record.installer_name,
        installer_phone=record.installer_phone,
        installed_on=record.installed_on,
        end_reason=record.end_reason,
        removed_on=record.removed_on,
        removed_by_name=record.removed_by_name,
        removed_by_phone=record.removed_by_phone,
        removed_at=record.removed_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class InstallationService:
    """Business rules for device installation and removal (P007)."""

    def __init__(
        self,
        *,
        uow: UnitOfWork,
        companies: CompanyRepository,
        installations: InstallationRepository,
        stock: StockRepository,
        subscriptions: SubscriptionRepository,
        trucks: TruckRepository,
        activity: ActivityService,
    ) -> None:
        self._uow = uow
        self._companies = companies
        self._installations = installations
        self._stock = stock
        self._subscriptions = subscriptions
        self._trucks = trucks
        self._activity = activity

    def list_company_devices(
        self,
        *,
        company_id: int,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[InstallationResponse]:
        """List a company's active installed devices and full installation history."""
        if self._companies.get_company_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        records, total = self._installations.list_company_installations(
            company_id=company_id,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse[InstallationResponse](
            items=[_to_installation_response(row) for row in records],
            total=total,
            page=page,
            page_size=page_size,
        )

    def install_device(
        self,
        *,
        device_id: int,
        payload: DeviceInstallRequest,
        admin_id: int,
    ) -> InstallationResponse:
        """Install an ``in_stock`` device into an active truck and start a monthly subscription.

        Locks ``trucks`` first, then ``devices`` (deterministic truck -> device order) so
        concurrent ``install_device`` and ``archive_truck`` calls can never deadlock.
        """
        try:
            truck = self._trucks.lock_truck_by_id_for_update(payload.truck_id)
            if truck is None:
                raise NotFoundError("Truck not found")
            if payload.company_id is not None and truck.company_id != payload.company_id:
                raise NotFoundError("Truck not found")

            device = self._stock.lock_device_for_update(device_id)
            if device is None:
                raise NotFoundError("Device not found")

            if truck.archived_at is not None:
                raise InvalidTransitionError("Cannot install a device into an archived truck")

            if device.status == "installed":
                raise DeviceInstalledError("This device is already installed in a truck")
            if device.status != "in_stock":
                raise InvalidTransitionError(
                    f"Only In stock devices can be installed (current status: {device.status})"
                )

            if payload.installed_on < device.purchased_on:
                raise ValidationFailedError(
                    "Installation date cannot be before the device's purchase date"
                )

            last_removed = self._installations.get_latest_removed_on(device_id)
            if last_removed is not None and payload.installed_on < last_removed:
                raise ValidationFailedError(
                    "Installation date cannot be before the device's last removal date"
                )

            now = datetime.now(UTC)
            created = self._installations.create_installation(
                company_id=truck.company_id,
                truck_id=truck.id,
                device_id=device.id,
                installer_name=payload.installer_name,
                installer_phone=payload.installer_phone,
                installed_on=payload.installed_on,
            )
            self._stock.update_device_status(
                device_id=device.id,
                status="installed",
                fault_on=None,
                fault_note=None,
                archived_at=None,
                archived_by=None,
                now=now,
            )
            self._subscriptions.create_subscription(
                company_id=truck.company_id,
                installation_id=created.id,
                starts_on=payload.installed_on,
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="device.installed",
                    record_type="device",
                    record_id=str(device.id),
                    admin_id=admin_id,
                    company_id=truck.company_id,
                    details={
                        "code": device.code,
                        "installation_id": created.id,
                        "truck_id": truck.id,
                        "truck_plate": truck.plate,
                        "installer_name": payload.installer_name,
                        "installer_phone": payload.installer_phone,
                        "installed_on": payload.installed_on,
                    },
                ),
                occurred_at=now,
            )
            enriched = self._installations.get_company_installation_by_id(
                installation_id=created.id
            )
            assert enriched is not None
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_installation_response(enriched)

    def remove_device(
        self,
        *,
        device_id: int,
        payload: DeviceRemoveRequest,
        admin_id: int,
    ) -> InstallationResponse:
        """Remove an installed device back to ``in_stock`` and end its subscription."""
        try:
            device = self._stock.lock_device_for_update(device_id)
            if device is None:
                raise NotFoundError("Device not found")
            if device.status != "installed":
                if payload.company_id is not None:
                    raise EditConflictError(
                        "This device is no longer installed for this company. Reload and try again."
                    )
                raise InvalidTransitionError("Device is not currently installed in a truck")

            active = self._installations.lock_active_by_device(device_id)
            if active is None:
                if payload.company_id is not None:
                    raise EditConflictError(
                        "This device is no longer installed for this company. Reload and try again."
                    )
                raise InvalidTransitionError("Device is not currently installed in a truck")

            if payload.company_id is not None and active.company_id != payload.company_id:
                raise EditConflictError(
                    "This device is no longer installed for this company. Reload and try again."
                )

            if payload.removed_on < active.installed_on:
                raise ValidationFailedError("Removal date cannot be before the installation date")

            now = datetime.now(UTC)
            closed = self._installations.close_installation(
                installation_id=active.id,
                end_reason="removed",
                removed_on=payload.removed_on,
                removed_by_name=payload.removed_by_name,
                removed_by_phone=payload.removed_by_phone,
                now=now,
            )
            self._subscriptions.close_subscription_by_installation(
                installation_id=closed.id,
                ends_on=payload.removed_on,
                now=now,
            )
            self._stock.update_device_status(
                device_id=device.id,
                status="in_stock",
                fault_on=None,
                fault_note=None,
                archived_at=None,
                archived_by=None,
                now=now,
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="device.removed",
                    record_type="device",
                    record_id=str(device.id),
                    admin_id=admin_id,
                    company_id=closed.company_id,
                    details={
                        "code": device.code,
                        "installation_id": closed.id,
                        "truck_id": closed.truck_id,
                        "removed_by_name": payload.removed_by_name,
                        "removed_by_phone": payload.removed_by_phone,
                        "removed_on": payload.removed_on,
                    },
                ),
                occurred_at=now,
            )
            enriched = self._installations.get_company_installation_by_id(installation_id=closed.id)
            assert enriched is not None
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_installation_response(enriched)
