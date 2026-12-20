"""Shared query and PostgreSQL IntegrityError translation utilities for Layer-4 repositories."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.core.errors import AlreadyExistsError, ValidationFailedError

_PG_UNIQUE_VIOLATION = "23505"
_PG_CHECK_VIOLATION = "23514"
_PG_FOREIGN_KEY_VIOLATION = "23503"


def escape_ilike(term: str) -> str:
    """Escape ``\\``, ``%``, and ``_`` for PostgreSQL ``ILIKE ... ESCAPE '\\\\'`` queries."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def extract_pg_error_info(exc: IntegrityError) -> tuple[str | None, str | None]:
    """Return ``(sqlstate, constraint_name)`` from a psycopg3-backed ``IntegrityError``."""
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None)
    diag = getattr(orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    return (
        str(sqlstate) if sqlstate is not None else None,
        str(constraint) if constraint is not None else None,
    )


def translate_integrity_error(
    exc: IntegrityError,
    *,
    unique_map: Mapping[str, tuple[str, Any]] | None = None,
) -> None:
    """Translate PostgreSQL UniqueViolation, CheckViolation, and FKViolation to domain errors.

    Re-raises ``exc`` only if no domain mapping applies (tdrs/T002, engineering/database.md).
    """
    sqlstate, constraint = extract_pg_error_info(exc)
    if (
        sqlstate == _PG_UNIQUE_VIOLATION
        and unique_map
        and constraint is not None
        and constraint in unique_map
    ):
        message, details = unique_map[constraint]
        raise AlreadyExistsError(message, details=details) from exc
    if sqlstate == _PG_CHECK_VIOLATION:
        raise ValidationFailedError(
            "Database validation constraint failed",
            details={"constraint": constraint} if constraint else None,
        ) from exc
    if sqlstate == _PG_FOREIGN_KEY_VIOLATION:
        raise ValidationFailedError(
            "Referenced record does not exist or violates company isolation",
            details={"constraint": constraint} if constraint else None,
        ) from exc
    raise exc
