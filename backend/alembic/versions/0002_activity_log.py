"""Create immutable hash-chained activity_log table, trigger, indexes, and grants.

Revision ID: 0002_activity_log
Revises: 0001_baseline
Create Date: 2026-12-19 14:15:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_activity_log"
down_revision: str | Sequence[str] | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create activity_log table, indexes, immutability trigger, and maatora_app grants."""
    op.execute(
        """
        CREATE TABLE activity_log (
          id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          occurred_at timestamptz NOT NULL,
          admin_id    bigint NULL,
          action      text   NOT NULL CHECK (action <> ''),
          record_type text   NOT NULL CHECK (record_type <> ''),
          record_id   text   NOT NULL CHECK (record_id <> ''),
          company_id  bigint NULL,
          details     jsonb  NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(details) = 'object'),
          prev_hash   char(64) NOT NULL CHECK (prev_hash ~ '^[0-9a-f]{64}$'),
          hash        char(64) NOT NULL CHECK (hash ~ '^[0-9a-f]{64}$'),
          CONSTRAINT activity_log_prev_hash_key UNIQUE (prev_hash)
        );
        """
    )
    op.execute(
        "CREATE INDEX activity_log_occurred_at_idx ON activity_log (occurred_at DESC, id DESC);"
    )
    op.execute("CREATE INDEX activity_log_admin_idx ON activity_log (admin_id, occurred_at DESC);")
    op.execute(
        "CREATE INDEX activity_log_company_idx ON activity_log (company_id, occurred_at DESC);"
    )
    op.execute("CREATE INDEX activity_log_action_idx ON activity_log (action, occurred_at DESC);")
    op.execute(
        """
        CREATE FUNCTION activity_log_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'activity_log is append-only: % refused', TG_OP;
        END $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER activity_log_immutable
          BEFORE UPDATE OR DELETE OR TRUNCATE ON activity_log
          FOR EACH STATEMENT EXECUTE FUNCTION activity_log_refuse_change();
        """
    )
    op.execute("REVOKE ALL ON TABLE activity_log FROM maatora_app;")
    op.execute("GRANT SELECT, INSERT ON activity_log TO maatora_app;")


def downgrade() -> None:
    """Drop activity_log immutability trigger, function, and table."""
    op.execute("DROP TRIGGER IF EXISTS activity_log_immutable ON activity_log;")
    op.execute("DROP FUNCTION IF EXISTS activity_log_refuse_change();")
    op.execute("DROP TABLE IF EXISTS activity_log;")
