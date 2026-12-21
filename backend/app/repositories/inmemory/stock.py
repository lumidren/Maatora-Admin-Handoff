"""In-memory ``StockRepository``: purchases, devices and receipts without PostgreSQL.

Mirrors ``app.repositories.postgres.stock`` query for query: the same ordering and
tie-breakers, ILIKE search, joins (INNER to purchases, LEFT to the active installation,
its truck and company), CHECK/UNIQUE/FOREIGN KEY outcomes, optimistic version locks and
``updated_at`` stamping.
"""

import dataclasses
from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, cast
from uuid import UUID

from app.core.errors import (
    AlreadyExistsError,
    EditConflictError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.inmemory._helpers import ilike_contains, paginate, utc_now
from app.repositories.inmemory.store import (
    DeviceRow,
    InMemoryStore,
    InstallationRow,
    PurchaseRow,
)
from app.schemas.company_schemas import StoredFileRecord
from app.schemas.stock_schemas import DeviceRecord, DeviceStatus, PurchaseRecord

_DEVICE_UNIQUE_MAP: dict[str, tuple[str, dict[str, str]]] = {
    "devices_code_key": ("A device with this Device ID already exists", {"field": "code"}),
    "devices_serial_number_key": (
        "A device with this serial number already exists",
        {"field": "serial_number"},
    ),
}
_CENTS = Decimal("0.01")


def _len_between(value: str | None, low: int, high: int) -> bool:
    """``char_length(value) BETWEEN low AND high``; NULL passes a CHECK."""
    return value is None or low <= len(value) <= high


_PURCHASE_CHECKS: list[tuple[str, Callable[[PurchaseRow], bool]]] = sorted(
    [
        ("purchases_model_check", lambda r: _len_between(r.model, 1, 100)),
        ("purchases_quantity_check", lambda r: r.quantity >= 1),
        ("purchases_bought_by_check", lambda r: _len_between(r.bought_by, 1, 100)),
        ("purchases_received_by_check", lambda r: _len_between(r.received_by, 1, 100)),
        ("purchases_supplier_check", lambda r: _len_between(r.supplier, 1, 100)),
        ("purchases_total_cost_check", lambda r: r.total_cost is None or r.total_cost >= 0),
        ("purchases_currency_check", lambda r: r.currency == "EGP"),
        ("purchases_version_check", lambda r: r.version >= 1),
    ],
    key=lambda check: check[0],
)

_DEVICE_CHECKS: list[tuple[str, Callable[[DeviceRow], bool]]] = sorted(
    [
        ("devices_code_check", lambda r: _len_between(r.code, 1, 100)),
        ("devices_serial_number_check", lambda r: _len_between(r.serial_number, 1, 100)),
        (
            "devices_status_check",
            lambda r: r.status in ("in_stock", "installed", "fault", "archived"),
        ),
        ("devices_fault_note_check", lambda r: _len_between(r.fault_note, 1, 500)),
        ("devices_version_check", lambda r: r.version >= 1),
        (
            "devices_fault_fields",
            lambda r: (
                (r.status == "fault") == (r.fault_on is not None)
                and (r.fault_on is None) == (r.fault_note is None)
            ),
        ),
        (
            "devices_archived_fields",
            lambda r: (
                (r.status == "archived") == (r.archived_at is not None)
                and (r.archived_at is None) == (r.archived_by is None)
            ),
        ),
    ],
    key=lambda check: check[0],
)


def _enforce_checks[R](row: R, checks: Sequence[tuple[str, Callable[[R], bool]]]) -> None:
    """Raise what ``translate_integrity_error`` raises for the first failing CHECK (name order)."""
    for name, passes in checks:
        if not passes(row):
            raise ValidationFailedError(
                "Database validation constraint failed", details={"constraint": name}
            )


def _raise_fk_violation(constraint: str) -> None:
    raise ValidationFailedError(
        "Referenced record does not exist or violates company isolation",
        details={"constraint": constraint},
    )


def _raise_unmapped_unique(table: str, constraint: str) -> None:
    """A UNIQUE violation with no domain mapping: the untranslated error surfaces (HTTP 500)."""
    raise ValueError(f'duplicate key value violates unique constraint "{constraint}" ({table})')


def _numeric_12_2(value: Decimal | None) -> Decimal | None:
    """Store a value the way a ``numeric(12,2)`` column does (round half away from zero)."""
    if value is None:
        return None
    return value.quantize(_CENTS, rounding=ROUND_HALF_UP)


def _to_purchase_record(
    purchase: PurchaseRow,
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
    device: DeviceRow,
    purchase: PurchaseRow,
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


class InMemoryStockRepository:
    """In-memory implementation of ``StockRepository`` for device purchases and devices."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    # -- internal helpers -------------------------------------------------------------

    def _registered_count(self, purchase_id: int) -> int:
        return sum(1 for d in self._store.devices.values() if d.purchase_id == purchase_id)

    def _receipt_meta(self, purchase: PurchaseRow) -> tuple[str | None, int | None]:
        """``LEFT JOIN stored_files ON purchases.receipt_file_id = stored_files.id``."""
        if purchase.receipt_file_id is None:
            return None, None
        stored = self._store.stored_files.get(purchase.receipt_file_id)
        if stored is None:
            return None, None
        return stored.original_name, stored.size_bytes

    def _purchase_record(self, purchase: PurchaseRow) -> PurchaseRecord:
        orig_name, size_bytes = self._receipt_meta(purchase)
        return _to_purchase_record(
            purchase,
            registered_count=self._registered_count(purchase.id),
            receipt_original_name=orig_name,
            receipt_size_bytes=size_bytes,
        )

    def _active_installation(self, device_id: int) -> InstallationRow | None:
        for inst in self._store.installations.values():
            if inst.device_id == device_id and inst.removed_on is None:
                return inst
        return None

    def _enriched_device(self, device: DeviceRow) -> DeviceRecord | None:
        """Device INNER JOIN purchase, LEFT JOIN active installation, its truck and company."""
        purchase = self._store.purchases.get(device.purchase_id)
        if purchase is None:
            return None
        inst = self._active_installation(device.id)
        if inst is None:
            return _to_device_record(device, purchase)
        truck = self._store.trucks.get(inst.truck_id)
        company = self._store.companies.get(inst.company_id)
        return _to_device_record(
            device,
            purchase,
            company_id=inst.company_id,
            company_name=company.name if company is not None else None,
            truck_id=inst.truck_id,
            truck_plate=truck.plate if truck is not None else None,
        )

    def _validate_purchase(self, row: PurchaseRow, old: PurchaseRow | None) -> None:
        _enforce_checks(row, _PURCHASE_CHECKS)
        if row.receipt_file_id is not None and any(
            other.id != row.id and other.receipt_file_id == row.receipt_file_id
            for other in self._store.purchases.values()
        ):
            _raise_unmapped_unique("purchases", "purchases_receipt_file_key")
        fk_changed = old is None or old.receipt_file_id != row.receipt_file_id
        if (
            fk_changed
            and row.receipt_file_id is not None
            and row.receipt_file_id not in self._store.stored_files
        ):
            _raise_fk_violation("purchases_receipt_file_id_fkey")

    def _validate_device(self, row: DeviceRow, old: DeviceRow | None) -> None:
        _enforce_checks(row, _DEVICE_CHECKS)
        for constraint, column in (
            ("devices_code_key", "code"),
            ("devices_serial_number_key", "serial_number"),
        ):
            value = getattr(row, column)
            if any(
                other.id != row.id and getattr(other, column) == value
                for other in self._store.devices.values()
            ):
                message, details = _DEVICE_UNIQUE_MAP[constraint]
                raise AlreadyExistsError(message, details=details)
        if (old is None or old.purchase_id != row.purchase_id) and (
            row.purchase_id not in self._store.purchases
        ):
            _raise_fk_violation("devices_purchase_id_fkey")
        if (
            (old is None or old.archived_by != row.archived_by)
            and row.archived_by is not None
            and row.archived_by not in self._store.admin_users
        ):
            _raise_fk_violation("devices_archived_by_fkey")

    # -- purchases --------------------------------------------------------------------

    def list_purchases(
        self,
        *,
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[PurchaseRecord], int]:
        """List purchases newest-first with correlated registered_count (never duplicates rows)."""
        rows = list(self._store.purchases.values())
        if search is not None and search.strip():
            term = search.strip()
            rows = [
                p
                for p in rows
                if ilike_contains(p.model, term)
                or ilike_contains(p.supplier, term)
                or ilike_contains(p.bought_by, term)
                or ilike_contains(p.received_by, term)
            ]
        total = len(rows)
        rows.sort(key=lambda p: (p.purchased_on, p.id), reverse=True)
        items = [self._purchase_record(p) for p in paginate(rows, page=page, page_size=page_size)]
        return items, total

    def get_purchase_by_id(self, purchase_id: int) -> PurchaseRecord | None:
        """Lookup one purchase with its registered device count and optional receipt metadata."""
        purchase = self._store.purchases.get(purchase_id)
        if purchase is None:
            return None
        return self._purchase_record(purchase)

    def lock_purchase_for_update(self, purchase_id: int) -> PurchaseRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a purchase row before
        quantity/registration checks."""
        return self.get_purchase_by_id(purchase_id)

    def count_registered_devices(self, purchase_id: int) -> int:
        """Count all devices registered under ``purchase_id`` (including archived)."""
        return self._registered_count(purchase_id)

    def get_earliest_device_fault_on(self, purchase_id: int) -> date | None:
        """Return the earliest ``fault_on`` date among devices from ``purchase_id``."""
        dates = [
            d.fault_on
            for d in self._store.devices.values()
            if d.purchase_id == purchase_id and d.fault_on is not None
        ]
        return min(dates) if dates else None

    def get_earliest_installed_on_for_purchase(self, purchase_id: int) -> date | None:
        """Return the earliest ``installed_on`` date among devices from ``purchase_id``."""
        devices = self._store.devices
        dates = [
            inst.installed_on
            for inst in self._store.installations.values()
            if inst.device_id in devices and devices[inst.device_id].purchase_id == purchase_id
        ]
        return min(dates) if dates else None

    def get_purchase_receipt_file(self, purchase_id: int) -> StoredFileRecord | None:
        """Return the ``StoredFileRecord`` for a purchase's receipt PDF, or None if absent."""
        purchase = self._store.purchases.get(purchase_id)
        if purchase is None or purchase.receipt_file_id is None:
            return None
        stored = self._store.stored_files.get(purchase.receipt_file_id)
        if stored is None:
            return None
        return StoredFileRecord.model_validate(stored)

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
        now = utc_now()
        row = PurchaseRow(
            id=self._store.next_id("purchases"),
            purchased_on=purchased_on,
            model=model,
            quantity=quantity,
            bought_by=bought_by,
            received_by=received_by,
            supplier=supplier,
            total_cost=_numeric_12_2(total_cost),
            receipt_file_id=receipt_file_id,
            created_at=now,
            updated_at=now,
            currency="EGP",
        )
        self._validate_purchase(row, None)
        self._store.purchases[row.id] = row
        # The ORM object keeps the Python value it was given until it is reloaded.
        return _to_purchase_record(
            dataclasses.replace(row, total_cost=total_cost),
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
        current = self._store.purchases.get(purchase_id)
        if current is None:
            raise NotFoundError("Purchase not found")
        if current.version != expected_version:
            raise EditConflictError()
        updated = dataclasses.replace(
            current, **updates, version=current.version + 1, updated_at=now
        )
        updated.total_cost = _numeric_12_2(updated.total_cost)
        self._validate_purchase(updated, current)
        self._store.purchases[purchase_id] = updated
        refreshed = self.get_purchase_by_id(purchase_id)
        assert refreshed is not None
        return refreshed

    # -- devices ----------------------------------------------------------------------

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
        purchases = self._store.purchases
        rows = [d for d in self._store.devices.values() if d.purchase_id in purchases]
        if status != "all":
            rows = [d for d in rows if d.status == status]
        elif not show_archived:
            rows = [d for d in rows if d.status != "archived"]
        if search is not None and search.strip():
            term = search.strip()
            rows = [
                d
                for d in rows
                if ilike_contains(d.code, term)
                or ilike_contains(d.serial_number, term)
                or ilike_contains(purchases[d.purchase_id].model, term)
            ]
        total = len(rows)
        rows.sort(key=lambda d: (d.code, d.id))
        items: list[DeviceRecord] = []
        for device in paginate(rows, page=page, page_size=page_size):
            record = self._enriched_device(device)
            assert record is not None
            items.append(record)
        return items, total

    def get_device_by_id(self, device_id: int) -> DeviceRecord | None:
        """Lookup one device joined with its purchase and optional active installation."""
        device = self._store.devices.get(device_id)
        if device is None:
            return None
        return self._enriched_device(device)

    def lock_device_for_update(self, device_id: int) -> DeviceRecord | None:
        """Acquire ``FOR UPDATE`` on a device row and ``FOR SHARE`` on its parent purchase row."""
        device = self._store.devices.get(device_id)
        if device is None:
            return None
        purchase = self._store.purchases[device.purchase_id]
        return _to_device_record(device, purchase)

    def create_device(
        self,
        *,
        purchase_id: int,
        code: str,
        serial_number: str,
    ) -> DeviceRecord:
        """Insert a new ``in_stock`` device via ``session.flush()``."""
        now = utc_now()
        row = DeviceRow(
            id=self._store.next_id("devices"),
            code=code,
            serial_number=serial_number,
            purchase_id=purchase_id,
            created_at=now,
            updated_at=now,
            status="in_stock",
        )
        self._validate_device(row, None)
        self._store.devices[row.id] = row
        return _to_device_record(row, self._store.purchases[purchase_id])

    def update_device_with_version(
        self,
        *,
        device_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DeviceRecord:
        """Update device ``code``/``serial_number`` with optimistic ``version`` lock."""
        current = self._store.devices.get(device_id)
        if current is None:
            raise NotFoundError("Device not found")
        if current.version != expected_version:
            raise EditConflictError()
        updated = dataclasses.replace(
            current, **updates, version=current.version + 1, updated_at=now
        )
        self._validate_device(updated, current)
        self._store.devices[device_id] = updated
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
        current = self._store.devices.get(device_id)
        if current is None:
            raise NotFoundError("Device not found")
        updated = dataclasses.replace(
            current,
            status=status,
            fault_on=fault_on,
            fault_note=fault_note,
            archived_at=archived_at,
            archived_by=archived_by,
            version=current.version + 1,
            updated_at=now,
        )
        self._validate_device(updated, current)
        self._store.devices[device_id] = updated
        refreshed = self.get_device_by_id(device_id)
        assert refreshed is not None
        return refreshed
