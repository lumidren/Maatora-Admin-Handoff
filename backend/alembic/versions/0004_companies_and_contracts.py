"""Create companies, stored_files, contracts, activity_log_company_fk, and grants.

Revision ID: 0004_companies_and_contracts
Revises: 0003_auth
Create Date: 2026-12-19 14:26:00+02:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_companies_and_contracts"
down_revision: str | Sequence[str] | None = "0003_auth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create T004 tables, indexes, activity_log_company_fk, and maatora_app grants."""
    op.execute(
        """
        CREATE TABLE companies (
          id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          name               text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
          contract_signed_on date NOT NULL,
          contract_starts_on date NOT NULL,
          contact_name       text NOT NULL CHECK (char_length(contact_name) BETWEEN 1 AND 100),
          contact_phone      text NOT NULL CHECK (contact_phone ~ '^\\+[1-9][0-9]{1,14}$'),
          contact_email      text NOT NULL CHECK (char_length(contact_email) BETWEEN 3 AND 254),
          contact_address    text NOT NULL CHECK (char_length(contact_address) BETWEEN 1 AND 500),
          is_active          boolean NOT NULL DEFAULT true,
          version            integer NOT NULL DEFAULT 1 CHECK (version >= 1),
          created_at         timestamptz NOT NULL DEFAULT now(),
          updated_at         timestamptz NOT NULL DEFAULT now()
        );
        """
    )
    op.execute("CREATE UNIQUE INDEX companies_name_key ON companies (lower(name));")
    op.execute("CREATE INDEX companies_list_idx ON companies (is_active DESC, lower(name));")

    op.execute(
        """
        CREATE TABLE stored_files (
          id            uuid PRIMARY KEY,
          original_name text NOT NULL CHECK (char_length(original_name) BETWEEN 1 AND 255),
          content_type  text NOT NULL CHECK (content_type = 'application/pdf'),
          size_bytes    integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
          uploaded_by   bigint NOT NULL REFERENCES admin_users (id) ON DELETE RESTRICT,
          uploaded_at   timestamptz NOT NULL DEFAULT now()
        );
        """
    )

    op.execute(
        """
        CREATE TABLE contracts (
          id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          company_id      bigint NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
          number          text NOT NULL CHECK (char_length(number) BETWEEN 1 AND 100),
          contractor_name text NOT NULL CHECK (char_length(contractor_name) BETWEEN 1 AND 100),
          signed_on       date NOT NULL,
          starts_on       date NOT NULL,
          ends_on         date NULL,
          pdf_file_id     uuid NOT NULL REFERENCES stored_files (id) ON DELETE RESTRICT,
          version         integer NOT NULL DEFAULT 1 CHECK (version >= 1),
          created_at      timestamptz NOT NULL DEFAULT now(),
          updated_at      timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT contracts_dates_in_order CHECK (ends_on IS NULL OR ends_on >= starts_on),
          CONSTRAINT contracts_number_key UNIQUE (company_id, number),
          CONSTRAINT contracts_pdf_file_key UNIQUE (pdf_file_id)
        );
        """
    )
    op.execute(
        "CREATE INDEX contracts_company_idx ON contracts (company_id, signed_on DESC, id DESC);"
    )

    op.execute(
        """
        ALTER TABLE activity_log ADD CONSTRAINT activity_log_company_fk
          FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE RESTRICT;
        """
    )

    op.execute("REVOKE ALL ON TABLE companies, stored_files, contracts FROM maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE ON companies TO maatora_app;")
    op.execute("GRANT SELECT, INSERT ON stored_files TO maatora_app;")
    op.execute("GRANT SELECT, INSERT, UPDATE ON contracts TO maatora_app;")


def downgrade() -> None:
    """Drop activity_log_company_fk and T004 tables."""
    op.execute("ALTER TABLE activity_log DROP CONSTRAINT IF EXISTS activity_log_company_fk;")
    op.execute("DROP TABLE IF EXISTS contracts;")
    op.execute("DROP TABLE IF EXISTS stored_files;")
    op.execute("DROP TABLE IF EXISTS companies;")
