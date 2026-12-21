"""Layer-4 repository for hardware purchases and device stock."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import EditConflictError, NotFoundError
from app.models.company import Company
from app.models.installation import DeviceInstallation
from app.models.stock import Device, Purchase
from app.models.stored_file import StoredFile
from app.models.truck import Truck
from app.repositories.query_utils import escape_ilike, translate_integrity_error
from app.schemas.company_schemas import StoredFileRecord
from app.schemas.stock_schemas import DeviceRecord, DeviceStatus, PurchaseRecord

_DEVICE_UNIQUE_MAP = {
    "devices_code_key": ("A device with this Device ID already exists", {"field": "code"}),
    "devices_serial_number_key": (
        "A device with this serial number already exists",
        {"field": "serial_number"},
    ),
}


def _to_purchase_record(
    purchase: Purchase,
    *,
    registered_count: int,
    receipt_original_name: str | None,
    receipt_size_bytes: int | None,
) -> PurchaseRecord:
    return PurchaseRecord(
        id=purchase.id,
        purchased_on=purchase.purchased_on,
        model=purchase.model,
        quantity=purchase.quantity,
        registered_count=registered_count,
        bought_by=purchase.bought_by,
        received_by=purchase.received_by,
        supplier=purchase.supplier,
        total_cost=purchase.total_cost,
        currency=purchase.currency,
        receipt_file_id=purchase.receipt_file_id,
        receipt_original_name=receipt_original_name,
        receipt_size_bytes=receipt_size_bytes,
        version=purchase.version,
        created_at=purchase.created_at,
        updated_at=purchase.updated_at,
    )


def _to_device_record(
    device: Device,
    purchase: Purchase,
    *,
    company_id: int | None = None,
    company_name: str | None = None,
    truck_id: int | None = None,
    truck_plate: str | None = None,
) -> DeviceRecord:
    return DeviceRecord(
        id=device.id,
        code=device.code,
        serial_number=device.serial_number,
        purchase_id=device.purchase_id,
        model=purchase.model,
        purchased_on=purchase.purchased_on,
        purchase_quantity=purchase.quantity,
        status=cast(DeviceStatus, device.status),
        fault_on=device.fault_on,
        fault_note=device.fault_note,
        archived_at=device.archived_at,
        archived_by=device.archived_by,
        company_id=company_id,
        company_name=company_name,
        truck_id=truck_id,
        truck_plate=truck_plate,
        version=device.version,
        created_at=device.created_at,
        updated_at=device.updated_at,
    )


class PostgresStockRepository:
    """PostgreSQL implementation of ``StockRepository`` for device purchases and devices."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_purchases(
        self,
        *,
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[PurchaseRecord], int]:
        """List purchases newest-first with correlated registered_count (never duplicates rows)."""
        filters: list[Any] = []
        if search is not None and search.strip():
            pattern = f"%{escape_ilike(search.strip())}%"
            filters.append(
                or_(
                    Purchase.model.ilike(pattern, escape="\\"),
                    Purchase.supplier.ilike(pattern, escape="\\"),
                    Purchase.bought_by.ilike(pattern, escape="\\"),
                    Purchase.received_by.ilike(pattern, escape="\\"),
                )
            )

        total = int(
            self._session.execute(select(func.count(Purchase.id)).where(*filters)).scalar_one()
        )
        registered_subq = (
            select(func.count(Device.id))
            .where(Device.purchase_id == Purchase.id)
            .correlate(Purchase)
            .scalar_subquery()
        )
        offset = (page - 1) * page_size
        rows = self._session.execute(
            select(
                Purchase,
                registered_subq.label("registered_count"),
                StoredFile.original_name,
                StoredFile.size_bytes,
            )
            .outerjoin(StoredFile, Purchase.receipt_file_id == StoredFile.id)
            .where(*filters)
            .order_by(Purchase.purchased_on.desc(), Purchase.id.desc())
            .offset(offset)
            .limit(page_size)
        ).all()

        items = [
            _to_purchase_record(
                purchase,
                registered_count=int(reg_count or 0),
                receipt_original_name=orig_name,
                receipt_size_bytes=size_bytes,
            )
            for purchase, reg_count, orig_name, size_bytes in rows
        ]
        return items, total

    def get_purchase_by_id(self, purchase_id: int) -> PurchaseRecord | None:
        """Lookup one purchase with its registered device count and optional receipt metadata."""
        registered_subq = (
            select(func.count(Device.id))
            .where(Device.purchase_id == Purchase.id)
            .correlate(Purchase)
            .scalar_subquery()
        )
        row = self._session.execute(
            select(
                Purchase,
                registered_subq.label("registered_count"),
                StoredFile.original_name,
                StoredFile.size_bytes,
            )
            .outerjoin(StoredFile, Purchase.receipt_file_id == StoredFile.id)
            .where(Purchase.id == purchase_id)
        ).one_or_none()
        if row is None:
            return None
        purchase, reg_count, orig_name, size_bytes = row
        return _to_purchase_record(
            purchase,
            registered_count=int(reg_count or 0),
            receipt_original_name=orig_name,
            receipt_size_bytes=size_bytes,
        )

    def lock_purchase_for_update(self, purchase_id: int) -> PurchaseRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a purchase row before
        quantity/registration checks."""
        purchase = self._session.execute(
            select(Purchase).where(Purchase.id == purchase_id).with_for_update()
        ).scalar_one_or_none()
        if purchase is None:
            return None
        reg_count = self.count_registered_devices(purchase_id)
        orig_name: str | None = None
        size_bytes: int | None = None
        if purchase.receipt_file_id is not None:
            sf = self._session.execute(
                select(StoredFile).where(StoredFile.id == purchase.receipt_file_id)
            ).scalar_one_or_none()
            if sf is not None:
                orig_name = sf.original_name
                size_bytes = sf.size_bytes
        return _to_purchase_record(
            purchase,
            registered_count=reg_count,
            receipt_original_name=orig_name,
            receipt_size_bytes=size_bytes,
        )

    def count_registered_devices(self, purchase_id: int) -> int:
        """Count all devices registered under ``purchase_id`` (including archived)."""
        return int(
            self._session.execute(
                select(func.count(Device.id)).where(Device.purchase_id == purchase_id)
            ).scalar_one()
        )

    def get_earliest_device_fault_on(self, purchase_id: int) -> date | None:
        """Return the earliest ``fault_on`` date among devices from ``purchase_id``."""
        return self._session.execute(
            select(func.min(Device.fault_on)).where(
                Device.purchase_id == purchase_id,
                Device.fault_on.is_not(None),
            )
        ).scalar_one_or_none()

    def get_earliest_installed_on_for_purchase(self, purchase_id: int) -> date | None:
        """Return the earliest ``installed_on`` date among devices from ``purchase_id``."""
        return self._session.execute(
            select(func.min(DeviceInstallation.installed_on))
            .join(Device, DeviceInstallation.device_id == Device.id)
            .where(Device.purchase_id == purchase_id)
        ).scalar_one_or_none()

    def get_purchase_receipt_file(self, purchase_id: int) -> StoredFileRecord | None:
        """Return the ``StoredFileRecord`` for a purchase's receipt PDF, or None if absent."""
        row = self._session.execute(
            select(StoredFile)
            .join(Purchase, Purchase.receipt_file_id == StoredFile.id)
            .where(Purchase.id == purchase_id)
        ).scalar_one_or_none()
        if row is None:
            return None
        return StoredFileRecord.model_validate(row)

    def create_purchase(
        self,
        *,
        purchased_on: date,
        model: str,
        quantity: int,
        bought_by: str,
        received_by: str,
        supplier: str | None,
        total_cost: Decimal | None,
        receipt_file_id: UUID | None,
        receipt_original_name: str | None,
        receipt_size_bytes: int | None,
    ) -> PurchaseRecord:
        """Insert a purchase via ``session.flush()`` (never commits)."""
        row = Purchase(
            purchased_on=purchased_on,
            model=model,
            quantity=quantity,
            bought_by=bought_by,
            received_by=received_by,
            supplier=supplier,
            total_cost=total_cost,
            currency="EGP",
            receipt_file_id=receipt_file_id,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc)
        return _to_purchase_record(
            row,
            registered_count=0,
            receipt_original_name=receipt_original_name,
            receipt_size_bytes=receipt_size_bytes,
        )

    def update_purchase_with_version(
        self,
        *,
        purchase_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> PurchaseRecord:
        """Update a purchase with optimistic ``version`` check and explicit ``updated_at``."""
        stmt = (
            update(Purchase)
            .where(Purchase.id == purchase_id, Purchase.version == expected_version)
            .values(
                **updates,
                version=Purchase.version + 1,
                updated_at=now,
            )
            .returning(Purchase.id)
        )
        try:
            updated_id = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc)
        if updated_id is None:
            exists_id = self._session.execute(
                select(Purchase.id).where(Purchase.id == purchase_id)
            ).scalar_one_or_none()
            if exists_id is None:
                raise NotFoundError("Purchase not found")
            raise EditConflictError()

        refreshed = self.get_purchase_by_id(purchase_id)
        assert refreshed is not None
        return refreshed

    def list_devices(
        self,
        *,
        search: str | None = None,
        status: Literal["all", "in_stock", "installed", "fault", "archived"] = "all",
        show_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[DeviceRecord], int]:
        """List devices joined with purchases; hides archived unless requested."""
        filters: list[Any] = []
        if status != "all":
            filters.append(Device.status == status)
        elif not show_archived:
            filters.append(Device.status != "archived")

        if search is not None and search.strip():
            pattern = f"%{escape_ilike(search.strip())}%"
            filters.append(
                or_(
                    Device.code.ilike(pattern, escape="\\"),
                    Device.serial_number.ilike(pattern, escape="\\"),
                    Purchase.model.ilike(pattern, escape="\\"),
                )
            )

        total = int(
            self._session.execute(
                select(func.count(Device.id))
                .join(Purchase, Device.purchase_id == Purchase.id)
                .where(*filters)
            ).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = self._session.execute(
            select(
                Device,
                Purchase,
                DeviceInstallation.company_id,
                Company.name,
                DeviceInstallation.truck_id,
                Truck.plate,
            )
            .join(Purchase, Device.purchase_id == Purchase.id)
            .outerjoin(
                DeviceInstallation,
                (DeviceInstallation.device_id == Device.id)
                & DeviceInstallation.removed_on.is_(None),
            )
            .outerjoin(Truck, DeviceInstallation.truck_id == Truck.id)
            .outerjoin(Company, DeviceInstallation.company_id == Company.id)
            .where(*filters)
            .order_by(Device.code.asc(), Device.id.asc())
            .offset(offset)
            .limit(page_size)
        ).all()
        return [
            _to_device_record(
                device,
                purchase,
                company_id=company_id,
                company_name=company_name,
                truck_id=truck_id,
                truck_plate=truck_plate,
            )
            for device, purchase, company_id, company_name, truck_id, truck_plate in rows
        ], total

    def get_device_by_id(self, device_id: int) -> DeviceRecord | None:
        """Lookup one device joined with its purchase and optional active installation."""
        row = self._session.execute(
            select(
                Device,
                Purchase,
                DeviceInstallation.company_id,
                Company.name,
                DeviceInstallation.truck_id,
                Truck.plate,
            )
            .join(Purchase, Device.purchase_id == Purchase.id)
            .outerjoin(
                DeviceInstallation,
                (DeviceInstallation.device_id == Device.id)
                & DeviceInstallation.removed_on.is_(None),
            )
            .outerjoin(Truck, DeviceInstallation.truck_id == Truck.id)
            .outerjoin(Company, DeviceInstallation.company_id == Company.id)
            .where(Device.id == device_id)
        ).one_or_none()
        if row is None:
            return None
        device, purchase, company_id, company_name, truck_id, truck_plate = row
        return _to_device_record(
            device,
            purchase,
            company_id=company_id,
            company_name=company_name,
            truck_id=truck_id,
            truck_plate=truck_plate,
        )

    def lock_device_for_update(self, device_id: int) -> DeviceRecord | None:
        """Acquire ``FOR UPDATE`` on a device row and ``FOR SHARE`` on its parent purchase row."""
        device = self._session.execute(
            select(Device).where(Device.id == device_id).with_for_update()
        ).scalar_one_or_none()
        if device is None:
            return None
        purchase = self._session.execute(
            select(Purchase).where(Purchase.id == device.purchase_id).with_for_update(read=True)
        ).scalar_one()
        return _to_device_record(device, purchase)

    def create_device(
        self,
        *,
        purchase_id: int,
        code: str,
        serial_number: str,
    ) -> DeviceRecord:
        """Insert a new ``in_stock`` device via ``session.flush()``."""
        row = Device(
            purchase_id=purchase_id,
            code=code,
            serial_number=serial_number,
            status="in_stock",
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_DEVICE_UNIQUE_MAP)

        purchase = self._session.execute(
            select(Purchase).where(Purchase.id == purchase_id)
        ).scalar_one()
        return _to_device_record(row, purchase)

    def update_device_with_version(
        self,
        *,
        device_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DeviceRecord:
        """Update device ``code``/``serial_number`` with optimistic ``version`` lock."""
        stmt = (
            update(Device)
            .where(Device.id == device_id, Device.version == expected_version)
            .values(
                **updates,
                version=Device.version + 1,
                updated_at=now,
            )
            .returning(Device.id)
        )
        try:
            updated_id = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_DEVICE_UNIQUE_MAP)

        if updated_id is None:
            exists_id = self._session.execute(
                select(Device.id).where(Device.id == device_id)
            ).scalar_one_or_none()
            if exists_id is None:
                raise NotFoundError("Device not found")
            raise EditConflictError()

        refreshed = self.get_device_by_id(device_id)
        assert refreshed is not None
        return refreshed

    def update_device_status(
        self,
        *,
        device_id: int,
        status: DeviceStatus,
        fault_on: date | None,
        fault_note: str | None,
        archived_at: datetime | None,
        archived_by: int | None,
        now: datetime,
    ) -> DeviceRecord:
        """Transition device status while always incrementing ``version`` and ``updated_at``."""
        stmt = (
            update(Device)
            .where(Device.id == device_id)
            .values(
                status=status,
                fault_on=fault_on,
                fault_note=fault_note,
                archived_at=archived_at,
                archived_by=archived_by,
                version=Device.version + 1,
                updated_at=now,
            )
            .returning(Device.id)
        )
        try:
            updated_id = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_DEVICE_UNIQUE_MAP)
        if updated_id is None:
            raise NotFoundError("Device not found")
        refreshed = self.get_device_by_id(device_id)
        assert refreshed is not None
        return refreshed
