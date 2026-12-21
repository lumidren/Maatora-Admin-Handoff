"""Repositories package (Layer 4).

``protocols.py`` holds one ``Protocol`` per storage area plus ``UnitOfWork``. Two classes
implement every contract:

- ``postgres/``: ``Postgres*Repository`` classes, the only code that imports ``app.models``
  or runs SQLAlchemy queries. They ``flush()`` and never ``commit()``; the service ends the
  transaction through ``PostgresUnitOfWork``.
- ``inmemory/``: ``InMemory*Repository`` classes over ``InMemoryStore``, no database.

Both return the same ``*Record`` schemas from ``app.schemas``, never ORM objects.
"""
