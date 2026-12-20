"""Layer-3 service for 90-day archive removals, housekeeping pruning, and daily scheduler."""

import json
import logging
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.database import get_session_factory
from app.repositories import (
    auth_repository,
    cleanup_repository,
    driver_repository,
    live_repository,
    truck_repository,
)
from app.schemas.activity_schemas import ActivityEntryCreate, CleanupSummary
from app.services import activity_service

ARCHIVE_RETENTION_DAYS: int = 90
DEFAULT_CLEANUP_INTERVAL_SECONDS: float = 86_400.0  # 24 hours

_CLEANUP_LOGGER = logging.getLogger("maatora.cleanup")


def ensure_builtin_cleanup_handlers_registered() -> None:
    """Guarantee all built-in cleanup/pruning handlers are registered regardless of import order.

    Extended explicitly as new archivable/prunable repositories land (T005 trucks, T011 drivers,
    T009 live_view_visits) so ``python -m app.cli clean-up`` never skips a handler silently.
    """
    cleanup_repository.register_archive_cleanup_handler(
        "trucks", truck_repository.purge_archived_trucks
    )
    cleanup_repository.register_archive_cleanup_handler(
        "drivers", driver_repository.purge_archived_drivers
    )
    cleanup_repository.register_pruning_handler(
        "sign_in_attempts", auth_repository.prune_stale_sign_in_attempts
    )
    cleanup_repository.register_pruning_handler(
        "live_view_visits", live_repository.prune_stale_visits
    )


def run_cleanup(
    session: Session,
    *,
    now: datetime | None = None,
) -> CleanupSummary:
    """Run all registered 90-day removals and operational pruning hooks under ``CLEANUP_LOCK_KEY``.

    Caller controls the outer transaction (commit/rollback). If another process or
    connection already holds the advisory lock, returns immediately with
    ``acquired_lock=False``.
    """
    ensure_builtin_cleanup_handlers_registered()
    if not cleanup_repository.try_acquire_cleanup_lock(session):
        return CleanupSummary(acquired_lock=False)

    current_time = (now or datetime.now(UTC)).astimezone(UTC)
    archive_cutoff = current_time - timedelta(days=ARCHIVE_RETENTION_DAYS)

    # Run pruning handlers BEFORE archive cleanup so live_view_visits row locks
    # always precede ACTIVITY_LOG_LOCK_KEY (matching live_service & auth_service.logout).
    pruned_counts: dict[str, int] = {}
    for name, prune_handler in cleanup_repository.get_pruning_handlers().items():
        pruned_counts[name] = prune_handler(session, current_time)

    # Collect all archive removals BEFORE writing activity_log entries so all trucks/drivers
    # row locks strictly precede ACTIVITY_LOG_LOCK_KEY (avoiding AB/BA deadlock with restore_*).
    removed_counts: dict[str, int] = {}
    all_removals = []
    for name, handler in cleanup_repository.get_archive_cleanup_handlers().items():
        removals = handler(session, archive_cutoff)
        removed_counts[name] = len(removals)
        all_removals.extend(removals)

    for removal in all_removals:
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action=removal.action,
                record_type=removal.record_type,
                record_id=removal.record_id,
                admin_id=None,
                company_id=removal.company_id,
                details=removal.details,
            ),
            occurred_at=current_time,
        )

    return CleanupSummary(
        acquired_lock=True,
        removed_counts=removed_counts,
        pruned_counts=pruned_counts,
    )


def run_cleanup_once(*, now: datetime | None = None) -> CleanupSummary:
    """Open one runtime session, run cleanup inside a transaction, and commit or roll back."""
    session = get_session_factory()()
    try:
        summary = run_cleanup(session, now=now)
        session.commit()
        return summary
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


class CleanupScheduler:
    """Stoppable background thread running ``run_cleanup_once`` on startup and every 24 hours."""

    def __init__(self, *, interval_seconds: float = DEFAULT_CLEANUP_INTERVAL_SECONDS) -> None:
        self._interval_seconds = interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                summary = run_cleanup_once()
                _CLEANUP_LOGGER.info(
                    json.dumps(
                        {
                            "event": "cleanup_completed",
                            "acquired_lock": summary.acquired_lock,
                            "removed_counts": summary.removed_counts,
                            "pruned_counts": summary.pruned_counts,
                        },
                        separators=(",", ":"),
                    )
                )
            except Exception as exc:
                _CLEANUP_LOGGER.error(
                    json.dumps(
                        {
                            "event": "cleanup_failed",
                            "error": type(exc).__name__,
                        },
                        separators=(",", ":"),
                    )
                )
            if self._stop_event.wait(self._interval_seconds):
                break

    def start(self) -> None:
        """Start the background cleanup thread if not already running."""
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="maatora-cleanup",
            daemon=True,
        )
        self._thread.start()

    def stop(self, *, timeout: float = 5.0) -> None:
        """Signal the cleanup thread to stop and join it cleanly."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
