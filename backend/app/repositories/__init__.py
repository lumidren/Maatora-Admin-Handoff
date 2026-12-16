"""Repositories package (Layer 4).

Repositories are the only modules allowed to import ``app.models.*`` or execute
SQLAlchemy queries. Repositories call ``session.flush()`` (never ``commit()``)
and return plain dataclasses/DTOs defined outside ``app.models``.
"""
