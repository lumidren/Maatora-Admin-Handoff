"""Layer-4 repository for device installations and per-company device history (P007)."""

from datetime import date, datetime
from typing import cast

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import DeviceInstalledError, NotFoundError
from app.models.installation import DeviceInstallation
from app.models.stock import Device, Purchase
from app.models.truck import Truck
from app.repositories.query_utils import extract_pg_error_info, translate_integrity_error
from app.schemas.installation_schemas import (
    CompanyDeviceInstallationRecord,
    InstallationEndReason,
    InstallationRecord,
)
from app.schemas.stock_schemas import DeviceStatus

_PG_UNIQUE_VIOLATION = "23505"
_INSTALLED_CONSTRAINTS = frozenset(
    {
        "device_installations_one_per_device",
        "device_installations_one_per_truck",
    }
)


def _to_company_installation_record(
    inst: DeviceInstallation,
    truck: Truck,
    device: Device,
    purchase: Purchase,
) -> CompanyDeviceInstallationRecord:
    return CompanyDeviceInstallationRecord(
        id=inst.id,
        company_id=inst.company_id,
        truck_id=inst.truck_id,
        truck_plate=truck.plate,
        device_id=inst.device_id,
        device_code=device.code,
        device_serial_number=device.serial_number,
        device_model=purchase.model,
        purchase_id=purchase.id,
        purchased_on=purchase.purchased_on,
        purchase_quantity=purchase.quantity,
        device_status=cast(DeviceStatus, device.status),
        installer_name=inst.installer_name,
        installer_phone=inst.installer_phone,
        installed_on=inst.installed_on,
        end_reason=cast(InstallationEndReason | None, inst.end_reason),
        removed_on=inst.removed_on,
        removed_by_name=inst.removed_by_name,
        removed_by_phone=inst.removed_by_phone,
        removed_at=inst.removed_at,
        created_at=inst.created_at,
        updated_at=inst.updated_at,
    )


class PostgresInstallationRepository:
    """PostgreSQL implementation of ``InstallationRepository`` for device installations."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_installation(
        self,
        *,
        company_id: int,
        truck_id: int,
        device_id: int,
        installer_name: str,
        installer_phone: str,
        installed_on: date,
    ) -> InstallationRecord:
        """Insert an active installation; maps active device/truck unique violations to 409."""
        row = DeviceInstallation(
            company_id=company_id,
            truck_id=truck_id,
            device_id=device_id,
            installer_name=installer_name,
            installer_phone=installer_phone,
            installed_on=installed_on,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            sqlstate, constraint = extract_pg_error_info(exc)
            if sqlstate == _PG_UNIQUE_VIOLATION and constraint in _INSTALLED_CONSTRAINTS:
                if constraint == "device_installations_one_per_truck":
                    raise DeviceInstalledError(
                        "This truck already has an installed device"
                    ) from exc
                raise DeviceInstalledError("This device is already installed in a truck") from exc
            translate_integrity_error(exc)
        return InstallationRecord.model_validate(row)

    def close_installation(
        self,
        *,
        installation_id: int,
        end_reason: InstallationEndReason,
        removed_on: date,
        removed_by_name: str,
        removed_by_phone: str,
        now: datetime,
    ) -> InstallationRecord:
        """Close an active installation with removal or fault details."""
        stmt = (
            update(DeviceInstallation)
            .where(
                DeviceInstallation.id == installation_id,
                DeviceInstallation.removed_on.is_(None),
            )
            .values(
                end_reason=end_reason,
                removed_on=removed_on,
                removed_by_name=removed_by_name,
                removed_by_phone=removed_by_phone,
                removed_at=now,
                updated_at=now,
            )
            .returning(DeviceInstallation)
        )
        try:
            updated = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc)
        if updated is None:
            raise NotFoundError("Active device installation not found")
        return InstallationRecord.model_validate(updated)

    def get_active_by_device(self, device_id: int) -> InstallationRecord | None:
        """Return the active installation for ``device_id``, or None."""
        row = self._session.execute(
            select(DeviceInstallation).where(
                DeviceInstallation.device_id == device_id,
                DeviceInstallation.removed_on.is_(None),
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return InstallationRecord.model_validate(row)

    def lock_active_by_device(self, device_id: int) -> InstallationRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on the active installation for ``device_id``."""
        row = self._session.execute(
            select(DeviceInstallation)
            .where(
                DeviceInstallation.device_id == device_id,
                DeviceInstallation.removed_on.is_(None),
            )
            .with_for_update()
        ).scalar_one_or_none()
        if row is None:
            return None
        return InstallationRecord.model_validate(row)

    def get_active_by_truck(self, truck_id: int) -> InstallationRecord | None:
        """Return the active installation for ``truck_id``, or None."""
        row = self._session.execute(
            select(DeviceInstallation).where(
                DeviceInstallation.truck_id == truck_id,
                DeviceInstallation.removed_on.is_(None),
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return InstallationRecord.model_validate(row)

    def get_latest_removed_on(self, device_id: int) -> date | None:
        """Return the most recent ``removed_on`` date for ``device_id`` (P007 rule 3)."""
        return self._session.execute(
            select(func.max(DeviceInstallation.removed_on)).where(
                DeviceInstallation.device_id == device_id,
                DeviceInstallation.removed_on.is_not(None),
            )
        ).scalar_one_or_none()

    def get_company_installation_by_id(
        self,
        *,
        installation_id: int,
    ) -> CompanyDeviceInstallationRecord | None:
        """Fetch one enriched installation joined with truck, device, and purchase."""
        row = self._session.execute(
            select(DeviceInstallation, Truck, Device, Purchase)
            .join(Truck, DeviceInstallation.truck_id == Truck.id)
            .join(Device, DeviceInstallation.device_id == Device.id)
            .join(Purchase, Device.purchase_id == Purchase.id)
            .where(DeviceInstallation.id == installation_id)
        ).one_or_none()
        if row is None:
            return None
        inst, truck, device, purchase = row
        return _to_company_installation_record(inst, truck, device, purchase)

    def list_company_installations(
        self,
        *,
        company_id: int,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[CompanyDeviceInstallationRecord], int]:
        """List one company's active installations first, then history newest-first."""
        total = int(
            self._session.execute(
                select(func.count(DeviceInstallation.id)).where(
                    DeviceInstallation.company_id == company_id
                )
            ).scalar_one()
        )
        offset = (page - 1) * page_size
        is_ended = case((DeviceInstallation.removed_on.is_not(None), 1), else_=0)
        rows = self._session.execute(
            select(DeviceInstallation, Truck, Device, Purchase)
            .join(Truck, DeviceInstallation.truck_id == Truck.id)
            .join(Device, DeviceInstallation.device_id == Device.id)
            .join(Purchase, Device.purchase_id == Purchase.id)
            .where(DeviceInstallation.company_id == company_id)
            .order_by(
                is_ended.asc(), DeviceInstallation.installed_on.desc(), DeviceInstallation.id.desc()
            )
            .offset(offset)
            .limit(page_size)
        ).all()
        items = [
            _to_company_installation_record(inst, truck, device, purchase)
            for inst, truck, device, purchase in rows
        ]
        return items, total
