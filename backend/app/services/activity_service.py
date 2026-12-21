"""Layer-3 service for tamper-evident SHA-256 hash-chained activity_log writing and verification."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from app.repositories.protocols import ActivityRepository
from app.schemas.activity_schemas import (
    GENESIS_HASH,
    ActivityEntryCreate,
    ActivityLogListResponse,
    ActivityLogQuery,
    ActivityLogRecord,
    ChainCheckResult,
)


def format_occurred_at_iso(dt: datetime) -> str:
    """Format ``occurred_at`` identically in UTC with microsecond precision on write and verify.

    Eliminates false tamper alarms caused by non-UTC PostgreSQL session ``TimeZone``
    settings (e.g. ``Africa/Cairo``) or ``microsecond == 0`` timestamps (tasks/T002).
    """
    utc_dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return utc_dt.isoformat(timespec="microseconds")


def compute_entry_hash(
    *,
    prev_hash: str,
    occurred_at: datetime,
    admin_id: int | None,
    action: str,
    record_type: str,
    record_id: str,
    company_id: int | None,
    details: dict[str, Any],
) -> str:
    """Compute the deterministic SHA-256 hash over the canonical JSON-array preimage."""
    payload = json.dumps(
        [
            prev_hash,
            format_occurred_at_iso(occurred_at),
            admin_id,
            action,
            record_type,
            record_id,
            company_id,
            details,
        ],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class ActivityService:
    """Business rules for the hash-chained activity log (P013, tdrs/T009)."""

    def __init__(
        self,
        *,
        activity_log: ActivityRepository,
    ) -> None:
        self._activity_log = activity_log

    def record_activity(
        self,
        entry: ActivityEntryCreate,
        *,
        occurred_at: datetime | None = None,
    ) -> ActivityLogRecord:
        """Append one hash-chained entry in the active transaction (flushes, never commits)."""
        if occurred_at is None:
            timestamp = datetime.now(UTC)
        elif occurred_at.tzinfo is None:
            timestamp = occurred_at.replace(tzinfo=UTC)
        else:
            timestamp = occurred_at.astimezone(UTC)

        self._activity_log.acquire_activity_log_lock()
        prev_hash = self._activity_log.get_latest_hash()
        entry_hash = compute_entry_hash(
            prev_hash=prev_hash,
            occurred_at=timestamp,
            admin_id=entry.admin_id,
            action=entry.action,
            record_type=entry.record_type,
            record_id=entry.record_id,
            company_id=entry.company_id,
            details=entry.details,
        )
        return self._activity_log.insert_entry(
            occurred_at=timestamp,
            admin_id=entry.admin_id,
            action=entry.action,
            record_type=entry.record_type,
            record_id=entry.record_id,
            company_id=entry.company_id,
            details=entry.details,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )

    def verify_log_chain(self) -> ChainCheckResult:
        """Walk every activity_log entry in ``id ASC`` order and verify chain & hash integrity."""
        expected_prev_hash = GENESIS_HASH
        row_count = 0
        latest_hash: str | None = None

        for row in self._activity_log.iter_entries_ordered():
            if row.prev_hash != expected_prev_hash:
                return ChainCheckResult(
                    ok=False,
                    row_count=row_count,
                    latest_hash=latest_hash,
                    first_invalid_id=row.id,
                    reason="prev_hash mismatch (missing, deleted, or reordered entry)",
                )

            expected_hash = compute_entry_hash(
                prev_hash=row.prev_hash,
                occurred_at=row.occurred_at,
                admin_id=row.admin_id,
                action=row.action,
                record_type=row.record_type,
                record_id=row.record_id,
                company_id=row.company_id,
                details=row.details,
            )
            if row.hash != expected_hash:
                return ChainCheckResult(
                    ok=False,
                    row_count=row_count,
                    latest_hash=latest_hash,
                    first_invalid_id=row.id,
                    reason="hash mismatch (entry payload modified)",
                )

            expected_prev_hash = row.hash
            latest_hash = row.hash
            row_count += 1

        return ChainCheckResult(
            ok=True,
            row_count=row_count,
            latest_hash=latest_hash,
        )

    def list_activity_log(
        self,
        *,
        query: ActivityLogQuery,
    ) -> ActivityLogListResponse:
        """Return paginated newest-first activity log entries and complete filter dropdown options.

        Strictly read-only: never writes a new activity_log entry and never mutates any table.
        """
        items, total = self._activity_log.list_activity_log(
            admin_id=query.admin_id,
            action=query.action,
            company_id=query.company_id,
            from_ts=query.from_ts,
            to_ts=query.to_ts,
            to_exclusive=query.to_exclusive,
            page=query.page,
            page_size=query.page_size,
        )
        filter_options = self._activity_log.get_filter_options()
        return ActivityLogListResponse(
            items=items,
            total=total,
            page=query.page,
            page_size=query.page_size,
            filter_options=filter_options,
        )
