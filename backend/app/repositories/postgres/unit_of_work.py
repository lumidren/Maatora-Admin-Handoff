"""Layer-4 PostgreSQL unit of work: the one place a service's transaction ends."""

from sqlalchemy.orm import Session


class PostgresUnitOfWork:
    """``UnitOfWork`` over one SQLAlchemy ``Session`` (one per request or CLI command)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def commit(self) -> None:
        """Commit the session's transaction."""
        self._session.commit()

    def rollback(self) -> None:
        """Roll the session's transaction back."""
        self._session.rollback()
