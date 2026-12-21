"""In-memory ``ActivityRepository``: the append-only, hash-chained activity log in RAM.

Mirrors ``app.repositories.postgres.activity``. Rows are only ever appended (the
PostgreSQL trigger refuses UPDATE/DELETE), ids grow like the IDENTITY column, and the
latest hash is the hash of the highest id, or the 64-zero genesis hash when empty.
``details`` is stored the way ``jsonb`` stores it: a JSON round-trip with object keys
reordered shortest-first, then bytewise.
"""

import copy
import json
import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from app.repositories.inmemory._helpers import paginate
from app.repositories.inmemory.store import ActivityLogRow, InMemoryStore
from app.schemas.activity_schemas import (
    GENESIS_HASH,
    ActivityFilterOptions,
    ActivityLogItem,
    ActivityLogRecord,
    AdminFilterOption,
    CompanyFilterOption,
)

_HEX64 = re.compile(r"[0-9a-f]{64}")


def _jsonb_order(value: Any) -> Any:
    """Reorder object keys like ``jsonb`` does (shorter keys first, then bytewise)."""
    if isinstance(value, dict):
        keys = sorted(value, key=lambda k: (len(k.encode("utf-8")), k.encode("utf-8")))
        return {key: _jsonb_order(value[key]) for key in keys}
    if isinstance(value, list):
        return [_jsonb_order(item) for item in value]
    return value


def _to_jsonb(details: Any) -> Any:
    """What PostgreSQL stores for a ``jsonb`` parameter: JSON round-trip + key reordering."""
    return _jsonb_order(json.loads(json.dumps(details, allow_nan=False)))


def _violation(kind: str, constraint: str) -> ValueError:
    """The untranslated PostgreSQL error ``insert_entry`` surfaces (HTTP 500)."""
    if kind == "check":
        text = f'new row for relation "activity_log" violates check constraint "{constraint}"'
    elif kind == "unique":
        text = f'duplicate key value violates unique constraint "{constraint}"'
    else:
        text = (
            'insert or update on table "activity_log" violates foreign key constraint '
            f'"{constraint}"'
        )
    return ValueError(text)


def _record(row: ActivityLogRow) -> ActivityLogRecord:
    return ActivityLogRecord(
        id=row.id,
        occurred_at=row.occurred_at,
        admin_id=row.admin_id,
        action=row.action,
        record_type=row.record_type,
        record_id=row.record_id,
        company_id=row.company_id,
        details=copy.deepcopy(row.details),
        prev_hash=row.prev_hash,
        hash=row.hash,
    )


