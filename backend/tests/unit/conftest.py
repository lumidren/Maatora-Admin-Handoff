"""Fixtures for the fast unit suite: in-memory repositories only, PostgreSQL forbidden.

Every test runs with ``REPO_BACKEND=inmemory`` and no ``DATABASE_URL``; opening a database
session or engine raises, so a test that reached PostgreSQL by accident fails loudly.
"""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.core.database as database
import app.services.container as container
from app.core.settings import get_settings
from app.main import create_app
from app.repositories.inmemory.store import InMemoryStore, default_store
from app.services.container import ServiceContainer

TEST_JWT_SECRET = "unit-test-only-jwt-secret-key-at-least-32-bytes-0123456789"
FRONTEND_ORIGIN = "http://localhost:5173"


def _no_database(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("unit tests must not open a PostgreSQL connection")


@pytest.fixture(autouse=True)
def inmemory_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """REPO_BACKEND=inmemory, no DATABASE_URL, tmp uploads, and no way to reach PostgreSQL."""
    monkeypatch.setenv("REPO_BACKEND", "inmemory")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("ENABLE_CLEANUP_THREAD", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("FRONTEND_ORIGIN", FRONTEND_ORIGIN)
    monkeypatch.setenv("ALLOW_BEARER_AUTH", "false")
    monkeypatch.setattr(database, "get_engine", _no_database)
    monkeypatch.setattr(database, "get_session_factory", _no_database)
    monkeypatch.setattr(container, "get_session_factory", _no_database)
    get_settings.cache_clear()
    default_store.cache_clear()
    yield
    default_store.cache_clear()
    get_settings.cache_clear()


@pytest.fixture
def store() -> InMemoryStore:
    """This test's empty process-wide store, shared by ``services``, the API and the CLI."""
    return default_store()


@pytest.fixture
def services(store: InMemoryStore) -> ServiceContainer:
    """Every service wired to ``store`` through the composition root."""
    return ServiceContainer.in_memory(store)


@pytest.fixture
def client() -> Generator[TestClient]:
    """HTTP client on the real app; ``get_services`` picks the in-memory store itself."""
    with TestClient(create_app(), base_url="http://testserver") as test_client:
        test_client.headers.update({"Origin": FRONTEND_ORIGIN})
        yield test_client
