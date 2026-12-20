"""Activity log service with SHA-256 tamper-evident hash chain (P013, T009)."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from app.repositories.protocols import ActivityRepository, AdminRepository, CompanyRepository
from app.schemas.activity_schemas import (
    ActivityEntryCreate,
    ActivityLogItem,
    ActivityLogListResponse,
    ActivityLogQuery,
    ActivityLogRecord,
    ChainCheckResult,
)

GENESIS_HASH = "0" * 64


def compute_entry_hash(
    *,
    occurred_at: datetime,
    admin_id: int | None,
    action: str,
    record_type: str,
    record_id: str,
    company_id: int | None,
    details: dict[str, Any],
    prev_hash: str,
) -> str:
    """Compute canonical SHA-256 hex digest linking one activity_log row to prev_hash."""
    canonical = json.dumps(
        {
            "occurred_at": occurred_at.astimezone(UTC).isoformat(timespec="microseconds"),
            "admin_id": admin_id,
            "action": action,
            "record_type": record_type,
            "record_id": record_id,
            "company_id": company_id,
            "details": details,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ActivityService:
    """Service layer for tamper-evident activity logging (injected repositories)."""

    def __init__(
        self,
        activity_repo: ActivityRepository,
        admin_repo: AdminRepository,
        company_repo: CompanyRepository,
    ) -> None:
        self._activity_repo = activity_repo
        self._admin_repo = admin_repo
        self._company_repo = company_repo

    def log(
        self,
        *,
        action: str,
        record_type: str,
        record_id: str | int,
        admin_id: int | None = None,
        company_id: int | None = None,
        details: dict[str, Any] | None = None,
        occurred_at: datetime | None = None,
    ) -> ActivityLogRecord:
        entry = ActivityEntryCreate(
            action=action,
            record_type=record_type,
            record_id=str(record_id),
            admin_id=admin_id,
            company_id=company_id,
            details=details or {},
        )
        ts = (occurred_at or datetime.now(UTC)).astimezone(UTC)
        latest = self._activity_repo.get_latest()
        prev_hash = latest.hash if latest is not None else GENESIS_HASH
        entry_hash = compute_entry_hash(
            occurred_at=ts,
            admin_id=entry.admin_id,
            action=entry.action,
            record_type=entry.record_type,
            record_id=entry.record_id,
            company_id=entry.company_id,
            details=entry.details,
            prev_hash=prev_hash,
        )
        return self._activity_repo.append(
            entry=entry,
            occurred_at=ts,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )

    def verify_log_chain(self) -> ChainCheckResult:
        rows = self._activity_repo.list_all_ordered()
        expected_prev = GENESIS_HASH
        latest_hash: str | None = None
        for row in rows:
            if row.prev_hash != expected_prev:
                return ChainCheckResult(
                    ok=False,
                    row_count=len(rows),
                    latest_hash=latest_hash,
                    first_invalid_id=row.id,
                    reason="prev_hash mismatch",
                )
            recomputed = compute_entry_hash(
                occurred_at=row.occurred_at,
                admin_id=row.admin_id,
                action=row.action,
                record_type=row.record_type,
                record_id=row.record_id,
                company_id=row.company_id,
                details=row.details,
                prev_hash=row.prev_hash,
            )
            if row.hash != recomputed:
                return ChainCheckResult(
                    ok=False,
                    row_count=len(rows),
                    latest_hash=latest_hash,
                    first_invalid_id=row.id,
                    reason="hash mismatch",
                )
            expected_prev = row.hash
            latest_hash = row.hash
        return ChainCheckResult(ok=True, row_count=len(rows), latest_hash=latest_hash)

    def list_activity_log(self, query: ActivityLogQuery) -> ActivityLogListResponse:
        rows, total, filter_options = self._activity_repo.query(query)
        admins_by_id = {a.id: a.full_name for a in self._admin_repo.list_all()}
        companies_by_id: dict[int, str] = {}
        for opt in filter_options.companies:
            companies_by_id[opt.id] = opt.name

        items = [
            ActivityLogItem(
                id=r.id,
                occurred_at=r.occurred_at,
                admin_id=r.admin_id,
                admin_name=admins_by_id.get(r.admin_id) if r.admin_id is not None else None,
                action=r.action,
                record_type=r.record_type,
                record_id=r.record_id,
                company_id=r.company_id,
                company_name=(
                    companies_by_id.get(r.company_id) if r.company_id is not None else None
                ),
                details=r.details,
            )
            for r in rows
        ]
        return ActivityLogListResponse(
            items=items,
            total=total,
            page=query.page,
            page_size=query.page_size,
            filter_options=filter_options,
        )
