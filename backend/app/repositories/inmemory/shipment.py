"""In-memory ``ShipmentRepository``: shipments with double-booking detection (P008).

Mirrors ``app.repositories.postgres.shipment``: the partial unique indexes
``shipments_one_open_per_truck`` / ``shipments_one_open_per_driver`` raise the same
``AlreadyBookedError`` (naming the blocking shipment), CHECK and FOREIGN KEY failures raise
the same ``ValidationFailedError``s, and listings use the same LEFT joins, search and
``created_at DESC, id DESC`` ordering.
"""

import dataclasses
from collections.abc import Callable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, cast

from app.core.errors import (
    AlreadyBookedError,
    EditConflictError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.inmemory._helpers import ilike_contains, paginate, utc_now
from app.repositories.inmemory.store import InMemoryStore, ShipmentRow
from app.schemas.plate import normalize_plate
from app.schemas.shipment_schemas import (
    OpenShipmentSummary,
    ShipmentRecord,
    ShipmentStatus,
    ShipmentStatusFilter,
)

_OPEN_STATUSES = ("planned", "in_progress")

_STATUS_DISPLAY: dict[str, str] = {
    "draft": "Draft",
    "planned": "Planned",
    "in_progress": "In Progress",
    "completed": "Completed",
    "cancelled": "Cancelled",
}


def _len_between(value: str | None, low: int, high: int) -> bool:
    """``char_length(value) BETWEEN low AND high``; NULL passes a CHECK."""
    return value is None or low <= len(value) <= high


def _temp_ok(value: Decimal | None) -> bool:
    """``value BETWEEN -40 AND 40 AND value = round(value, 1)``; NULL passes a CHECK."""
    return value is None or (Decimal(-40) <= value <= Decimal(40) and value == round(value, 1))


def _planned_fields_ok(r: ShipmentRow) -> bool:
    if r.status in ("draft", "cancelled"):
        return True
    required = (
        r.company_id,
        r.truck_id,
        r.driver_id,
        r.origin,
        r.destination,
        r.temp_min_c,
        r.temp_max_c,
        r.planned_start,
        r.planned_end,
    )
    return all(value is not None for value in required)


def _cancel_fields_ok(r: ShipmentRow) -> bool:
    return (
        (r.status == "cancelled") == (r.cancel_reason is not None)
        and (r.cancel_reason is None) == (r.cancelled_by is None)
        and (r.cancel_reason is None) == (r.cancelled_at is None)
    )


_SHIPMENT_CHECKS: list[tuple[str, Callable[[ShipmentRow], bool]]] = sorted(
    [
        (
            "shipments_status_check",
            lambda r: r.status in ("draft", "planned", "in_progress", "completed", "cancelled"),
        ),
        ("shipments_origin_check", lambda r: _len_between(r.origin, 2, 100)),
        ("shipments_destination_check", lambda r: _len_between(r.destination, 2, 100)),
        ("shipments_temp_min_c_check", lambda r: _temp_ok(r.temp_min_c)),
        ("shipments_temp_max_c_check", lambda r: _temp_ok(r.temp_max_c)),
        ("shipments_cancel_reason_check", lambda r: _len_between(r.cancel_reason, 2, 200)),
        ("shipments_version_check", lambda r: r.version >= 1),
        (
            "shipments_no_company_no_resources",
            lambda r: r.company_id is not None or (r.truck_id is None and r.driver_id is None),
        ),
        ("shipments_planned_fields_required", _planned_fields_ok),
        (
            "shipments_limits_in_order",
            lambda r: r.temp_min_c is None or r.temp_max_c is None or r.temp_min_c <= r.temp_max_c,
        ),
        (
            "shipments_planned_times_in_order",
            lambda r: (
                r.planned_start is None or r.planned_end is None or r.planned_end > r.planned_start
            ),
        ),
        (
            "shipments_actual_times_in_order",
            lambda r: (
                r.actual_start is None or r.actual_end is None or r.actual_end >= r.actual_start
            ),
        ),
        (
            "shipments_unstarted_has_no_actual_start",
            lambda r: r.status not in ("draft", "planned") or r.actual_start is None,
        ),
        (
            "shipments_started_has_actual_start",
            lambda r: r.status not in ("in_progress", "completed") or r.actual_start is not None,
        ),
        (
            "shipments_completed_actual_end",
            lambda r: (r.status == "completed") == (r.actual_end is not None),
        ),
        ("shipments_cancel_fields", _cancel_fields_ok),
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


class InMemoryShipmentRepository:
    """In-memory implementation of ``ShipmentRepository`` for shipments."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    # -- internal helpers -------------------------------------------------------------

    def _open_shipment_where(
        self, *, truck_id: int | None = None, driver_id: int | None = None
    ) -> ShipmentRow | None:
        """``WHERE truck_id = :t`` (or ``driver_id = :d``) ``AND status IN open`` ... first()."""
        for row in sorted(self._store.shipments.values(), key=lambda s: s.id):
            if row.status not in _OPEN_STATUSES:
                continue
            if truck_id is not None and row.truck_id == truck_id:
                return row
            if driver_id is not None and row.driver_id == driver_id:
                return row
        return None

    def _raise_booked_error(
        self,
        *,
        constraint: str,
        truck_id: int | None,
        driver_id: int | None,
    ) -> None:
        if constraint == "shipments_one_open_per_truck":
            conflict = (
                self._open_shipment_where(truck_id=truck_id) if truck_id is not None else None
            )
            if conflict is not None:
                label = _STATUS_DISPLAY.get(conflict.status, conflict.status)
                msg = (
                    f"This truck is already on shipment {conflict.code} ({label}). "
                    "Choose another truck."
                )
                details: dict[str, Any] = {
                    "field": "truck_id",
                    "shipment_code": conflict.code,
                    "shipment_status": conflict.status,
                }
            else:
                msg = "This truck is already booked on another open shipment."
                details = {"field": "truck_id"}
            raise AlreadyBookedError(msg, details=details)

        conflict = self._open_shipment_where(driver_id=driver_id) if driver_id is not None else None
        if conflict is not None:
            label = _STATUS_DISPLAY.get(conflict.status, conflict.status)
            msg = (
                f"This driver is already on shipment {conflict.code} ({label}). "
                "Choose another driver."
            )
            details = {
                "field": "driver_id",
                "shipment_code": conflict.code,
                "shipment_status": conflict.status,
            }
        else:
            msg = "This driver is already booked on another open shipment."
            details = {"field": "driver_id"}
        raise AlreadyBookedError(msg, details=details)

    def _booking_violation(self, row: ShipmentRow) -> str | None:
        """Which partial unique index (truck first, then driver) ``row`` would violate."""
        if row.status not in _OPEN_STATUSES:
            return None
        others = [
            s
            for s in self._store.shipments.values()
            if s.id != row.id and s.status in _OPEN_STATUSES
        ]
        if row.truck_id is not None and any(s.truck_id == row.truck_id for s in others):
            return "shipments_one_open_per_truck"
        if row.driver_id is not None and any(s.driver_id == row.driver_id for s in others):
            return "shipments_one_open_per_driver"
        return None

    def _check_foreign_keys(self, row: ShipmentRow, old: ShipmentRow | None) -> None:
        """FOREIGN KEYs (MATCH SIMPLE), re-checked on UPDATE only when the key changed."""

        def changed(*columns: str) -> bool:
            return old is None or any(getattr(old, c) != getattr(row, c) for c in columns)

        if (
            changed("company_id")
            and row.company_id is not None
            and row.company_id not in self._store.companies
        ):
            _raise_fk_violation("shipments_company_id_fkey")
        if (
            changed("cancelled_by")
            and row.cancelled_by is not None
            and row.cancelled_by not in self._store.admin_users
        ):
            _raise_fk_violation("shipments_cancelled_by_fkey")
        if changed("company_id", "truck_id") and (
            row.company_id is not None and row.truck_id is not None
        ):
            truck = self._store.trucks.get(row.truck_id)
            if truck is None or truck.company_id != row.company_id:
                _raise_fk_violation("shipments_truck_same_company")
        if changed("company_id", "driver_id") and (
            row.company_id is not None and row.driver_id is not None
        ):
            driver = self._store.drivers.get(row.driver_id)
            if driver is None or driver.company_id != row.company_id:
                _raise_fk_violation("shipments_driver_same_company")

    def _to_record(self, shipment: ShipmentRow) -> ShipmentRecord:
        """The LEFT-joined DTO built by ``_base_enriched_select`` in the PostgreSQL module."""
        store = self._store
        company = (
            store.companies.get(shipment.company_id) if shipment.company_id is not None else None
        )
        truck = store.trucks.get(shipment.truck_id) if shipment.truck_id is not None else None
        driver = store.drivers.get(shipment.driver_id) if shipment.driver_id is not None else None
        inst = None
        if shipment.truck_id is not None:
            inst = next(
                (
                    i
                    for i in store.installations.values()
                    if i.truck_id == shipment.truck_id and i.removed_on is None
                ),
                None,
            )
        device = store.devices.get(inst.device_id) if inst is not None else None
        admin = (
            store.admin_users.get(shipment.cancelled_by)
            if shipment.cancelled_by is not None
            else None
        )
        truck_archived_at = truck.archived_at if truck is not None else None
        driver_archived_at = driver.archived_at if driver is not None else None
        return ShipmentRecord(
            id=shipment.id,
            code=shipment.code,
            status=cast(ShipmentStatus, shipment.status),
            company_id=shipment.company_id,
            company_name=company.name if company is not None else None,
            company_is_active=company.is_active if company is not None else None,
            truck_id=shipment.truck_id,
            truck_plate=truck.plate if truck is not None else None,
            truck_archived=(truck_archived_at is not None)
            if shipment.truck_id is not None
            else None,
            driver_id=shipment.driver_id,
            driver_name=driver.full_name if driver is not None else None,
            driver_archived=(driver_archived_at is not None)
            if shipment.driver_id is not None
            else None,
            device_id=inst.device_id if inst is not None else None,
            device_code=device.code if device is not None else None,
            origin=shipment.origin,
            destination=shipment.destination,
            temp_min_c=shipment.temp_min_c,
            temp_max_c=shipment.temp_max_c,
            planned_start=shipment.planned_start,
            planned_end=shipment.planned_end,
            actual_start=shipment.actual_start,
            actual_end=shipment.actual_end,
            cancel_reason=shipment.cancel_reason,
            cancelled_by=shipment.cancelled_by,
            cancelled_by_name=admin.full_name if admin is not None else None,
            cancelled_at=shipment.cancelled_at,
            version=shipment.version,
            created_at=shipment.created_at,
            updated_at=shipment.updated_at,
        )

    def _matches_search(self, shipment: ShipmentRow, term: str, plate_term: str) -> bool:
        store = self._store
        company = (
            store.companies.get(shipment.company_id) if shipment.company_id is not None else None
        )
        driver = store.drivers.get(shipment.driver_id) if shipment.driver_id is not None else None
        if ilike_contains(shipment.code, term):
            return True
        if company is not None and ilike_contains(company.name, term):
            return True
        if driver is not None and ilike_contains(driver.full_name, term):
            return True
        if plate_term and shipment.truck_id is not None:
            truck = store.trucks.get(shipment.truck_id)
            if truck is not None and ilike_contains(truck.plate, plate_term):
                return True
        return False

    # -- contract ---------------------------------------------------------------------

    def list_shipments(
        self,
        *,
        company_id: int | None = None,
        status: ShipmentStatusFilter = "all",
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[ShipmentRecord], int]:
        """List shipments newest-first (all or scoped to one company)."""
        rows = list(self._store.shipments.values())
        if company_id is not None:
            rows = [s for s in rows if s.company_id == company_id]
        if status != "all":
            rows = [s for s in rows if s.status == status]
        if search is not None and search.strip():
            term = search.strip()
            plate_term = normalize_plate(term)
            rows = [s for s in rows if self._matches_search(s, term, plate_term)]
        total = len(rows)
        rows.sort(key=lambda s: (s.created_at, s.id), reverse=True)
        return [self._to_record(s) for s in paginate(rows, page=page, page_size=page_size)], total

    def get_shipment_by_id(self, shipment_id: int) -> ShipmentRecord | None:
        """Fetch one enriched shipment by ID."""
        shipment = self._store.shipments.get(shipment_id)
        if shipment is None:
            return None
        return self._to_record(shipment)

    def lock_shipment_for_update(self, shipment_id: int) -> ShipmentRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a shipment row, then return enriched DTO."""
        return self.get_shipment_by_id(shipment_id)

    def create_shipment(
        self,
        *,
        status: ShipmentStatus,
        company_id: int | None,
        truck_id: int | None,
        driver_id: int | None,
        origin: str | None,
        destination: str | None,
        temp_min_c: Decimal | None,
        temp_max_c: Decimal | None,
        planned_start: datetime | None,
        planned_end: datetime | None,
    ) -> ShipmentRecord:
        """Insert a shipment inside a savepoint so double-booking conflicts can report the
        blocker."""
        now = utc_now()
        row = ShipmentRow(
            id=self._store.next_id("shipments"),
            code=self._store.next_shipment_code(),
            company_id=company_id,
            truck_id=truck_id,
            driver_id=driver_id,
            origin=origin,
            destination=destination,
            temp_min_c=temp_min_c,
            temp_max_c=temp_max_c,
            planned_start=planned_start,
            planned_end=planned_end,
            created_at=now,
            updated_at=now,
            status=status,
        )
        _enforce_checks(row, _SHIPMENT_CHECKS)
        constraint = self._booking_violation(row)
        if constraint is not None:
            self._raise_booked_error(constraint=constraint, truck_id=truck_id, driver_id=driver_id)
        self._check_foreign_keys(row, None)
        self._store.shipments[row.id] = row
        return self._to_record(row)

    def update_shipment_with_version(
        self,
        *,
        shipment_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
        effective_truck_id: int | None,
        effective_driver_id: int | None,
    ) -> ShipmentRecord:
        """Update a shipment with optimistic ``version`` locking and double-booking translation."""
        current = self._store.shipments.get(shipment_id)
        if current is None:
            raise NotFoundError("Shipment not found")
        if current.version != expected_version:
            raise EditConflictError()
        updated = dataclasses.replace(
            current, **updates, version=current.version + 1, updated_at=now
        )
        _enforce_checks(updated, _SHIPMENT_CHECKS)
        constraint = self._booking_violation(updated)
        if constraint is not None:
            self._raise_booked_error(
                constraint=constraint,
                truck_id=effective_truck_id,
                driver_id=effective_driver_id,
            )
        self._check_foreign_keys(updated, current)
        self._store.shipments[shipment_id] = updated
        return self._to_record(updated)

    def find_open_shipment_for_truck(self, truck_id: int) -> OpenShipmentSummary | None:
        """Return the open (Planned or In Progress) shipment using ``truck_id``, if any."""
        row = self._open_shipment_where(truck_id=truck_id)
        if row is None:
            return None
        return OpenShipmentSummary(
            id=row.id,
            code=row.code,
            status=cast(Literal["planned", "in_progress"], row.status),
        )

    def find_open_shipment_for_driver(self, driver_id: int) -> OpenShipmentSummary | None:
        """Return the open (Planned or In Progress) shipment using ``driver_id``, if any."""
        row = self._open_shipment_where(driver_id=driver_id)
        if row is None:
            return None
        return OpenShipmentSummary(
            id=row.id,
            code=row.code,
            status=cast(Literal["planned", "in_progress"], row.status),
        )