class InMemoryActivityRepository:
    """In-memory implementation of ``ActivityRepository``."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def acquire_activity_log_lock(self) -> None:
        """No-op: the advisory lock only matters with concurrent PostgreSQL transactions."""

    def get_latest_hash(self) -> str:
        """Return the hash of the highest-id row, or the 64-zero genesis hash."""
        table = self._store.activity_log
        if not table:
            return GENESIS_HASH
        return table[max(table)].hash

    def insert_entry(
        self,
        *,
        occurred_at: datetime,
        admin_id: int | None,
        action: str,
        record_type: str,
        record_id: str,
        company_id: int | None,
        details: dict[str, Any],
        prev_hash: str,
        entry_hash: str,
    ) -> ActivityLogRecord:
        """Append one activity_log row (CHECK, UNIQUE(prev_hash) and FK rules enforced)."""
        new_id = self._store.next_id("activity_log")  # IDENTITY is consumed even on failure
        stored_details = _to_jsonb(details)
        checks = (
            ("activity_log_action_check", action != ""),
            ("activity_log_details_check", isinstance(stored_details, dict)),
            ("activity_log_hash_check", _HEX64.fullmatch(entry_hash) is not None),
            ("activity_log_prev_hash_check", _HEX64.fullmatch(prev_hash) is not None),
            ("activity_log_record_id_check", record_id != ""),
            ("activity_log_record_type_check", record_type != ""),
        )
        for constraint, ok in checks:
            if not ok:
                raise _violation("check", constraint)
        table = self._store.activity_log
        if any(row.prev_hash == prev_hash for row in table.values()):
            raise _violation("unique", "activity_log_prev_hash_key")
        if admin_id is not None and admin_id not in self._store.admin_users:
            raise _violation("fk", "activity_log_admin_fk")
        if company_id is not None and company_id not in self._store.companies:
            raise _violation("fk", "activity_log_company_fk")
        row = ActivityLogRow(
            id=new_id,
            occurred_at=occurred_at,
            admin_id=admin_id,
            action=action,
            record_type=record_type,
            record_id=record_id,
            company_id=company_id,
            details=stored_details,
            prev_hash=prev_hash,
            hash=entry_hash,
        )
        table[new_id] = row
        return _record(row)

    def iter_entries_ordered(self, *, batch_size: int = 500) -> Iterator[ActivityLogRecord]:
        """Stream all rows in ``id ASC`` order using keyset batches (``id > last_id``)."""
        if batch_size < 0:
            raise ValueError("LIMIT must not be negative")
        last_id = 0
        while True:
            ids = sorted(i for i in self._store.activity_log if i > last_id)[:batch_size]
            if not ids:
                return
            rows = [self._store.activity_log[i] for i in ids]
            for row in rows:
                yield _record(row)
                last_id = row.id
            if len(rows) < batch_size:
                return

    def list_activity_log(
        self,
        *,
        admin_id: int | None = None,
        action: str | None = None,
        company_id: int | None = None,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        to_exclusive: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[ActivityLogItem], int]:
        """Newest-first (``occurred_at DESC, id DESC``) page plus the filtered total."""
        wanted_action = action.strip() if action is not None and action.strip() else None

        def matches(row: ActivityLogRow) -> bool:
            if admin_id is not None and row.admin_id != admin_id:
                return False
            if wanted_action is not None and row.action != wanted_action:
                return False
            if company_id is not None and row.company_id != company_id:
                return False
            if from_ts is not None and not row.occurred_at >= from_ts:
                return False
            if to_ts is not None:
                if to_exclusive and not row.occurred_at < to_ts:
                    return False
                if not to_exclusive and not row.occurred_at <= to_ts:
                    return False
            return True

        rows = [row for row in self._store.activity_log.values() if matches(row)]
        rows.sort(key=lambda r: (r.occurred_at, r.id), reverse=True)
        admins = self._store.admin_users
        companies = self._store.companies
        items: list[ActivityLogItem] = []
        for row in paginate(rows, page=page, page_size=page_size):
            admin = admins.get(row.admin_id) if row.admin_id is not None else None
            company = companies.get(row.company_id) if row.company_id is not None else None
            items.append(
                ActivityLogItem(
                    id=row.id,
                    occurred_at=row.occurred_at,
                    admin_id=row.admin_id,
                    admin_name=admin.full_name if admin is not None else None,
                    action=row.action,
                    record_type=row.record_type,
                    record_id=row.record_id,
                    company_id=row.company_id,
                    company_name=company.name if company is not None else None,
                    details=copy.deepcopy(row.details),
                )
            )
        return items, len(rows)

    def get_filter_options(self) -> ActivityFilterOptions:
        """Every admin and company (``lower(name) ASC, id ASC``) and the distinct actions."""
        admins = sorted(self._store.admin_users.values(), key=lambda a: (a.full_name.lower(), a.id))
        companies = sorted(self._store.companies.values(), key=lambda c: (c.name.lower(), c.id))
        actions = sorted({row.action for row in self._store.activity_log.values()})
        return ActivityFilterOptions(
            admins=[AdminFilterOption(id=a.id, full_name=a.full_name) for a in admins],
            companies=[CompanyFilterOption(id=c.id, name=c.name) for c in companies],
            actions=actions,
        )
