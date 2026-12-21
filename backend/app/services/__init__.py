"""Services package (Layer 3).

Services enforce PRD business rules and coordinate repositories. Each service is a class
that receives its repository ``Protocol``s, its ``UnitOfWork`` and any other service it
needs through ``__init__``; ``container.py`` (the composition root) wires them for
PostgreSQL or for the in-memory store. Services end transactions only through
``UnitOfWork.commit()`` / ``rollback()``.
"""
