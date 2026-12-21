"""In-memory ``InstallationRepository``: device installations and per-company history (P007).

Mirrors ``app.repositories.postgres.installation``: the partial unique indexes (one open
installation per device and per truck) raise the same ``DeviceInstalledError`` messages,
CHECK and FOREIGN KEY failures raise the same ``ValidationFailedError``s, and the enriched
listings use the same INNER joins and ordering.
"""

import dataclasses
import re
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import cast

from app.core.errors import DeviceInstalledError, NotFoundError, ValidationFailedError
from app.repositories.inmemory._helpers import paginate, utc_now
from app.repositories.inmemory.store import InMemoryStore, InstallationRow
from app.schemas.installation_schemas import (
    CompanyDeviceInstallationRecord,
    InstallationEndReason,
    InstallationRecord,
)
from app.schemas.stock_schemas import DeviceStatus

_PHONE_RE = re.compile(r"\+[1-9][0-9]{1,14}")


def _len_between(value: str | None, low: int, high: int) -> bool:
    """``char_length(value) BETWEEN low AND high``; NULL passes a CHECK."""
    return value is None or low <= len(value) <= high


def _phone_ok(value: str | None) -> bool:
    """``value ~ '^\\+[1-9][0-9]{1,14}$'``; NULL passes a CHECK."""
    return value is None or _PHONE_RE.fullmatch(value) is not None


def _end_fields_ok(r: InstallationRow) -> bool:
    fields = (r.end_reason, r.removed_on, r.removed_by_name, r.removed_by_phone, r.removed_at)
    return all(f is None for f in fields) or all(f is not None for f in fields)


_INSTALLATION_CHECKS: list[tuple[str, Callable[[InstallationRow], bool]]] = sorted(
    [
        (
            "device_installations_installer_name_check",
            lambda r: _len_between(r.installer_name, 1, 100),
        ),
        ("device_installations_installer_phone_check", lambda r: _phone_ok(r.installer_phone)),
        (
            "device_installations_end_reason_check",
            lambda r: r.end_reason is None or r.end_reason in ("removed", "fault"),
        ),
        (
            "device_installations_removed_by_name_check",
            lambda r: _len_between(r.removed_by_name, 1, 100),
        ),
        (
            "device_installations_removed_by_phone_check",
            lambda r: _phone_ok(r.removed_by_phone),
        ),
        ("device_installations_end_fields", _end_fields_ok),
        (
            "device_installations_dates_in_order",
            lambda r: r.removed_on is None or r.removed_on >= r.installed_on,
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


class InMemoryInstallationRepository:
    """In-memory implementation of ``InstallationRepository`` for device installations."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _enriched(self, inst: InstallationRow) -> CompanyDeviceInstallationRecord | None:
        """Installation INNER JOIN truck, device and the device's purchase."""
        truck = self._store.trucks.get(inst.truck_id)
        device = self._store.devices.get(inst.device_id)
        if truck is None or device is None:
            return None
        purchase = self._store.purchases.get(device.purchase_id)
        if purchase is None:
            return None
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

    def _active_where(
        self, *, device_id: int | None = None, truck_id: int | None = None
    ) -> InstallationRow | None:
        for inst in self._store.installations.values():
            if inst.removed_on is not None:
                continue
            if device_id is not None and inst.device_id == device_id:
                return inst
            if truck_id is not None and inst.truck_id == truck_id:
                return inst
        return None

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
        now = utc_now()
        row = InstallationRow(
            id=self._store.next_id("installations"),
            company_id=company_id,
            truck_id=truck_id,
            device_id=device_id,
            installer_name=installer_name,
            installer_phone=installer_phone,
            installed_on=installed_on,
            created_at=now,
            updated_at=now,
        )
        _enforce_checks(row, _INSTALLATION_CHECKS)
        # Partial unique indexes ``... WHERE removed_on IS NULL`` (device index first).
        if self._active_where(device_id=device_id) is not None:
            raise DeviceInstalledError("This device is already installed in a truck")
        if self._active_where(truck_id=truck_id) is not None:
            raise DeviceInstalledError("This truck already has an installed device")
        if device_id not in self._store.devices:
            _raise_fk_violation("device_installations_device_id_fkey")
        truck = self._store.trucks.get(truck_id)
        if truck is None or truck.company_id != company_id:
            _raise_fk_violation("device_installations_truck_same_company")
        self._store.installations[row.id] = row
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
        current = self._store.installations.get(installation_id)
        if current is None or current.removed_on is not None:
            raise NotFoundError("Active device installation not found")
        updated = dataclasses.replace(
            current,
            end_reason=end_reason,
            removed_on=removed_on,
            removed_by_name=removed_by_name,
            removed_by_phone=removed_by_phone,
            removed_at=now,
            updated_at=now,
        )
        _enforce_checks(updated, _INSTALLATION_CHECKS)
        self._store.installations[installation_id] = updated
        return InstallationRecord.model_validate(updated)

    def get_active_by_device(self, device_id: int) -> InstallationRecord | None:
        """Return the active installation for ``device_id``, or None."""
        row = self._active_where(device_id=device_id)
        return InstallationRecord.model_validate(row) if row is not None else None

    def lock_active_by_device(self, device_id: int) -> InstallationRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on the active installation for ``device_id``."""
        return self.get_active_by_device(device_id)

    def get_active_by_truck(self, truck_id: int) -> InstallationRecord | None:
        """Return the active installation for ``truck_id``, or None."""
        row = self._active_where(truck_id=truck_id)
        return InstallationRecord.model_validate(row) if row is not None else None

    def get_latest_removed_on(self, device_id: int) -> date | None:
        """Return the most recent ``removed_on`` date for ``device_id`` (P007 rule 3)."""
        dates = [
            inst.removed_on
            for inst in self._store.installations.values()
            if inst.device_id == device_id and inst.removed_on is not None
        ]
        return max(dates) if dates else None

    def get_company_installation_by_id(
        self,
        *,
        installation_id: int,
    ) -> CompanyDeviceInstallationRecord | None:
        """Fetch one enriched installation joined with truck, device, and purchase."""
        inst = self._store.installations.get(installation_id)
        if inst is None:
            return None
        return self._enriched(inst)

    def list_company_installations(
        self,
        *,
        company_id: int,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[CompanyDeviceInstallationRecord], int]:
        """List one company's active installations first, then history newest-first."""
        rows = [i for i in self._store.installations.values() if i.company_id == company_id]
        total = len(rows)
        joined = [record for record in (self._enriched(i) for i in rows) if record is not None]
        # ORDER BY (removed_on IS NOT NULL) ASC, installed_on DESC, id DESC
        joined.sort(key=lambda r: r.id, reverse=True)
        joined.sort(key=lambda r: r.installed_on, reverse=True)
        joined.sort(key=lambda r: r.removed_on is not None)
        return paginate(joined, page=page, page_size=page_size), total
