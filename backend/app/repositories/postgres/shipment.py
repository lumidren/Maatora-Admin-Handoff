"""Layer-4 repository for shipments with double-booking detection and enriched lookups (P008)."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, cast

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AlreadyBookedError, EditConflictError, NotFoundError
from app.models.auth import AdminUser
from app.models.company import Company
from app.models.driver import Driver
from app.models.installation import DeviceInstallation
from app.models.shipment import Shipment
from app.models.stock import Device
from app.models.truck import Truck
from app.repositories.query_utils import (
    escape_ilike,
    extract_pg_error_info,
    translate_integrity_error,
)
from app.schemas.plate import normalize_plate
from app.schemas.shipment_schemas import (
    OpenShipmentSummary,
    ShipmentRecord,
    ShipmentStatus,
    ShipmentStatusFilter,
)

_PG_UNIQUE_VIOLATION = "23505"
_BOOKED_CONSTRAINTS = frozenset(
    {
        "shipments_one_open_per_truck",
        "shipments_one_open_per_driver",
    }
)


def _base_enriched_select() -> Any:
    return (
        select(
            Shipment,
            Company.name,
            Company.is_active,
            Truck.plate,
            Truck.archived_at,
            Driver.full_name,
            Driver.archived_at,
            DeviceInstallation.device_id,
            Device.code,
            AdminUser.full_name,
        )
        .outerjoin(Company, Shipment.company_id == Company.id)
        .outerjoin(Truck, Shipment.truck_id == Truck.id)
        .outerjoin(Driver, Shipment.driver_id == Driver.id)
        .outerjoin(
            DeviceInstallation,
            (DeviceInstallation.truck_id == Shipment.truck_id)
            & DeviceInstallation.removed_on.is_(None),
        )
        .outerjoin(Device, DeviceInstallation.device_id == Device.id)
        .outerjoin(AdminUser, Shipment.cancelled_by == AdminUser.id)
    )


def _to_shipment_record(row: Any) -> ShipmentRecord:
    (
        shipment,
        company_name,
        company_is_active,
        truck_plate,
        truck_archived_at,
        driver_name,
        driver_archived_at,
        device_id,
        device_code,
        cancelled_by_name,
    ) = row
    return ShipmentRecord(
        id=shipment.id,
        code=shipment.code,
        status=cast(ShipmentStatus, shipment.status),
        company_id=shipment.company_id,
        company_name=company_name,
        company_is_active=company_is_active,
        truck_id=shipment.truck_id,
        truck_plate=truck_plate,
        truck_archived=(truck_archived_at is not None) if shipment.truck_id is not None else None,
        driver_id=shipment.driver_id,
        driver_name=driver_name,
        driver_archived=(driver_archived_at is not None)
        if shipment.driver_id is not None
        else None,
        device_id=device_id,
        device_code=device_code,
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
        cancelled_by_name=cancelled_by_name,
        cancelled_at=shipment.cancelled_at,
        version=shipment.version,
        created_at=shipment.created_at,
        updated_at=shipment.updated_at,
    )


_STATUS_DISPLAY: dict[str, str] = {
    "draft": "Draft",
    "planned": "Planned",
    "in_progress": "In Progress",
    "completed": "Completed",
    "cancelled": "Cancelled",
}


class PostgresShipmentRepository:
    """PostgreSQL implementation of ``ShipmentRepository`` for shipments."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _raise_booked_error(
        self,
        exc: IntegrityError,
        *,
        constraint: str,
        truck_id: int | None,
        driver_id: int | None,
    ) -> None:
        if constraint == "shipments_one_open_per_truck":
            conflict = (
                self._session.execute(
                    select(Shipment.code, Shipment.status).where(
                        Shipment.truck_id == truck_id,
                        Shipment.status.in_(("planned", "in_progress")),
                    )
                ).first()
                if truck_id is not None
                else None
            )
            if conflict is not None:
                code, st = conflict
                label = _STATUS_DISPLAY.get(str(st), str(st))
                msg = f"This truck is already on shipment {code} ({label}). Choose another truck."
                details = {"field": "truck_id", "shipment_code": code, "shipment_status": st}
            else:
                msg = "This truck is already booked on another open shipment."
                details = {"field": "truck_id"}
            raise AlreadyBookedError(msg, details=details) from exc

        conflict = (
            self._session.execute(
                select(Shipment.code, Shipment.status).where(
                    Shipment.driver_id == driver_id,
                    Shipment.status.in_(("planned", "in_progress")),
                )
            ).first()
            if driver_id is not None
            else None
        )
        if conflict is not None:
            code, st = conflict
            label = _STATUS_DISPLAY.get(str(st), str(st))
            msg = f"This driver is already on shipment {code} ({label}). Choose another driver."
            details = {"field": "driver_id", "shipment_code": code, "shipment_status": st}
        else:
            msg = "This driver is already booked on another open shipment."
            details = {"field": "driver_id"}
        raise AlreadyBookedError(msg, details=details) from exc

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
        filters: list[Any] = []
        if company_id is not None:
            filters.append(Shipment.company_id == company_id)
        if status != "all":
            filters.append(Shipment.status == status)

        if search is not None and search.strip():
            raw_pattern = f"%{escape_ilike(search.strip())}%"
            clauses: list[Any] = [
                Shipment.code.ilike(raw_pattern, escape="\\"),
                Company.name.ilike(raw_pattern, escape="\\"),
                Driver.full_name.ilike(raw_pattern, escape="\\"),
            ]
            plate_term = normalize_plate(search.strip())
            if plate_term:
                plate_pattern = f"%{escape_ilike(plate_term)}%"
                clauses.append(Truck.plate.ilike(plate_pattern, escape="\\"))
            filters.append(or_(*clauses))

        total = int(
            self._session.execute(
                select(func.count(Shipment.id))
                .outerjoin(Company, Shipment.company_id == Company.id)
                .outerjoin(Truck, Shipment.truck_id == Truck.id)
                .outerjoin(Driver, Shipment.driver_id == Driver.id)
                .where(*filters)
            ).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = self._session.execute(
            _base_enriched_select()
            .where(*filters)
            .order_by(Shipment.created_at.desc(), Shipment.id.desc())
            .offset(offset)
            .limit(page_size)
        ).all()
        return [_to_shipment_record(row) for row in rows], total

    def get_shipment_by_id(self, shipment_id: int) -> ShipmentRecord | None:
        """Fetch one enriched shipment by ID."""
        row = self._session.execute(
            _base_enriched_select().where(Shipment.id == shipment_id)
        ).one_or_none()
        if row is None:
            return None
        return _to_shipment_record(row)

    def lock_shipment_for_update(self, shipment_id: int) -> ShipmentRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a shipment row, then return enriched DTO."""
        locked_id = self._session.execute(
            select(Shipment.id).where(Shipment.id == shipment_id).with_for_update()
        ).scalar_one_or_none()
        if locked_id is None:
            return None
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
        row = Shipment(
            status=status,
            company_id=company_id,
            truck_id=truck_id,
            driver_id=driver_id,
            origin=origin,
            destination=destination,
            temp_min_c=temp_min_c,
            temp_max_c=temp_max_c,
            planned_start=planned_start,
            planned_end=planned_end,
        )
        try:
            with self._session.begin_nested():
                self._session.add(row)
                self._session.flush()
        except IntegrityError as exc:
            sqlstate, constraint = extract_pg_error_info(exc)
            if sqlstate == _PG_UNIQUE_VIOLATION and constraint in _BOOKED_CONSTRAINTS:
                assert constraint is not None
                self._raise_booked_error(
                    exc, constraint=constraint, truck_id=truck_id, driver_id=driver_id
                )
            translate_integrity_error(exc)

        enriched = self.get_shipment_by_id(row.id)
        assert enriched is not None
        return enriched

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
        stmt = (
            update(Shipment)
            .where(Shipment.id == shipment_id, Shipment.version == expected_version)
            .values(
                **updates,
                version=Shipment.version + 1,
                updated_at=now,
            )
            .returning(Shipment.id)
        )
        try:
            with self._session.begin_nested():
                updated_id = self._session.execute(stmt).scalar_one_or_none()
                self._session.flush()
        except IntegrityError as exc:
            sqlstate, constraint = extract_pg_error_info(exc)
            if sqlstate == _PG_UNIQUE_VIOLATION and constraint in _BOOKED_CONSTRAINTS:
                assert constraint is not None
                self._raise_booked_error(
                    exc,
                    constraint=constraint,
                    truck_id=effective_truck_id,
                    driver_id=effective_driver_id,
                )
            translate_integrity_error(exc)

        if updated_id is None:
            exists_id = self._session.execute(
                select(Shipment.id).where(Shipment.id == shipment_id)
            ).scalar_one_or_none()
            if exists_id is None:
                raise NotFoundError("Shipment not found")
            raise EditConflictError()

        refreshed = self.get_shipment_by_id(shipment_id)
        assert refreshed is not None
        return refreshed

    def find_open_shipment_for_truck(self, truck_id: int) -> OpenShipmentSummary | None:
        """Return the open (Planned or In Progress) shipment using ``truck_id``, if any."""
        row = self._session.execute(
            select(Shipment.id, Shipment.code, Shipment.status).where(
                Shipment.truck_id == truck_id,
                Shipment.status.in_(("planned", "in_progress")),
            )
        ).first()
        if row is None:
            return None
        shipment_id, code, status_val = row
        return OpenShipmentSummary(
            id=int(shipment_id),
            code=str(code),
            status=cast(Literal["planned", "in_progress"], str(status_val)),
        )

    def find_open_shipment_for_driver(self, driver_id: int) -> OpenShipmentSummary | None:
        """Return the open (Planned or In Progress) shipment using ``driver_id``, if any."""
        row = self._session.execute(
            select(Shipment.id, Shipment.code, Shipment.status).where(
                Shipment.driver_id == driver_id,
                Shipment.status.in_(("planned", "in_progress")),
            )
        ).first()
        if row is None:
            return None
        shipment_id, code, status_val = row
        return OpenShipmentSummary(
            id=int(shipment_id),
            code=str(code),
            status=cast(Literal["planned", "in_progress"], str(status_val)),
        )
