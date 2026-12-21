"""Pytest fixtures enforcing maatora_test isolation, Alembic migrations, and maatora_app runtime."""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from alembic import command
from app.core.database import get_session_factory, reset_db_engines
from app.core.settings import get_settings
from app.main import app

BACKEND_ROOT = Path(__file__).resolve().parents[2]
_TEST_JWT_SECRET = "test-only-jwt-secret-key-at-least-32-bytes-long-0123456789"


def _read_dotenv(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        cleaned = value.strip()
        if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"'}:
            cleaned = cleaned[1:-1]
        values[key.strip()] = cleaned
    return values


def _require_test_url(var_name: str, dotenv_values: dict[str, str]) -> str:
    url = os.environ.get(var_name) or dotenv_values.get(var_name)
    if not url:
        raise RuntimeError(
            f"{var_name} is required to run pytest. Copy backend/.env.example to backend/.env "
            "and configure TEST_DATABASE_URL and TEST_MIGRATION_DATABASE_URL for maatora_test."
        )
    parsed = make_url(url)
    if parsed.database != "maatora_test":
        raise RuntimeError(
            f"{var_name} must target database 'maatora_test', got {parsed.database!r}. "
            "Refusing to run tests against any non-test database."
        )
    return url


def _resolve_test_urls() -> tuple[str, str]:
    dotenv_values = _read_dotenv(BACKEND_ROOT / ".env")
    app_url = _require_test_url("TEST_DATABASE_URL", dotenv_values)
    migration_url = _require_test_url("TEST_MIGRATION_DATABASE_URL", dotenv_values)
    return app_url, migration_url


@pytest.fixture(scope="session")
def test_db_urls() -> tuple[str, str]:
    """Return validated (TEST_DATABASE_URL, TEST_MIGRATION_DATABASE_URL) for maatora_test."""
    return _resolve_test_urls()


@pytest.fixture(scope="session", autouse=True)
def migrate_test_database(test_db_urls: tuple[str, str]) -> Generator[None]:
    """Run Alembic upgrade head once per pytest session against maatora_test as owner role."""
    app_url, migration_url = test_db_urls

    os.environ["DATABASE_URL"] = app_url
    os.environ["ENABLE_CLEANUP_THREAD"] = "false"
    os.environ.setdefault("JWT_SECRET_KEY", _TEST_JWT_SECRET)
    os.environ.setdefault("FRONTEND_ORIGIN", "http://localhost:5173")
    get_settings.cache_clear()
    reset_db_engines()

    alembic_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", migration_url)
    command.upgrade(alembic_cfg, "head")

    yield

    reset_db_engines()
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def owner_engine(test_db_urls: tuple[str, str]) -> Generator[Engine]:
    """SQLAlchemy engine connected to maatora_test as the owner role (for resets only)."""
    _, migration_url = test_db_urls
    engine = create_engine(migration_url, pool_pre_ping=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def reset_test_tables(
    owner_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    test_db_urls: tuple[str, str],
) -> Generator[None]:
    """Isolate every test: reset user tables on maatora_test and use tmp_path UPLOAD_DIR."""
    app_url, _ = test_db_urls
    monkeypatch.setenv("REPO_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_URL", app_url)
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("ENABLE_CLEANUP_THREAD", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", _TEST_JWT_SECRET)
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:5173")
    monkeypatch.setenv("ALLOW_BEARER_AUTH", "false")
    get_settings.cache_clear()

    _truncate_user_tables(owner_engine)
    yield
    _truncate_user_tables(owner_engine)
    get_settings.cache_clear()


def _truncate_user_tables(owner_engine: Engine) -> None:
    """Empty all public user tables (excluding alembic_version) inside one transaction."""
    with owner_engine.begin() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' AND tablename <> 'alembic_version' "
                    "ORDER BY tablename"
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return

        has_activity_log = "activity_log" in rows
        if has_activity_log:
            conn.execute(text("ALTER TABLE activity_log DISABLE TRIGGER USER"))
        try:
            quoted_tables = ", ".join(f'"{table}"' for table in rows)
            conn.execute(text(f"TRUNCATE TABLE {quoted_tables} RESTART IDENTITY CASCADE"))
        finally:
            if has_activity_log:
                conn.execute(text("ALTER TABLE activity_log ENABLE TRIGGER USER"))


@pytest.fixture
def db_session() -> Generator[Session]:
    """Yield a runtime SQLAlchemy session connected as maatora_app to maatora_test."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client() -> Generator[TestClient]:
    """FastAPI TestClient connected as maatora_app against maatora_test."""
    with TestClient(app) as test_client:
        yield test_client
