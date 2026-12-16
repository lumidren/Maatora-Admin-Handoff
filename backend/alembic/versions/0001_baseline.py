"""Empty baseline revision for Maatora Admin Dashboard.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-13 21:00:00+02:00
"""

from collections.abc import Sequence

revision: str = "0001_baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """No tables in T001; feature tasks T002+ add tables incrementally."""


def downgrade() -> None:
    """Nothing to drop in baseline revision."""
