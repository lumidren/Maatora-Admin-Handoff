"""Create shipment_code_seq and shipments table, constraints, indexes, and grants.

Revision ID: 0009_shipments
Revises: 0008_drivers
Create Date: 2026-12-19 15:40:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_shipments"
down_revision: str | Sequence[str] | None = "0008_drivers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create T012 shipment_code_seq and shipments table with least-privilege grants."""
    op.execute("CREATE SEQUENCE shipment_code_seq START WITH 101;")
    op.execute(
        """
        CREATE TABLE shipments (
          id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          code          text NOT NULL DEFAULT ('S-' || nextval('shipment_code_seq')),
          status        text NOT NULL DEFAULT 'draft' CHECK (
            status IN ('draft', 'planned', 'in_progress', 'completed', 'cancelled')
          ),
          company_id    bigint NULL REFERENCES companies (id) ON DELETE RESTRICT,
          truck_id      bigint NULL,
          driver_id     bigint NULL,
          origin        text NULL CHECK (char_length(origin) BETWEEN 2 AND 100),
          destination   text NULL CHECK (char_length(destination) BETWEEN 2 AND 100),
          temp_min_c    numeric NULL CHECK (
            temp_min_c BETWEEN -40 AND 40 AND temp_min_c = round(temp_min_c, 1)
          ),
          temp_max_c    numeric NULL CHECK (
            temp_max_c BETWEEN -40 AND 40 AND temp_max_c = round(temp_max_c, 1)
          ),
          planned_start timestamptz NULL,
          planned_end   timestamptz NULL,
          actual_start  timestamptz NULL,
          actual_end    timestamptz NULL,
          cancel_reason text NULL CHECK (char_length(cancel_reason) BETWEEN 2 AND 200),
          cancelled_by  bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
          cancelled_at  timestamptz NULL,
          version       integer NOT NULL DEFAULT 1 CHECK (version >= 1),
          created_at    timestamptz NOT NULL DEFAULT now(),
          updated_at    timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT shipments_code_key UNIQUE (code),
          CONSTRAINT shipments_truck_same_company
            FOREIGN KEY (company_id, truck_id)
            REFERENCES trucks (company_id, id) ON DELETE RESTRICT,
          CONSTRAINT shipments_driver_same_company
            FOREIGN KEY (company_id, driver_id)
            REFERENCES drivers (company_id, id) ON DELETE RESTRICT,
          CONSTRAINT shipments_no_company_no_resources
            CHECK (company_id IS NOT NULL OR (truck_id IS NULL AND driver_id IS NULL)),
          CONSTRAINT shipments_planned_fields_required CHECK (status IN ('draft', 'cancelled') OR (
            company_id IS NOT NULL AND truck_id IS NOT NULL AND driver_id IS NOT NULL
            AND origin IS NOT NULL AND destination IS NOT NULL
            AND temp_min_c IS NOT NULL AND temp_max_c IS NOT NULL
            AND planned_start IS NOT NULL AND planned_end IS NOT NULL)),
          CONSTRAINT shipments_limits_in_order CHECK (temp_min_c <= temp_max_c),
          CONSTRAINT shipments_planned_times_in_order CHECK (planned_end > planned_start),
          CONSTRAINT shipments_actual_times_in_order CHECK (actual_end >= actual_start),
          CONSTRAINT shipments_unstarted_has_no_actual_start
            CHECK (status NOT IN ('draft', 'planned') OR actual_start IS NULL),
          CONSTRAINT shipments_started_has_actual_start
            CHECK (status NOT IN ('in_progress', 'completed') OR actual_start IS NOT NULL),
          CONSTRAINT shipments_completed_actual_end
            CHECK ((status = 'completed') = (actual_end IS NOT NULL)),
          CONSTRAINT shipments_cancel_fields CHECK (
            (status = 'cancelled') = (cancel_reason IS NOT NULL)
            AND (cancel_reason IS NULL) = (cancelled_by IS NULL)
            AND (cancel_reason IS NULL) = (cancelled_at IS NULL))
        );
        """
    )
    op.execute("ALTER SEQUENCE shipment_code_seq OWNED BY shipments.code;")
    op.execute(
        "CREATE UNIQUE INDEX shipments_one_open_per_truck "
        "ON shipments (truck_id) WHERE status IN ('planned', 'in_progress');"
    )
    op.execute(
        "CREATE UNIQUE INDEX shipments_one_open_per_driver "
        "ON shipments (driver_id) WHERE status IN ('planned', 'in_progress');"
    )
    op.execute("CREATE INDEX shipments_list_idx ON shipments (created_at DESC, id DESC);")
    op.execute(
        "CREATE INDEX shipments_company_list_idx "
        "ON shipments (company_id, created_at DESC, id DESC);"
    )
    op.execute("CREATE INDEX shipments_company_start_idx ON shipments (company_id, planned_start);")

    op.execute("REVOKE ALL ON TABLE shipments FROM maatora_app;")
    op.execute("REVOKE ALL ON SEQUENCE shipment_code_seq FROM maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE ON shipments TO maatora_app;")
    op.execute("GRANT USAGE, SELECT ON SEQUENCE shipment_code_seq TO maatora_app;")


def downgrade() -> None:
    """Drop shipments table and shipment_code_seq."""
    op.execute("DROP TABLE IF EXISTS shipments;")
    op.execute("DROP SEQUENCE IF EXISTS shipment_code_seq;")
