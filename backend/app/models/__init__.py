"""SQLAlchemy models package.

Layer 4 boundary: only ``app.repositories.*`` (and Alembic migrations) may import
``app.models.*``. Layer 3 services must never import ORM models directly.
"""
