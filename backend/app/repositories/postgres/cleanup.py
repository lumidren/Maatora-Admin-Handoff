"""Layer-4 PostgreSQL repository for the advisory-locked daily cleanup run."""

from sqlalchemy import text
from sqlalchemy.orm import Session

# Distinct 64-bit signed PostgreSQL advisory lock key (never collides with ACTIVITY_LOG_LOCK_KEY).
CLEANUP_LOCK_KEY: int = 0x4D41_4154_0000_0002


class PostgresCleanupRepository:
    """PostgreSQL implementation of ``CleanupRepository`` for the cleanup advisory lock."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def try_acquire_cleanup_lock(self) -> bool:
        """Try to acquire the transaction-scoped cleanup advisory lock without blocking.

        Using ``pg_try_advisory_xact_lock`` guarantees the lock is automatically released
        on commit or rollback, so an error inside any cleanup handler can never leak the lock.
        """
        acquired = self._session.execute(
            text("SELECT pg_try_advisory_xact_lock(:lock_key)"),
            {"lock_key": CLEANUP_LOCK_KEY},
        ).scalar_one()
        return bool(acquired)
