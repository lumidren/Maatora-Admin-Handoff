"""Layer-4 repository for company drivers and 90-day archived driver cleanup (P006)."""

import re
from datetime import datetime
from typing import Any

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import EditConflictError, NotFoundError
from app.models.driver import Driver
from app.models.shipment import Shipment
from app.repositories.query_utils import escape_ilike, translate_integrity_error
from app.schemas.activity_schemas import CleanupRemoval
from app.schemas.driver_schemas import DriverRecord

_DRIVER_UNIQUE_MAP = {
    "drivers_phone_active_key": (
        "An active driver with this phone number already exists in this company",
        {"field": "phone"},
    ),
}
_PHONE_SEARCH_STRIP_RE = re.compile(r"[\s\-()]+")


def _normalize_phone_search_term(raw: str) -> str:
    """Strip spaces/dashes/parens and leading +20/0020/0 for flexible phone substring search."""
    compact = _PHONE_SEARCH_STRIP_RE.sub("", raw.strip())
    if compact.startswith("+20") and len(compact) > 3:
        compact = compact[3:]
    elif compact.startswith("0020") and len(compact) > 4:
        compact = compact[4:]
    if compact.startswith("0") and len(compact) > 1:
        compact = compact[1:]
    return compact


class PostgresDriverRepository:
    """PostgreSQL implementation of ``DriverRepository`` for company drivers."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_drivers(
        self,
        *,
        company_id: int,
        search: str | None = None,
        show_archived: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[DriverRecord], int]:
        """List drivers strictly scoped to ``company_id``, ordered A-Z by ``lower(full_name)``."""
        filters: list[Any] = [Driver.company_id == company_id]
        if not show_archived:
            filters.append(Driver.archived_at.is_(None))

        if search is not None and search.strip():
            raw_pattern = f"%{escape_ilike(search.strip())}%"
            clauses: list[Any] = [Driver.full_name.ilike(raw_pattern, escape="\\")]
            phone_term = _normalize_phone_search_term(search)
            if phone_term:
                phone_pattern = f"%{escape_ilike(phone_term)}%"
                clauses.append(Driver.phone.ilike(phone_pattern, escape="\\"))
            filters.append(or_(*clauses))

        total = int(
            self._session.execute(select(func.count(Driver.id)).where(*filters)).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = (
            self._session.execute(
                select(Driver)
                .where(*filters)
                .order_by(func.lower(Driver.full_name).asc(), Driver.id.asc())
                .offset(offset)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        return [DriverRecord.model_validate(row) for row in rows], total

    def get_driver_for_company(
        self,
        *,
        company_id: int,
        driver_id: int,
    ) -> DriverRecord | None:
        """Lookup one driver strictly scoped to ``company_id``."""
        row = self._session.execute(
            select(Driver).where(Driver.id == driver_id, Driver.company_id == company_id)
        ).scalar_one_or_none()
        if row is None:
            return None
        return DriverRecord.model_validate(row)

    def lock_driver_for_share(
        self,
        *,
        company_id: int,
        driver_id: int,
    ) -> DriverRecord | None:
        """Acquire ``FOR SHARE`` on a driver scoped to ``company_id`` (prevents archive TOCTOU)."""
        row = self._session.execute(
            select(Driver)
            .where(Driver.id == driver_id, Driver.company_id == company_id)
            .with_for_update(read=True)
        ).scalar_one_or_none()
        if row is None:
            return None
        return DriverRecord.model_validate(row)

    def lock_driver_for_update(
        self,
        *,
        company_id: int,
        driver_id: int,
    ) -> DriverRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a driver strictly scoped to ``company_id``."""
        row = self._session.execute(
            select(Driver)
            .where(Driver.id == driver_id, Driver.company_id == company_id)
            .with_for_update()
        ).scalar_one_or_none()
        if row is None:
            return None
        return DriverRecord.model_validate(row)

    def create_driver(
        self,
        *,
        company_id: int,
        full_name: str,
        phone: str,
    ) -> DriverRecord:
        """Insert a driver via ``session.flush()`` (maps duplicate active phone to
        ALREADY_EXISTS)."""
        row = Driver(
            company_id=company_id,
            full_name=full_name,
            phone=phone,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_DRIVER_UNIQUE_MAP)
        return DriverRecord.model_validate(row)

    def update_driver_with_version(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DriverRecord:
        """Update an active driver with optimistic ``version`` locking and explicit
        ``updated_at``."""
        stmt = (
            update(Driver)
            .where(
                Driver.id == driver_id,
                Driver.company_id == company_id,
                Driver.version == expected_version,
            )
            .values(
                **updates,
                version=Driver.version + 1,
                updated_at=now,
            )
            .returning(Driver)
        )
        try:
            updated = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_DRIVER_UNIQUE_MAP)

        if updated is None:
            exists_row = self._session.execute(
                select(Driver.id).where(Driver.id == driver_id, Driver.company_id == company_id)
            ).scalar_one_or_none()
            if exists_row is None:
                raise NotFoundError("Driver not found")
            raise EditConflictError()

        return DriverRecord.model_validate(updated)

    def archive_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        admin_id: int,
        now: datetime,
    ) -> DriverRecord:
        """Soft-delete (archive) a driver, bumping ``version`` and ``updated_at``."""
        stmt = (
            update(Driver)
            .where(Driver.id == driver_id, Driver.company_id == company_id)
            .values(
                archived_at=now,
                archived_by=admin_id,
                version=Driver.version + 1,
                updated_at=now,
            )
            .returning(Driver)
        )
        updated = self._session.execute(stmt).scalar_one_or_none()
        if updated is None:
            raise NotFoundError("Driver not found")
        return DriverRecord.model_validate(updated)

    def restore_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        now: datetime,
    ) -> DriverRecord:
        """Restore an archived driver, bumping ``version`` and ``updated_at``."""
        stmt = (
            update(Driver)
            .where(Driver.id == driver_id, Driver.company_id == company_id)
            .values(
                archived_at=None,
                archived_by=None,
                version=Driver.version + 1,
                updated_at=now,
            )
            .returning(Driver)
        )
        try:
            updated = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_DRIVER_UNIQUE_MAP)

        if updated is None:
            raise NotFoundError("Driver not found")
        return DriverRecord.model_validate(updated)

    def purge_archived_drivers(self, cutoff: datetime) -> list[CleanupRemoval]:
        """Hard-delete unused drivers archived before ``cutoff`` (tdrs/T009, tasks/T011, T012)."""
        has_shipment = exists(select(1).where(Shipment.driver_id == Driver.id))
        rows = self._session.execute(
            delete(Driver)
            .where(
                Driver.archived_at.is_not(None),
                Driver.archived_at < cutoff,
                ~has_shipment,
            )
            .returning(Driver.id, Driver.company_id, Driver.full_name, Driver.phone)
        ).all()
        return [
            CleanupRemoval(
                action="driver.removed_for_good",
                record_type="driver",
                record_id=str(driver_id),
                company_id=company_id,
                details={"full_name": full_name, "phone": phone},
            )
            for driver_id, company_id, full_name, phone in rows
        ]
