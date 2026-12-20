"""Device installations service with constructor DI (P007)."""

from datetime import UTC, datetime

from app.core.errors import (
    DeviceInstalledError,
    InvalidTransitionError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.protocols import (
    CompanyRepository,
    InstallationRepository,
    StockRepository,
    TruckRepository,
)
from app.schemas.base import PaginatedResponse
from app.schemas.installation_schemas import (
    DeviceInstallRequest,
    DeviceRemoveRequest,
    InstallationRecord,
    InstallationResponse,
)
from app.services.activity_service import ActivityService


class InstallationService:
    """Service layer for device installations and auto-subscriptions."""

    def __init__(
        self,
        installation_repo: InstallationRepository,
        stock_repo: StockRepository,
        truck_repo: TruckRepository,
        company_repo: CompanyRepository,
        activity_service: ActivityService,
    ) -> None:
        self._installation_repo = installation_repo
        self._stock_repo = stock_repo
        self._truck_repo = truck_repo
        self._company_repo = company_repo
        self._activity = activity_service

    def install_device(
        self,
        *,
        device_id: int,
        payload: DeviceInstallRequest,
        admin_id: int,
    ) -> InstallationRecord:
        device = self._stock_repo.get_device(device_id)
        if device is None:
            raise NotFoundError("Device not found")
        if device.status != "in_stock":
            raise DeviceInstalledError("Only in-stock devices can be installed")
        if payload.installed_on < device.purchased_on:
            raise ValidationFailedError("Installation date cannot be before purchase date")

        truck = self._truck_repo.get_by_id_any_company(payload.truck_id)
        if truck is None or truck.archived_at is not None:
            raise NotFoundError("Active truck not found")
        if payload.company_id is not None and payload.company_id != truck.company_id:
            raise ValidationFailedError("Truck does not belong to the specified company")

        now = datetime.now(UTC)
        inst = self._installation_repo.create_installation(
            company_id=truck.company_id,
            truck_id=truck.id,
            device_id=device.id,
            installer_name=payload.installer_name,
            installer_phone=payload.installer_phone,
            installed_on=payload.installed_on,
            now=now,
        )
        self._stock_repo.set_device_status(
            device_id=device.id,
            status="installed",
            fault_on=None,
            fault_note=None,
            archived_at=None,
            archived_by=None,
            now=now,
        )
        self._activity.log(
            action="device.installed",
            record_type="installation",
            record_id=inst.id,
            admin_id=admin_id,
            company_id=truck.company_id,
            details={"device_code": device.code, "truck_plate": truck.plate},
            occurred_at=now,
        )
        return inst

    def remove_device(
        self,
        *,
        device_id: int,
        payload: DeviceRemoveRequest,
        admin_id: int,
    ) -> InstallationRecord:
        device = self._stock_repo.get_device(device_id)
        if device is None:
            raise NotFoundError("Device not found")
        active_inst = self._installation_repo.get_active_by_device(device_id)
        if active_inst is None:
            raise InvalidTransitionError("Device is not currently installed")
        if payload.company_id is not None and payload.company_id != active_inst.company_id:
            raise InvalidTransitionError("Device is not installed at this company")
        if payload.removed_on < active_inst.installed_on:
            raise ValidationFailedError("Removal date cannot be before installation date")

        now = datetime.now(UTC)
        ended = self._installation_repo.end_installation(
            installation_id=active_inst.id,
            end_reason="removed",
            removed_on=payload.removed_on,
            removed_by_name=payload.removed_by_name,
            removed_by_phone=payload.removed_by_phone,
            now=now,
        )
        self._stock_repo.set_device_status(
            device_id=device_id,
            status="in_stock",
            fault_on=None,
            fault_note=None,
            archived_at=None,
            archived_by=None,
            now=now,
        )
        self._activity.log(
            action="device.removed",
            record_type="installation",
            record_id=ended.id,
            admin_id=admin_id,
            company_id=ended.company_id,
            details={"device_code": device.code},
            occurred_at=now,
        )
        return ended

    def list_company_installations(
        self,
        *,
        company_id: int,
        active_only: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[InstallationResponse]:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        rows, total = self._installation_repo.list_company_installations(
            company_id=company_id,
            active_only=active_only,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse(
            items=[InstallationResponse(**r.model_dump()) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
