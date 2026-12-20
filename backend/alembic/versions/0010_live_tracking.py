"""Create telemetry_readings and live_view_visits tables, indexes, and grants.

Revision ID: 0010_live_tracking
Revises: 0009_shipments
Create Date: 2026-12-19 19:16:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010_live_tracking"
down_revision: str | Sequence[str] | None = "0009_shipments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create T009 telemetry_readings and live_view_visits with least-privilege grants."""
    op.execute(
        """
        CREATE TABLE telemetry_readings (
          id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          device_id     bigint NOT NULL REFERENCES devices (id) ON DELETE RESTRICT,
          recorded_at   timestamptz NOT NULL,
          latitude      numeric(8,6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
          longitude     numeric(9,6) NOT NULL CHECK (longitude BETWEEN -180 AND 180),
          temperature_c numeric(5,2) NOT NULL,
          device_status text NOT NULL CHECK (char_length(device_status) BETWEEN 1 AND 100),
          warning_note  text NULL CHECK (char_length(warning_note) BETWEEN 1 AND 500),
          created_at    timestamptz NOT NULL DEFAULT now()
        );
        """
    )
    op.execute(
        "CREATE INDEX telemetry_readings_device_time_idx "
        "ON telemetry_readings (device_id, recorded_at DESC);"
    )

    op.execute(
        """
        CREATE TABLE live_view_visits (
          admin_id       bigint NOT NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
          shipment_id    bigint NOT NULL REFERENCES shipments (id) ON DELETE RESTRICT,
          session_jti    uuid NOT NULL,
          last_called_at timestamptz NOT NULL,
          PRIMARY KEY (admin_id, shipment_id, session_jti)
        );
        """
    )
    op.execute("CREATE INDEX live_view_visits_jti_idx ON live_view_visits (session_jti);")
    op.execute("CREATE INDEX live_view_visits_last_call_idx ON live_view_visits (last_called_at);")

    op.execute("REVOKE ALL ON TABLE telemetry_readings FROM maatora_app;")
    op.execute("REVOKE ALL ON TABLE live_view_visits FROM maatora_app;")
    op.execute("GRANT SELECT, INSERT ON telemetry_readings TO maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON live_view_visits TO maatora_app;")


def downgrade() -> None:
    """Drop live_view_visits and telemetry_readings tables."""
    op.execute("DROP TABLE IF EXISTS live_view_visits;")
    op.execute("DROP TABLE IF EXISTS telemetry_readings;")
