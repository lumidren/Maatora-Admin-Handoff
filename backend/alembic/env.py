"""Alembic migration environment.

Reads ``sqlalchemy.url`` from programmatic Alembic config first (used by pytest
against ``maatora_test``), falling back to ``MIGRATION_DATABASE_URL`` from the
environment or ``backend/.env``. Never reads ``DATABASE_URL`` and never imports
``app.core.settings`` so the owner role stays isolated from runtime settings.
"""

import os
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import engine_from_config, pool

from alembic import context
from app.core.database import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _read_env_file_value(env_path: Path, key: str) -> str | None:
    if not env_path.is_file():
        return None
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip() == key:
            cleaned = value.strip()
            if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"'}:
                return cleaned[1:-1]
            return cleaned
    return None


def _get_migration_url() -> str:
    configured = config.get_main_option("sqlalchemy.url")
    if configured:
        return configured
    env_url = os.environ.get("MIGRATION_DATABASE_URL")
    if env_url:
        return env_url
    dotenv_url = _read_env_file_value(
        Path(__file__).resolve().parents[1] / ".env", "MIGRATION_DATABASE_URL"
    )
    if dotenv_url:
        return dotenv_url
    raise RuntimeError(
        "MIGRATION_DATABASE_URL is not set and sqlalchemy.url was not provided to Alembic."
    )


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = _get_migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _get_migration_url()

    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
