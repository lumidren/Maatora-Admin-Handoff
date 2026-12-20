"""Create drivers table, indexes, and least-privilege grants.

Revision ID: 0008_drivers
Revises: 0007_installations_alerts
Create Date: 2026-12-19 15:32:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_drivers"
down_revision: str | Sequence[str] | None = "0007_installations_alerts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create T011 drivers table, indexes, and maatora_app grants (with DELETE for cleanup)."""
    op.execute(
        """
        CREATE TABLE drivers (
          id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          company_id  bigint NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
          full_name   text NOT NULL CHECK (char_length(full_name) BETWEEN 2 AND 60),
          phone       text NOT NULL CHECK (phone ~ '^\\+[1-9][0-9]{1,14}$'),
          archived_at timestamptz NULL,
          archived_by bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
          version     integer NOT NULL DEFAULT 1 CHECK (version >= 1),
          created_at  timestamptz NOT NULL DEFAULT now(),
          updated_at  timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT drivers_archived_pair CHECK ((archived_at IS NULL) = (archived_by IS NULL)),
          CONSTRAINT drivers_company_id_id_key UNIQUE (company_id, id)
        );
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX drivers_phone_active_key "
        "ON drivers (company_id, phone) WHERE archived_at IS NULL;"
    )
    op.execute("CREATE INDEX drivers_company_name_idx ON drivers (company_id, lower(full_name));")

    op.execute("REVOKE ALL ON TABLE drivers FROM maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON drivers TO maatora_app;")


def downgrade() -> None:
    """Drop drivers table."""
    op.execute("DROP TABLE IF EXISTS drivers;")
