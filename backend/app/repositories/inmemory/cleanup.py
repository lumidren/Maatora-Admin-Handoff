"""In-memory ``CleanupRepository``: the cleanup advisory lock always succeeds in RAM."""

from app.repositories.inmemory.store import InMemoryStore


class InMemoryCleanupRepository:
    """In-memory implementation of ``CleanupRepository``.

    ``pg_try_advisory_xact_lock`` only guards against a second PostgreSQL transaction
    running cleanup at the same time; the in-memory API serialises requests with
    ``InMemoryStore.lock``, so the lock is always granted here.
    """

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def try_acquire_cleanup_lock(self) -> bool:
        """Always ``True``: there is no competing transaction in memory."""
        return True
