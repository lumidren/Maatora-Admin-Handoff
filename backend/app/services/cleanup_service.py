"""Layer-3 service for 90-day archive removals, housekeeping pruning, and daily scheduler."""

import json
import logging
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

from app.repositories.protocols import CleanupRepository, UnitOfWork
from app.schemas.activity_schemas import ActivityEntryCreate, CleanupRemoval, CleanupSummary
from app.services.activity_service import ActivityService

# Hard-deletes rows archived before the cutoff and returns what it removed (trucks, drivers).
type ArchiveCleanupHandler = Callable[[datetime], list[CleanupRemoval]]
# Deletes stale operational rows older than "now" allows and returns how many (attempts, visits).
type PruningHandler = Callable[[datetime], int]

ARCHIVE_RETENTION_DAYS: int = 90
DEFAULT_CLEANUP_INTERVAL_SECONDS: float = 86_400.0  # 24 hours

_CLEANUP_LOGGER = logging.getLogger("maatora.cleanup")


class CleanupScheduler:
    """Stoppable background thread running ``run_once`` on startup and every 24 hours.

    ``run_once`` opens its own unit of work (``app.services.container.run_cleanup_once``),
    so the scheduler never touches a database session itself.
    """

    def __init__(
        self,
        *,
        run_once: Callable[[], CleanupSummary],
        interval_seconds: float = DEFAULT_CLEANUP_INTERVAL_SECONDS,
    ) -> None:
        self._run_once = run_once
        self._interval_seconds = interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                summary = self._run_once()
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


class CleanupService:
    """Business rules for 90-day archive removals and housekeeping pruning."""

    def __init__(
        self,
        *,
        uow: UnitOfWork,
        cleanup: CleanupRepository,
        activity: ActivityService,
        archive_handlers: Mapping[str, ArchiveCleanupHandler],
        pruning_handlers: Mapping[str, PruningHandler],
    ) -> None:
        self._uow = uow
        self._cleanup = cleanup
        self._activity = activity
        self._archive_handlers = dict(archive_handlers)
        self._pruning_handlers = dict(pruning_handlers)

    def run_cleanup_and_commit(self, *, now: datetime | None = None) -> CleanupSummary:
        """Run ``run_cleanup`` in its own transaction: commit on success, roll back on error."""
        try:
            summary = self.run_cleanup(now=now)
            self._uow.commit()
            return summary
        except Exception:
            self._uow.rollback()
            raise

    def run_cleanup(
        self,
        *,
        now: datetime | None = None,
    ) -> CleanupSummary:
        """Run every 90-day removal and pruning handler under the cleanup advisory lock.

        Caller controls the outer transaction (commit/rollback). If another process or
        connection already holds the advisory lock, returns immediately with
        ``acquired_lock=False``.
        """
        if not self._cleanup.try_acquire_cleanup_lock():
            return CleanupSummary(acquired_lock=False)

        current_time = (now or datetime.now(UTC)).astimezone(UTC)
        archive_cutoff = current_time - timedelta(days=ARCHIVE_RETENTION_DAYS)

        # Run pruning handlers BEFORE archive cleanup so live_view_visits row locks
        # always precede ACTIVITY_LOG_LOCK_KEY (matching live_service & auth_service.logout).
        pruned_counts: dict[str, int] = {}
        for name, prune_handler in self._pruning_handlers.items():
            pruned_counts[name] = prune_handler(current_time)

        # Collect all archive removals BEFORE writing activity_log entries so all trucks/drivers
        # row locks strictly precede ACTIVITY_LOG_LOCK_KEY (avoiding AB/BA deadlock with restore_*).
        removed_counts: dict[str, int] = {}
        all_removals: list[CleanupRemoval] = []
        for name, handler in self._archive_handlers.items():
            removals = handler(archive_cutoff)
            removed_counts[name] = len(removals)
            all_removals.extend(removals)

        for removal in all_removals:
            self._activity.record_activity(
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
