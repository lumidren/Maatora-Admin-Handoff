"""Small helpers shared by the in-memory repositories (PostgreSQL behaviour in plain Python)."""

from collections.abc import Sequence
from datetime import UTC, datetime


def utc_now() -> datetime:
    """``now()`` for rows whose PostgreSQL default is ``DEFAULT now()``."""
    return datetime.now(UTC)


def ilike_contains(value: str | None, term: str) -> bool:
    """``value ILIKE '%' || term || '%'`` with the term taken literally (no wildcards)."""
    if value is None:
        return False
    return term.casefold() in value.casefold()


def paginate[T](items: Sequence[T], *, page: int, page_size: int) -> list[T]:
    """``OFFSET (page - 1) * page_size LIMIT page_size`` over an already ordered list."""
    offset = (page - 1) * page_size
    return list(items[offset : offset + page_size])
