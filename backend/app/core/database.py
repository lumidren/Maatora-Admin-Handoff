"""Synchronous SQLAlchemy 2 engine, declarative base, and session dependency."""

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.settings import get_settings


class Base(DeclarativeBase):
    """Declarative base shared by all SQLAlchemy ORM models."""


_CACHED_ENGINES: list[Engine] = []


@lru_cache(maxsize=4)
def _engine_for_url(database_url: str) -> Engine:
    engine = create_engine(
        database_url,
        pool_pre_ping=True,
    )
    _CACHED_ENGINES.append(engine)
    return engine


def get_engine() -> Engine:
    """Return the runtime SQLAlchemy engine connected as ``maatora_app``."""
    settings = get_settings()
    if settings.database_url is None:
        raise RuntimeError(
            "DATABASE_URL is not configured (set REPO_BACKEND=postgres and DATABASE_URL)"
        )
    return _engine_for_url(settings.database_url.get_secret_value())


def get_session_factory() -> sessionmaker[Session]:
    """Return a synchronous session factory bound to the runtime engine."""
    return sessionmaker(
        bind=get_engine(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def reset_db_engines() -> None:
    """Dispose cached engines (used by test teardown when switching URLs)."""
    while _CACHED_ENGINES:
        _CACHED_ENGINES.pop().dispose()
    _engine_for_url.cache_clear()


def get_db() -> Generator[Session]:
    """FastAPI dependency yielding one synchronous SQLAlchemy session per request."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
