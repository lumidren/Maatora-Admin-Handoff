"""In-memory ``TruckRepository``: company trucks and 90-day archived truck cleanup.

Mirrors ``app.repositories.postgres.truck``, including the CHECK, UNIQUE and FOREIGN
KEY rules from ``alembic/versions/0006_trucks.py``: CHECKs in name order, then the
partial ``trucks_plate_active_key`` index (one active truck per plate across all
companies), then the FOREIGN KEYs (re-checked on UPDATE only when their column changed).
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
from app.repositories.inmemory.store import InMemoryStore, TruckRow
from app.schemas.activity_schemas import CleanupRemoval
from app.schemas.plate import normalize_plate
from app.schemas.truck_schemas import TruckRecord

_TRUCK_UNIQUE_MAP: dict[str, tuple[str, dict[str, str]]] = {
    "trucks_plate_active_key": (
        "An active truck with this plate already exists",
        {"field": "plate"},
    ),
}

# ``plate ~ '^[ء-ي]{1,3}[0-9]{1,4}$' AND plate !~ '[آأإةي]'``
_PLATE_RE = re.compile(r"[\u0621-\u064A]{1,3}[0-9]{1,4}")
_PLATE_FORBIDDEN_RE = re.compile(r"[\u0622\u0623\u0625\u0629\u064A]")

_TRUCK_CHECKS: tuple[tuple[str, Callable[[TruckRow], bool]], ...] = (
    ("trucks_archived_pair", lambda r: (r.archived_at is None) == (r.archived_by is None)),
    ("trucks_model_check", lambda r: r.model is None or 1 <= len(r.model) <= 100),
    ("trucks_note_check", lambda r: r.note is None or len(r.note) <= 500),
    (
        "trucks_plate_normalised",
        lambda r: (
            _PLATE_RE.fullmatch(r.plate) is not None and _PLATE_FORBIDDEN_RE.search(r.plate) is None
        ),
    ),
    ("trucks_version_check", lambda r: r.version >= 1),
)


class _RawIntegrityError(ValueError):
    """An IntegrityError the PostgreSQL repository does not translate (HTTP 500)."""


def _failed_check(row: TruckRow) -> str | None:
    for constraint, passes in _TRUCK_CHECKS:
        if not passes(row):
            return constraint
    return None


class InMemoryTruckRepository:
    """In-memory implementation of ``TruckRepository`` for company trucks."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _violation(self, row: TruckRow, old: TruckRow | None) -> tuple[str, str] | None:
        """First violated constraint as ``(kind, name)`` in PostgreSQL's evaluation order."""
        check = _failed_check(row)
        if check is not None:
            return "check", check
        if row.archived_at is None:
            for other in self._store.trucks.values():
                if other.id != row.id and other.archived_at is None and other.plate == row.plate:
                    return "unique", "trucks_plate_active_key"
        if (old is None or old.company_id != row.company_id) and (
            row.company_id not in self._store.companies
        ):
            return "fk", "trucks_company_id_fkey"
        if (
            (old is None or old.archived_by != row.archived_by)
            and row.archived_by is not None
            and row.archived_by not in self._store.admin_users
        ):
            return "fk", "trucks_archived_by_fkey"
        return None

    def _enforce_translated(self, row: TruckRow, old: TruckRow | None) -> None:
        """Raise what ``translate_integrity_error(exc, unique_map=_TRUCK_UNIQUE_MAP)`` raises."""
        violation = self._violation(row, old)
        if violation is None:
            return
        kind, constraint = violation
        if kind == "unique":
            message, details = _TRUCK_UNIQUE_MAP[constraint]
            raise AlreadyExistsError(message, details=dict(details))
        if kind == "check":
            raise ValidationFailedError(
                "Database validation constraint failed", details={"constraint": constraint}
            )
        raise ValidationFailedError(
            "Referenced record does not exist or violates company isolation",
            details={"constraint": constraint},
        )

    def _enforce_untranslated(self, row: TruckRow, old: TruckRow | None) -> None:
        """Statements without ``try/except IntegrityError`` surface the raw error (HTTP 500)."""
        violation = self._violation(row, old)
        if violation is not None:
            kind, constraint = violation
            raise _RawIntegrityError(f'trucks violates {kind} constraint "{constraint}"')

    def _find(self, *, company_id: int, truck_id: int) -> TruckRow | None:
        row = self._store.trucks.get(truck_id)
        if row is None or row.company_id != company_id:
            return None
        return row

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
        rows = [row for row in self._store.trucks.values() if row.company_id == company_id]
        if not show_archived:
            rows = [row for row in rows if row.archived_at is None]

        if search is not None and search.strip():
            term = search.strip()
            plate_term = normalize_plate(term)
            rows = [
                row
                for row in rows
                if ilike_contains(row.model, term)
                or ilike_contains(row.note, term)
                or (bool(plate_term) and ilike_contains(row.plate, plate_term))
            ]

        # ORDER BY plate ASC, id ASC
        rows.sort(key=lambda row: (row.plate, row.id))
        page_rows = paginate(rows, page=page, page_size=page_size)
        return [TruckRecord.model_validate(row) for row in page_rows], len(rows)

    def get_truck_for_company(self, *, company_id: int, truck_id: int) -> TruckRecord | None:
        """Lookup one truck strictly scoped to ``company_id``."""
        row = self._find(company_id=company_id, truck_id=truck_id)
        if row is None:
            return None
        return TruckRecord.model_validate(row)

    def lock_truck_for_share(self, *, company_id: int, truck_id: int) -> TruckRecord | None:
        """``FOR SHARE`` is a no-op in RAM; returns the same row the locking SELECT would."""
        return self.get_truck_for_company(company_id=company_id, truck_id=truck_id)

    def lock_truck_for_update(self, *, company_id: int, truck_id: int) -> TruckRecord | None:
        """``FOR UPDATE`` is a no-op in RAM; returns the same row the locking SELECT would."""
        return self.get_truck_for_company(company_id=company_id, truck_id=truck_id)

    def lock_truck_by_id_for_update(self, truck_id: int) -> TruckRecord | None:
        """``FOR UPDATE`` by ID is a no-op in RAM; returns the truck in any company."""
        row = self._store.trucks.get(truck_id)
        if row is None:
            return None
        return TruckRecord.model_validate(row)

    def create_truck(
        self, *, company_id: int, plate: str, model: str | None, note: str | None
    ) -> TruckRecord:
        """Insert a truck (maps duplicate active plate to ALREADY_EXISTS)."""
        now = utc_now()
        row = TruckRow(
            id=self._store.next_id("trucks"),
            company_id=company_id,
            plate=plate,
            model=model,
            note=note,
            created_at=now,
            updated_at=now,
        )
        self._enforce_translated(row, None)
        self._store.trucks[row.id] = row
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
        """Update a truck with optimistic ``version`` locking and explicit ``updated_at``.

        Like the SQL, the WHERE clause does not exclude archived trucks.
        """
        row = self._find(company_id=company_id, truck_id=truck_id)
        if row is None:
            raise NotFoundError("Truck not found")
        if row.version != expected_version:
            raise EditConflictError()
        updated = dataclasses.replace(row, **updates, version=row.version + 1, updated_at=now)
        self._enforce_translated(updated, row)
        self._store.trucks[truck_id] = updated
        return TruckRecord.model_validate(updated)

    def archive_truck(
        self, *, company_id: int, truck_id: int, admin_id: int, now: datetime
    ) -> TruckRecord:
        """Soft-delete (archive) a truck, bumping ``version`` and ``updated_at``.

        Like the SQL, an already archived truck is archived again (new time and admin).
        """
        row = self._find(company_id=company_id, truck_id=truck_id)
        if row is None:
            raise NotFoundError("Truck not found")
        updated = dataclasses.replace(
            row,
            archived_at=now,
            archived_by=admin_id,
            version=row.version + 1,
            updated_at=now,
        )
        self._enforce_untranslated(updated, row)
        self._store.trucks[truck_id] = updated
        return TruckRecord.model_validate(updated)

    def restore_truck(self, *, company_id: int, truck_id: int, now: datetime) -> TruckRecord:
        """Restore an archived truck, bumping ``version`` and ``updated_at``."""
        row = self._find(company_id=company_id, truck_id=truck_id)
        if row is None:
            raise NotFoundError("Truck not found")
        updated = dataclasses.replace(
            row,
            archived_at=None,
            archived_by=None,
            version=row.version + 1,
            updated_at=now,
        )
        self._enforce_translated(updated, row)
        self._store.trucks[truck_id] = updated
        return TruckRecord.model_validate(updated)

    def purge_archived_trucks(self, cutoff: datetime) -> list[CleanupRemoval]:
        """Hard-delete unused trucks archived before ``cutoff`` (tdrs/T009, tasks/T005,
        T007, T012).

        Never deletes a truck that has any ``device_installations`` or ``shipments`` history.
        """
        used_truck_ids = {
            installation.truck_id for installation in self._store.installations.values()
        } | {
            shipment.truck_id
            for shipment in self._store.shipments.values()
            if shipment.truck_id is not None
        }
        doomed = [
            row
            for _, row in sorted(self._store.trucks.items())
            if row.archived_at is not None
            and row.archived_at < cutoff
            and row.id not in used_truck_ids
        ]
        removals: list[CleanupRemoval] = []
        for row in doomed:
            del self._store.trucks[row.id]
            removals.append(
                CleanupRemoval(
                    action="truck.removed_for_good",
                    record_type="truck",
                    record_id=str(row.id),
                    company_id=row.company_id,
                    details={"plate": row.plate},
                )
            )
        return removals
