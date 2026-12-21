"""Layer-4 repository for company trucks and 90-day archived truck cleanup."""

from datetime import datetime
from typing import Any

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import EditConflictError, NotFoundError
from app.models.installation import DeviceInstallation
from app.models.shipment import Shipment
from app.models.truck import Truck
from app.repositories.query_utils import escape_ilike, translate_integrity_error
from app.schemas.activity_schemas import CleanupRemoval
from app.schemas.plate import normalize_plate
from app.schemas.truck_schemas import TruckRecord

_TRUCK_UNIQUE_MAP = {
    "trucks_plate_active_key": (
        "An active truck with this plate already exists",
        {"field": "plate"},
    ),
}


class PostgresTruckRepository:
    """PostgreSQL implementation of ``TruckRepository`` for company trucks."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_trucks(
        self,
        *,
        company_id: int,
        search: str | None = None,
        show_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[TruckRecord], int]:
        """List trucks strictly scoped to ``company_id``, ordered deterministically by plate."""
        filters: list[Any] = [Truck.company_id == company_id]
        if not show_archived:
            filters.append(Truck.archived_at.is_(None))

        if search is not None and search.strip():
            raw_pattern = f"%{escape_ilike(search.strip())}%"
            search_clauses: list[Any] = [
                Truck.model.ilike(raw_pattern, escape="\\"),
                Truck.note.ilike(raw_pattern, escape="\\"),
            ]
            plate_term = normalize_plate(search.strip())
            if plate_term:
                plate_pattern = f"%{escape_ilike(plate_term)}%"
                search_clauses.append(Truck.plate.ilike(plate_pattern, escape="\\"))
            filters.append(or_(*search_clauses))

        total = int(
            self._session.execute(select(func.count(Truck.id)).where(*filters)).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = (
            self._session.execute(
                select(Truck)
                .where(*filters)
                .order_by(Truck.plate.asc(), Truck.id.asc())
                .offset(offset)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        return [TruckRecord.model_validate(row) for row in rows], total

    def get_truck_for_company(
        self,
        *,
        company_id: int,
        truck_id: int,
    ) -> TruckRecord | None:
        """Lookup one truck strictly scoped to ``company_id``."""
        row = self._session.execute(
            select(Truck).where(Truck.id == truck_id, Truck.company_id == company_id)
        ).scalar_one_or_none()
        if row is None:
            return None
        return TruckRecord.model_validate(row)

    def lock_truck_for_share(
        self,
        *,
        company_id: int,
        truck_id: int,
    ) -> TruckRecord | None:
        """Acquire ``FOR SHARE`` on a truck scoped to ``company_id`` (prevents archive TOCTOU)."""
        row = self._session.execute(
            select(Truck)
            .where(Truck.id == truck_id, Truck.company_id == company_id)
            .with_for_update(read=True)
        ).scalar_one_or_none()
        if row is None:
            return None
        return TruckRecord.model_validate(row)

    def lock_truck_for_update(
        self,
        *,
        company_id: int,
        truck_id: int,
    ) -> TruckRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a truck strictly scoped to ``company_id``."""
        row = self._session.execute(
            select(Truck)
            .where(Truck.id == truck_id, Truck.company_id == company_id)
            .with_for_update()
        ).scalar_one_or_none()
        if row is None:
            return None
        return TruckRecord.model_validate(row)

    def lock_truck_by_id_for_update(self, truck_id: int) -> TruckRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a truck by ID (deterministic truck->device lock)."""
        row = self._session.execute(
            select(Truck).where(Truck.id == truck_id).with_for_update()
        ).scalar_one_or_none()
        if row is None:
            return None
        return TruckRecord.model_validate(row)

    def create_truck(
        self,
        *,
        company_id: int,
        plate: str,
        model: str | None,
        note: str | None,
    ) -> TruckRecord:
        """Insert a truck via ``session.flush()`` (maps duplicate active plate to
        ALREADY_EXISTS)."""
        row = Truck(
            company_id=company_id,
            plate=plate,
            model=model,
            note=note,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_TRUCK_UNIQUE_MAP)
        return TruckRecord.model_validate(row)

    def update_truck_with_version(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> TruckRecord:
        """Update an active truck with optimistic ``version`` locking and explicit
        ``updated_at``."""
        stmt = (
            update(Truck)
            .where(
                Truck.id == truck_id,
                Truck.company_id == company_id,
                Truck.version == expected_version,
            )
            .values(
                **updates,
                version=Truck.version + 1,
                updated_at=now,
            )
            .returning(Truck)
        )
        try:
            updated = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_TRUCK_UNIQUE_MAP)

        if updated is None:
            exists_row = self._session.execute(
                select(Truck.id).where(Truck.id == truck_id, Truck.company_id == company_id)
            ).scalar_one_or_none()
            if exists_row is None:
                raise NotFoundError("Truck not found")
            raise EditConflictError()

        return TruckRecord.model_validate(updated)

    def archive_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        admin_id: int,
        now: datetime,
    ) -> TruckRecord:
        """Soft-delete (archive) a truck, bumping ``version`` and ``updated_at``."""
        stmt = (
            update(Truck)
            .where(Truck.id == truck_id, Truck.company_id == company_id)
            .values(
                archived_at=now,
                archived_by=admin_id,
                version=Truck.version + 1,
                updated_at=now,
            )
            .returning(Truck)
        )
        updated = self._session.execute(stmt).scalar_one_or_none()
        if updated is None:
            raise NotFoundError("Truck not found")
        return TruckRecord.model_validate(updated)

    def restore_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        now: datetime,
    ) -> TruckRecord:
        """Restore an archived truck, bumping ``version`` and ``updated_at``."""
        stmt = (
            update(Truck)
            .where(Truck.id == truck_id, Truck.company_id == company_id)
            .values(
                archived_at=None,
                archived_by=None,
                version=Truck.version + 1,
                updated_at=now,
            )
            .returning(Truck)
        )
        try:
            updated = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_TRUCK_UNIQUE_MAP)

        if updated is None:
            raise NotFoundError("Truck not found")
        return TruckRecord.model_validate(updated)

    def purge_archived_trucks(self, cutoff: datetime) -> list[CleanupRemoval]:
        """Hard-delete unused trucks archived before ``cutoff`` (tdrs/T009, tasks/T005, T007, T012).

        Never deletes a truck that has any ``device_installations`` or ``shipments`` history.
        """
        has_installation = exists(select(1).where(DeviceInstallation.truck_id == Truck.id))
        has_shipment = exists(select(1).where(Shipment.truck_id == Truck.id))
        rows = self._session.execute(
            delete(Truck)
            .where(
                Truck.archived_at.is_not(None),
                Truck.archived_at < cutoff,
                ~has_installation,
                ~has_shipment,
            )
            .returning(Truck.id, Truck.company_id, Truck.plate)
        ).all()
        return [
            CleanupRemoval(
                action="truck.removed_for_good",
                record_type="truck",
                record_id=str(truck_id),
                company_id=company_id,
                details={"plate": plate},
            )
            for truck_id, company_id, plate in rows
        ]
