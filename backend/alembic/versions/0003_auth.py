"""Create admin_users, sign_in_attempts, revoked_tokens, activity_log FK, and grants.

Revision ID: 0003_auth
Revises: 0002_activity_log
Create Date: 2026-12-19 14:20:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_auth"
down_revision: str | Sequence[str] | None = "0002_activity_log"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create T003 auth tables, activity_log_admin_fk, and maatora_app grants."""
    op.execute(
        """
        CREATE TABLE admin_users (
          id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          full_name           text NOT NULL CHECK (char_length(full_name) BETWEEN 1 AND 100),
          email               text NOT NULL
            CHECK (email = lower(email) AND char_length(email) BETWEEN 3 AND 254),
          password_hash       text NOT NULL CHECK (password_hash <> ''),
          is_active           boolean NOT NULL DEFAULT true,
          password_changed_at timestamptz NULL,
          created_at          timestamptz NOT NULL DEFAULT now(),
          updated_at          timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT admin_users_email_key UNIQUE (email)
        );
        """
    )
    op.execute(
        """
        CREATE TABLE sign_in_attempts (
          email        text PRIMARY KEY CHECK (email = lower(email) AND email <> ''),
          failed_count integer NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
          locked_until timestamptz NULL,
          updated_at   timestamptz NOT NULL DEFAULT now()
        );
        """
    )
    op.execute(
        """
        CREATE TABLE revoked_tokens (
          jti        uuid PRIMARY KEY,
          expires_at timestamptz NOT NULL
        );
        """
    )
    op.execute("CREATE INDEX revoked_tokens_expires_at_idx ON revoked_tokens (expires_at);")
    op.execute(
        """
        ALTER TABLE activity_log ADD CONSTRAINT activity_log_admin_fk
          FOREIGN KEY (admin_id) REFERENCES admin_users (id) ON DELETE RESTRICT;
        """
    )
    op.execute("REVOKE ALL ON TABLE admin_users FROM maatora_app;")
    op.execute("REVOKE ALL ON TABLE sign_in_attempts FROM maatora_app;")
    op.execute("REVOKE ALL ON TABLE revoked_tokens FROM maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE ON admin_users TO maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON sign_in_attempts TO maatora_app;")
    op.execute("GRANT SELECT, INSERT, DELETE ON revoked_tokens TO maatora_app;")


def downgrade() -> None:
    """Drop activity_log_admin_fk and T003 auth tables."""
    op.execute("ALTER TABLE activity_log DROP CONSTRAINT IF EXISTS activity_log_admin_fk;")
    op.execute("DROP TABLE IF EXISTS revoked_tokens;")
    op.execute("DROP TABLE IF EXISTS sign_in_attempts;")
    op.execute("DROP TABLE IF EXISTS admin_users;")
