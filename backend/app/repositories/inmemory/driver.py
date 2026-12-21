"""In-memory ``DriverRepository``: company drivers and 90-day archived driver cleanup (P006).

Mirrors ``app.repositories.postgres.driver``, including the CHECK, UNIQUE and FOREIGN
KEY rules from ``alembic/versions/0008_drivers.py``: CHECKs in name order, then the
partial ``drivers_phone_active_key`` index (one active phone per company), then the
FOREIGN KEYs (re-checked on UPDATE only when their column changed).
"""

import dataclasses
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.core.errors import (
    AlreadyExistsError,
    EditConflictError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.inmemory._helpers import ilike_contains, paginate, utc_now
from app.repositories.inmemory.store import DriverRow, InMemoryStore
from app.schemas.activity_schemas import CleanupRemoval
from app.schemas.driver_schemas import DriverRecord

_DRIVER_UNIQUE_MAP: dict[str, tuple[str, dict[str, str]]] = {
    "drivers_phone_active_key": (
        "An active driver with this phone number already exists in this company",
        {"field": "phone"},
    ),
}
_PHONE_SEARCH_STRIP_RE = re.compile(r"[\s\-()]+")
_E164_RE = re.compile(r"\+[1-9][0-9]{1,14}")

_DRIVER_CHECKS: tuple[tuple[str, Callable[[DriverRow], bool]], ...] = (
    ("drivers_archived_pair", lambda r: (r.archived_at is None) == (r.archived_by is None)),
    ("drivers_full_name_check", lambda r: 2 <= len(r.full_name) <= 60),
    ("drivers_phone_check", lambda r: _E164_RE.fullmatch(r.phone) is not None),
    ("drivers_version_check", lambda r: r.version >= 1),
)


class _RawIntegrityError(ValueError):
    """An IntegrityError the PostgreSQL repository does not translate (HTTP 500)."""


def _normalize_phone_search_term(raw: str) -> str:
    """Same as ``postgres.driver._normalize_phone_search_term`` (kept local so this module
    never imports SQLAlchemy): strip spaces/dashes/parens and leading +20/0020/0."""
    compact = _PHONE_SEARCH_STRIP_RE.sub("", raw.strip())
    if compact.startswith("+20") and len(compact) > 3:
        compact = compact[3:]
    elif compact.startswith("0020") and len(compact) > 4:
        compact = compact[4:]
    if compact.startswith("0") and len(compact) > 1:
        compact = compact[1:]
    return compact


def _failed_check(row: DriverRow) -> str | None:
    for constraint, passes in _DRIVER_CHECKS:
        if not passes(row):
            return constraint
    return None


class InMemoryDriverRepository:
    """In-memory implementation of ``DriverRepository`` for company drivers."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _violation(self, row: DriverRow, old: DriverRow | None) -> tuple[str, str] | None:
        """First violated constraint as ``(kind, name)`` in PostgreSQL's evaluation order."""
        check = _failed_check(row)
        if check is not None:
            return "check", check
        if row.archived_at is None:
            for other in self._store.drivers.values():
                if (
                    other.id != row.id
                    and other.archived_at is None
                    and other.company_id == row.company_id
                    and other.phone == row.phone
                ):
                    return "unique", "drivers_phone_active_key"
        if (old is None or old.company_id != row.company_id) and (
            row.company_id not in self._store.companies
        ):
            return "fk", "drivers_company_id_fkey"
        if (
            (old is None or old.archived_by != row.archived_by)
            and row.archived_by is not None
            and row.archived_by not in self._store.admin_users
        ):
            return "fk", "drivers_archived_by_fkey"
        return None

    def _enforce_translated(self, row: DriverRow, old: DriverRow | None) -> None:
        """Raise what ``translate_integrity_error(exc, unique_map=_DRIVER_UNIQUE_MAP)`` raises."""
        violation = self._violation(row, old)
        if violation is None:
            return
        kind, constraint = violation
        if kind == "unique":
            message, details = _DRIVER_UNIQUE_MAP[constraint]
            raise AlreadyExistsError(message, details=dict(details))
        if kind == "check":
            raise ValidationFailedError(
                "Database validation constraint failed", details={"constraint": constraint}
            )
        raise ValidationFailedError(
            "Referenced record does not exist or violates company isolation",
            details={"constraint": constraint},
        )

    def _enforce_untranslated(self, row: DriverRow, old: DriverRow | None) -> None:
        """Statements without ``try/except IntegrityError`` surface the raw error (HTTP 500)."""
        violation = self._violation(row, old)
        if violation is not None:
            kind, constraint = violation
            raise _RawIntegrityError(f'drivers violates {kind} constraint "{constraint}"')

    def _find(self, *, company_id: int, driver_id: int) -> DriverRow | None:
        row = self._store.drivers.get(driver_id)
        if row is None or row.company_id != company_id:
            return None
        return row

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
        rows = [row for row in self._store.drivers.values() if row.company_id == company_id]
        if not show_archived:
            rows = [row for row in rows if row.archived_at is None]

        if search is not None and search.strip():
            term = search.strip()
            phone_term = _normalize_phone_search_term(search)
            rows = [
                row
                for row in rows
                if ilike_contains(row.full_name, term)
                or (bool(phone_term) and ilike_contains(row.phone, phone_term))
            ]

        # ORDER BY lower(full_name) ASC, id ASC
        rows.sort(key=lambda row: (row.full_name.lower(), row.id))
        page_rows = paginate(rows, page=page, page_size=page_size)
        return [DriverRecord.model_validate(row) for row in page_rows], len(rows)

    def get_driver_for_company(self, *, company_id: int, driver_id: int) -> DriverRecord | None:
        """Lookup one driver strictly scoped to ``company_id``."""
        row = self._find(company_id=company_id, driver_id=driver_id)
        if row is None:
            return None
        return DriverRecord.model_validate(row)

    def lock_driver_for_share(self, *, company_id: int, driver_id: int) -> DriverRecord | None:
        """``FOR SHARE`` is a no-op in RAM; returns the same row the locking SELECT would."""
        return self.get_driver_for_company(company_id=company_id, driver_id=driver_id)

    def lock_driver_for_update(self, *, company_id: int, driver_id: int) -> DriverRecord | None:
        """``FOR UPDATE`` is a no-op in RAM; returns the same row the locking SELECT would."""
        return self.get_driver_for_company(company_id=company_id, driver_id=driver_id)

    def create_driver(self, *, company_id: int, full_name: str, phone: str) -> DriverRecord:
        """Insert a driver (maps duplicate active phone to ALREADY_EXISTS)."""
        now = utc_now()
        row = DriverRow(
            id=self._store.next_id("drivers"),
            company_id=company_id,
            full_name=full_name,
            phone=phone,
            created_at=now,
            updated_at=now,
        )
        self._enforce_translated(row, None)
        self._store.drivers[row.id] = row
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
        """Update a driver with optimistic ``version`` locking and explicit ``updated_at``.

        Like the SQL, the WHERE clause does not exclude archived drivers.
        """
        row = self._find(company_id=company_id, driver_id=driver_id)
        if row is None:
            raise NotFoundError("Driver not found")
        if row.version != expected_version:
            raise EditConflictError()
        updated = dataclasses.replace(row, **updates, version=row.version + 1, updated_at=now)
        self._enforce_translated(updated, row)
        self._store.drivers[driver_id] = updated
        return DriverRecord.model_validate(updated)

    def archive_driver(
        self, *, company_id: int, driver_id: int, admin_id: int, now: datetime
    ) -> DriverRecord:
        """Soft-delete (archive) a driver, bumping ``version`` and ``updated_at``.

        Like the SQL, an already archived driver is archived again (new time and admin).
        """
        row = self._find(company_id=company_id, driver_id=driver_id)
        if row is None:
            raise NotFoundError("Driver not found")
        updated = dataclasses.replace(
            row,
            archived_at=now,
            archived_by=admin_id,
            version=row.version + 1,
            updated_at=now,
        )
        self._enforce_untranslated(updated, row)
        self._store.drivers[driver_id] = updated
        return DriverRecord.model_validate(updated)

    def restore_driver(self, *, company_id: int, driver_id: int, now: datetime) -> DriverRecord:
        """Restore an archived driver, bumping ``version`` and ``updated_at``."""
        row = self._find(company_id=company_id, driver_id=driver_id)
        if row is None:
            raise NotFoundError("Driver not found")
        updated = dataclasses.replace(
            row,
            archived_at=None,
            archived_by=None,
            version=row.version + 1,
            updated_at=now,
        )
        self._enforce_translated(updated, row)
        self._store.drivers[driver_id] = updated
        return DriverRecord.model_validate(updated)

    def purge_archived_drivers(self, cutoff: datetime) -> list[CleanupRemoval]:
        """Hard-delete unused drivers archived before ``cutoff`` (tdrs/T009, tasks/T011, T012).

        Never deletes a driver that appears on any shipment.
        """
        used_driver_ids = {
            shipment.driver_id
            for shipment in self._store.shipments.values()
            if shipment.driver_id is not None
        }
        doomed = [
            row
            for _, row in sorted(self._store.drivers.items())
            if row.archived_at is not None
            and row.archived_at < cutoff
            and row.id not in used_driver_ids
        ]
        removals: list[CleanupRemoval] = []
        for row in doomed:
            del self._store.drivers[row.id]
            removals.append(
                CleanupRemoval(
                    action="driver.removed_for_good",
                    record_type="driver",
                    record_id=str(row.id),
                    company_id=row.company_id,
                    details={"full_name": row.full_name, "phone": row.phone},
                )
            )
        return removals
