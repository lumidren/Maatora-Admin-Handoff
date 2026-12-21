"""Layer-4 repository for append-only, advisory-locked activity_log reads and writes."""

from collections.abc import Iterator
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.activity_log import ActivityLog
from app.models.auth import AdminUser
from app.models.company import Company
from app.schemas.activity_schemas import (
    GENESIS_HASH,
    ActivityFilterOptions,
    ActivityLogItem,
    ActivityLogRecord,
    AdminFilterOption,
    CompanyFilterOption,
)

# Distinct 64-bit signed PostgreSQL advisory lock key (never collides with CLEANUP_LOCK_KEY).
ACTIVITY_LOG_LOCK_KEY: int = 0x4D41_4154_0000_0001


class PostgresActivityRepository:
    """PostgreSQL implementation of ``ActivityRepository`` for the append-only, hash-chained
    activity log."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def acquire_activity_log_lock(self) -> None:
        """Acquire the transaction-scoped PostgreSQL advisory lock for activity_log hash
        chaining."""
        self._session.execute(
            text("SELECT pg_advisory_xact_lock(:lock_key)"),
            {"lock_key": ACTIVITY_LOG_LOCK_KEY},
        )

    def get_latest_hash(self) -> str:
        """Return the latest committed/flushed activity_log hash, or the 64-zero genesis hash."""
        latest = self._session.execute(
            select(ActivityLog.hash).order_by(ActivityLog.id.desc()).limit(1)
        ).scalar_one_or_none()
        if latest is None:
            return GENESIS_HASH
        return str(latest)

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
        """Insert one activity_log row via ``session.flush()`` (never commits)."""
        row = ActivityLog(
            occurred_at=occurred_at,
            admin_id=admin_id,
            action=action,
            record_type=record_type,
            record_id=record_id,
            company_id=company_id,
            details=details,
            prev_hash=prev_hash,
            hash=entry_hash,
        )
        self._session.add(row)
        self._session.flush()
        return ActivityLogRecord.model_validate(row)

    def iter_entries_ordered(
        self,
        *,
        batch_size: int = 500,
    ) -> Iterator[ActivityLogRecord]:
        """Stream all activity_log rows in ``id ASC`` order using keyset pagination."""
        last_id = 0
        while True:
            rows = (
                self._session.execute(
                    select(ActivityLog)
                    .where(ActivityLog.id > last_id)
                    .order_by(ActivityLog.id.asc())
                    .limit(batch_size)
                )
                .scalars()
                .all()
            )
            if not rows:
                return
            for row in rows:
                yield ActivityLogRecord.model_validate(row)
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
        """Read-only newest-first paginated activity_log query left-joining admin and
        company names."""
        filters: list[Any] = []
        if admin_id is not None:
            filters.append(ActivityLog.admin_id == admin_id)
        if action is not None and action.strip():
            filters.append(ActivityLog.action == action.strip())
        if company_id is not None:
            filters.append(ActivityLog.company_id == company_id)
        if from_ts is not None:
            filters.append(ActivityLog.occurred_at >= from_ts)
        if to_ts is not None:
            if to_exclusive:
                filters.append(ActivityLog.occurred_at < to_ts)
            else:
                filters.append(ActivityLog.occurred_at <= to_ts)

        total = int(
            self._session.execute(select(func.count(ActivityLog.id)).where(*filters)).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = self._session.execute(
            select(ActivityLog, AdminUser.full_name, Company.name)
            .outerjoin(AdminUser, ActivityLog.admin_id == AdminUser.id)
            .outerjoin(Company, ActivityLog.company_id == Company.id)
            .where(*filters)
            .order_by(ActivityLog.occurred_at.desc(), ActivityLog.id.desc())
            .offset(offset)
            .limit(page_size)
        ).all()

        items = [
            ActivityLogItem(
                id=entry.id,
                occurred_at=entry.occurred_at,
                admin_id=entry.admin_id,
                admin_name=admin_name,
                action=entry.action,
                record_type=entry.record_type,
                record_id=entry.record_id,
                company_id=entry.company_id,
                company_name=company_name,
                details=entry.details,
            )
            for entry, admin_name, company_name in rows
        ]
        return items, total

    def get_filter_options(self) -> ActivityFilterOptions:
        """Return complete dropdown options for admins, companies, and distinct actions."""
        admin_rows = self._session.execute(
            select(AdminUser.id, AdminUser.full_name).order_by(
                func.lower(AdminUser.full_name).asc(), AdminUser.id.asc()
            )
        ).all()
        company_rows = self._session.execute(
            select(Company.id, Company.name).order_by(
                func.lower(Company.name).asc(), Company.id.asc()
            )
        ).all()
        action_rows = (
            self._session.execute(
                select(ActivityLog.action).distinct().order_by(ActivityLog.action.asc())
            )
            .scalars()
            .all()
        )
        return ActivityFilterOptions(
            admins=[AdminFilterOption(id=aid, full_name=name) for aid, name in admin_rows],
            companies=[CompanyFilterOption(id=cid, name=name) for cid, name in company_rows],
            actions=[str(act) for act in action_rows],
        )
