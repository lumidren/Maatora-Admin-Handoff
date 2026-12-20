"""Create trucks table, indexes, and least-privilege grants.

Revision ID: 0006_trucks
Revises: 0005_stock_and_purchases
Create Date: 2026-12-19 15:15:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_trucks"
down_revision: str | Sequence[str] | None = "0005_stock_and_purchases"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create T005 trucks table, indexes, and maatora_app grants (with DELETE for cleanup)."""
    op.execute(
        """
        CREATE TABLE trucks (
          id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          company_id  bigint NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
          plate       text NOT NULL,
          model       text NULL CHECK (char_length(model) BETWEEN 1 AND 100),
          note        text NULL CHECK (char_length(note) <= 500),
          archived_at timestamptz NULL,
          archived_by bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
          version     integer NOT NULL DEFAULT 1 CHECK (version >= 1),
          created_at  timestamptz NOT NULL DEFAULT now(),
          updated_at  timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT trucks_plate_normalised CHECK (
            plate ~ '^[ء-ي]{1,3}[0-9]{1,4}$' AND plate !~ '[آأإةي]'
          ),
          CONSTRAINT trucks_archived_pair CHECK ((archived_at IS NULL) = (archived_by IS NULL)),
          CONSTRAINT trucks_company_id_id_key UNIQUE (company_id, id)
        );
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX trucks_plate_active_key ON trucks (plate) WHERE archived_at IS NULL;"
    )
    op.execute("CREATE INDEX trucks_company_idx ON trucks (company_id, archived_at);")

    op.execute("REVOKE ALL ON TABLE trucks FROM maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON trucks TO maatora_app;")


def downgrade() -> None:
    """Drop trucks table."""
    op.execute("DROP TABLE IF EXISTS trucks;")
