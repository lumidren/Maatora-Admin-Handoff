"""Create purchases and devices tables, indexes, and least-privilege grants.

Revision ID: 0005_stock_and_purchases
Revises: 0004_companies_and_contracts
Create Date: 2026-12-19 14:32:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_stock_and_purchases"
down_revision: str | Sequence[str] | None = "0004_companies_and_contracts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create T006 purchases and devices tables, indexes, and maatora_app grants."""
    op.execute(
        """
        CREATE TABLE purchases (
          id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          purchased_on    date NOT NULL,
          model           text NOT NULL CHECK (char_length(model) BETWEEN 1 AND 100),
          quantity        integer NOT NULL CHECK (quantity >= 1),
          bought_by       text NOT NULL CHECK (char_length(bought_by) BETWEEN 1 AND 100),
          received_by     text NOT NULL CHECK (char_length(received_by) BETWEEN 1 AND 100),
          supplier        text NULL CHECK (char_length(supplier) BETWEEN 1 AND 100),
          total_cost      numeric(12,2) NULL CHECK (total_cost >= 0),
          currency        text NOT NULL DEFAULT 'EGP' CHECK (currency = 'EGP'),
          receipt_file_id uuid NULL REFERENCES stored_files (id) ON DELETE RESTRICT,
          version         integer NOT NULL DEFAULT 1 CHECK (version >= 1),
          created_at      timestamptz NOT NULL DEFAULT now(),
          updated_at      timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT purchases_receipt_file_key UNIQUE (receipt_file_id)
        );
        """
    )
    op.execute("CREATE INDEX purchases_list_idx ON purchases (purchased_on DESC, id DESC);")

    op.execute(
        """
        CREATE TABLE devices (
          id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          code          text NOT NULL CHECK (char_length(code) BETWEEN 1 AND 100),
          serial_number text NOT NULL CHECK (char_length(serial_number) BETWEEN 1 AND 100),
          purchase_id   bigint NOT NULL REFERENCES purchases (id) ON DELETE RESTRICT,
          status        text NOT NULL DEFAULT 'in_stock'
                        CHECK (status IN ('in_stock', 'installed', 'fault', 'archived')),
          fault_on      date NULL,
          fault_note    text NULL CHECK (char_length(fault_note) BETWEEN 1 AND 500),
          archived_at   timestamptz NULL,
          archived_by   bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
          version       integer NOT NULL DEFAULT 1 CHECK (version >= 1),
          created_at    timestamptz NOT NULL DEFAULT now(),
          updated_at    timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT devices_code_key UNIQUE (code),
          CONSTRAINT devices_serial_number_key UNIQUE (serial_number),
          CONSTRAINT devices_fault_fields CHECK (
            (status = 'fault') = (fault_on IS NOT NULL)
            AND (fault_on IS NULL) = (fault_note IS NULL)
          ),
          CONSTRAINT devices_archived_fields CHECK (
            (status = 'archived') = (archived_at IS NOT NULL)
            AND (archived_at IS NULL) = (archived_by IS NULL)
          )
        );
        """
    )
    op.execute("CREATE INDEX devices_status_idx ON devices (status, code);")
    op.execute("CREATE INDEX devices_purchase_idx ON devices (purchase_id);")

    op.execute("REVOKE ALL ON TABLE purchases, devices FROM maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE ON purchases, devices TO maatora_app;")


def downgrade() -> None:
    """Drop devices and purchases tables."""
    op.execute("DROP TABLE IF EXISTS devices;")
    op.execute("DROP TABLE IF EXISTS purchases;")
