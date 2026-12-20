"""Pytest fixtures for fast, DB-free in-memory unit and API tests via DI."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.actions.deps import get_container
from app.core.settings import get_settings
from app.main import app
from app.repositories.inmemory import InMemoryStore
from app.services.container import ServiceContainer, get_default_inmemory_store

_TEST_JWT_SECRET = "test-only-jwt-secret-key-at-least-32-bytes-long-0123456789"


@pytest.fixture(autouse=True)
def configure_inmemory_test_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[None]:
    """Isolate every test: REPO_BACKEND=inmemory, fresh InMemoryStore, tmp_path uploads."""
    monkeypatch.setenv("REPO_BACKEND", "inmemory")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("ENABLE_CLEANUP_THREAD", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", _TEST_JWT_SECRET)
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:5173")
    monkeypatch.setenv("ALLOW_BEARER_AUTH", "false")
    get_settings.cache_clear()
    get_default_inmemory_store().reset()
    app.dependency_overrides.clear()

    yield

    app.dependency_overrides.clear()
    get_default_inmemory_store().reset()
    get_settings.cache_clear()


@pytest.fixture
def store() -> InMemoryStore:
    """Fresh isolated InMemoryStore for unit tests."""
    return InMemoryStore()


@pytest.fixture
def container(store: InMemoryStore) -> ServiceContainer:
    """Fully wired ServiceContainer backed by an isolated InMemoryStore."""
    return ServiceContainer.in_memory(store)


@pytest.fixture
def client(container: ServiceContainer) -> Generator[TestClient]:
    """FastAPI TestClient using DI override to inject the test's isolated ServiceContainer."""

    def _override_container() -> Generator[ServiceContainer]:
        yield container

    app.dependency_overrides[get_container] = _override_container
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_container, None)
