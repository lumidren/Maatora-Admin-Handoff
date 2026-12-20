"""Create device_installations, subscriptions, and alerts tables, indexes, and grants.

Revision ID: 0007_installations_alerts
Revises: 0006_trucks
Create Date: 2026-12-19 15:25:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_installations_alerts"
down_revision: str | Sequence[str] | None = "0006_trucks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create T007 device_installations, subscriptions, and alerts tables with grants."""
    op.execute(
        """
        CREATE TABLE device_installations (
          id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          company_id       bigint NOT NULL,
          truck_id         bigint NOT NULL,
          device_id        bigint NOT NULL REFERENCES devices (id) ON DELETE RESTRICT,
          installer_name   text NOT NULL CHECK (char_length(installer_name) BETWEEN 1 AND 100),
          installer_phone  text NOT NULL CHECK (installer_phone ~ '^\\+[1-9][0-9]{1,14}$'),
          installed_on     date NOT NULL,
          end_reason       text NULL CHECK (end_reason IN ('removed', 'fault')),
          removed_on       date NULL,
          removed_by_name  text NULL CHECK (char_length(removed_by_name) BETWEEN 1 AND 100),
          removed_by_phone text NULL CHECK (removed_by_phone ~ '^\\+[1-9][0-9]{1,14}$'),
          removed_at       timestamptz NULL,
          created_at       timestamptz NOT NULL DEFAULT now(),
          updated_at       timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT device_installations_truck_same_company
            FOREIGN KEY (company_id, truck_id)
            REFERENCES trucks (company_id, id) ON DELETE RESTRICT,
          CONSTRAINT device_installations_end_fields CHECK (
            (end_reason IS NULL AND removed_on IS NULL AND removed_by_name IS NULL
               AND removed_by_phone IS NULL AND removed_at IS NULL)
            OR (end_reason IS NOT NULL AND removed_on IS NOT NULL AND removed_by_name IS NOT NULL
               AND removed_by_phone IS NOT NULL AND removed_at IS NOT NULL)
          ),
          CONSTRAINT device_installations_dates_in_order
            CHECK (removed_on IS NULL OR removed_on >= installed_on),
          CONSTRAINT device_installations_company_id_id_key UNIQUE (company_id, id)
        );
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX device_installations_one_per_device "
        "ON device_installations (device_id) WHERE removed_on IS NULL;"
    )
    op.execute(
        "CREATE UNIQUE INDEX device_installations_one_per_truck "
        "ON device_installations (truck_id) WHERE removed_on IS NULL;"
    )
    op.execute(
        "CREATE INDEX device_installations_truck_idx "
        "ON device_installations (truck_id, installed_on DESC);"
    )
    op.execute(
        "CREATE INDEX device_installations_device_idx "
        "ON device_installations (device_id, installed_on DESC);"
    )

    op.execute(
        """
        CREATE TABLE subscriptions (
          id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          company_id      bigint NOT NULL,
          installation_id bigint NOT NULL,
          starts_on       date NOT NULL,
          ends_on         date NULL,
          monthly_amount  numeric(12,2) NULL CHECK (monthly_amount >= 0),
          currency        text NOT NULL DEFAULT 'EGP' CHECK (currency = 'EGP'),
          created_at      timestamptz NOT NULL DEFAULT now(),
          updated_at      timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT subscriptions_installation_same_company
            FOREIGN KEY (company_id, installation_id)
            REFERENCES device_installations (company_id, id) ON DELETE RESTRICT,
          CONSTRAINT subscriptions_installation_key UNIQUE (installation_id),
          CONSTRAINT subscriptions_dates_in_order
            CHECK (ends_on IS NULL OR ends_on >= starts_on)
        );
        """
    )
    op.execute(
        "CREATE INDEX subscriptions_company_idx "
        "ON subscriptions (company_id, starts_on DESC, id DESC);"
    )

    op.execute(
        """
        CREATE TABLE alerts (
          id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          company_id      bigint NOT NULL,
          installation_id bigint NOT NULL,
          fault_on        date NOT NULL,
          fault_note      text NOT NULL CHECK (char_length(fault_note) BETWEEN 1 AND 500),
          acknowledged_by bigint NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
          acknowledged_at timestamptz NULL,
          resolved_at     timestamptz NULL,
          created_at      timestamptz NOT NULL DEFAULT now(),
          updated_at      timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT alerts_installation_same_company
            FOREIGN KEY (company_id, installation_id)
            REFERENCES device_installations (company_id, id) ON DELETE RESTRICT,
          CONSTRAINT alerts_installation_key UNIQUE (installation_id),
          CONSTRAINT alerts_acknowledged_pair
            CHECK ((acknowledged_by IS NULL) = (acknowledged_at IS NULL))
        );
        """
    )
    op.execute(
        "CREATE INDEX alerts_company_idx "
        "ON alerts (company_id, resolved_at, fault_on DESC, id DESC);"
    )

    op.execute("REVOKE ALL ON TABLE device_installations, subscriptions, alerts FROM maatora_app;")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON device_installations, subscriptions, alerts "
        "TO maatora_app;"
    )


def downgrade() -> None:
    """Drop alerts, subscriptions, and device_installations tables."""
    op.execute("DROP TABLE IF EXISTS alerts;")
    op.execute("DROP TABLE IF EXISTS subscriptions;")
    op.execute("DROP TABLE IF EXISTS device_installations;")
