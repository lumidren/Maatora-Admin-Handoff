"""Layer-4 repository for advisory-locked 90-day archive cleanup and housekeeping pruning hooks."""

from collections.abc import Callable
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas.activity_schemas import CleanupRemoval

# Distinct 64-bit signed PostgreSQL advisory lock key (never collides with ACTIVITY_LOG_LOCK_KEY).
CLEANUP_LOCK_KEY: int = 0x4D41_4154_0000_0002

type ArchiveCleanupHandler = Callable[[Session, datetime], list[CleanupRemoval]]
type PruningHandler = Callable[[Session, datetime], int]

_ARCHIVE_CLEANUP_HANDLERS: dict[str, ArchiveCleanupHandler] = {}
_PRUNING_HANDLERS: dict[str, PruningHandler] = {}


def try_acquire_cleanup_lock(session: Session) -> bool:
    """Try to acquire the transaction-scoped cleanup advisory lock without blocking.

    Using ``pg_try_advisory_xact_lock`` guarantees the lock is automatically released
    on commit or rollback, so an error inside any cleanup handler can never leak the lock.
    """
    acquired = session.execute(
        text("SELECT pg_try_advisory_xact_lock(:lock_key)"),
        {"lock_key": CLEANUP_LOCK_KEY},
    ).scalar_one()
    return bool(acquired)


def register_archive_cleanup_handler(name: str, handler: ArchiveCleanupHandler) -> None:
    """Register a 90-day-unused hard-delete handler (e.g. trucks in T005, drivers in T011)."""
    _ARCHIVE_CLEANUP_HANDLERS[name] = handler


def unregister_archive_cleanup_handler(name: str) -> None:
    """Remove a registered archive cleanup handler (used in tests)."""
    _ARCHIVE_CLEANUP_HANDLERS.pop(name, None)


def get_archive_cleanup_handlers() -> dict[str, ArchiveCleanupHandler]:
    """Return a snapshot of all registered 90-day archive cleanup handlers."""
    return dict(_ARCHIVE_CLEANUP_HANDLERS)


def register_pruning_handler(name: str, handler: PruningHandler) -> None:
    """Register an operational pruning handler (e.g. sign_in_attempts, live_view_visits)."""
    _PRUNING_HANDLERS[name] = handler


def unregister_pruning_handler(name: str) -> None:
    """Remove a registered operational pruning handler (used in tests)."""
    _PRUNING_HANDLERS.pop(name, None)


def get_pruning_handlers() -> dict[str, PruningHandler]:
    """Return a snapshot of all registered operational pruning handlers."""
    return dict(_PRUNING_HANDLERS)
