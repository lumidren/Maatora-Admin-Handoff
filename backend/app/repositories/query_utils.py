"""Shared query utilities for Layer 4 repositories."""


def escape_ilike(term: str) -> str:
    """Escape ``\\``, ``%``, and ``_`` for PostgreSQL ``ILIKE ... ESCAPE '\\\\'`` queries."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
