"""Dependency injection: both repository sets meet the same Protocols and swap cleanly."""

import inspect
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

import app.repositories.protocols as protocols
from app.actions.deps import get_services
from app.core.settings import Settings
from app.repositories.inmemory.store import InMemoryStore, InMemoryUnitOfWork
from app.repositories.postgres import PostgresUnitOfWork
from app.services.container import Repositories, ServiceContainer

REPOSITORY_FIELDS: dict[str, type[object]] = {
    "uow": protocols.UnitOfWork,
    "admins": protocols.AdminRepository,
    "activity_log": protocols.ActivityRepository,
    "activity_stats": protocols.ActivityStatsRepository,
    "alerts": protocols.AlertRepository,
    "cleanup": protocols.CleanupRepository,
    "companies": protocols.CompanyRepository,
    "drivers": protocols.DriverRepository,
    "installations": protocols.InstallationRepository,
    "shipments": protocols.ShipmentRepository,
    "stock": protocols.StockRepository,
    "subscriptions": protocols.SubscriptionRepository,
    "telemetry": protocols.TelemetryRepository,
    "trucks": protocols.TruckRepository,
}


def _protocol_methods(proto: type[object]) -> dict[str, inspect.Signature]:
    return {
        name: inspect.signature(member)
        for name, member in vars(proto).items()
        if callable(member) and not name.startswith("_")
    }


def test_every_protocol_has_a_postgres_and_an_inmemory_implementation() -> None:
    """Both sets of repositories pass ``isinstance`` against their runtime Protocols."""
    in_memory = Repositories.in_memory(InMemoryStore())
    postgres = Repositories.postgres(MagicMock(spec=Session))
    for field, proto in REPOSITORY_FIELDS.items():
        assert isinstance(getattr(in_memory, field), proto), f"in-memory {field}"
        assert isinstance(getattr(postgres, field), proto), f"postgres {field}"
    assert isinstance(in_memory.uow, InMemoryUnitOfWork)
    assert isinstance(postgres.uow, PostgresUnitOfWork)


def test_implementations_keep_the_exact_protocol_signatures() -> None:
    """Same parameter names, kinds and defaults as the contract, on both sides."""
    in_memory = Repositories.in_memory(InMemoryStore())
    postgres = Repositories.postgres(MagicMock(spec=Session))
    for field, proto in REPOSITORY_FIELDS.items():
        expected = _protocol_methods(proto)
        assert expected, f"{proto.__name__} declares no methods"
        for impl in (getattr(in_memory, field), getattr(postgres, field)):
            for name, signature in expected.items():
                actual = inspect.signature(getattr(type(impl), name))
                assert [(p.name, p.kind, p.default) for p in actual.parameters.values()] == [
                    (p.name, p.kind, p.default) for p in signature.parameters.values()
                ], f"{type(impl).__name__}.{name}"


def test_every_protocol_in_the_module_is_wired_in_the_container() -> None:
    """No contract is left without a slot in ``Repositories``."""
    declared = {
        obj
        for obj in vars(protocols).values()
        if inspect.isclass(obj)
        and getattr(obj, "_is_protocol", False)
        and obj.__module__ == protocols.__name__
    }
    assert declared == set(REPOSITORY_FIELDS.values())


def test_separate_stores_share_no_state() -> None:
    """Two in-memory containers are fully isolated from each other."""
    first = ServiceContainer.in_memory(InMemoryStore())
    second = ServiceContainer.in_memory(InMemoryStore())
    first.auth.create_admin(
        full_name="Admin One", email="one@maatora.com", password="StrongPass123"
    )
    assert first.repositories.admins.get_admin_by_email("one@maatora.com") is not None
    assert second.repositories.admins.get_admin_by_email("one@maatora.com") is None


def test_unit_of_work_rollback_really_undoes_in_memory_writes(store: InMemoryStore) -> None:
    """A failed service call leaves no row and no activity-log entry behind."""
    services = ServiceContainer.in_memory(store)
    services.auth.create_admin(
        full_name="Admin One", email="one@maatora.com", password="StrongPass123"
    )
    rows_before = len(store.activity_log)
    services.repositories.admins.create_admin(
        full_name="Not Kept", email="ghost@maatora.com", password_hash="$argon2id$fake"
    )
    services.repositories.uow.rollback()
    assert services.repositories.admins.get_admin_by_email("ghost@maatora.com") is None
    assert services.repositories.admins.get_admin_by_email("one@maatora.com") is not None
    assert len(store.activity_log) == rows_before


def test_repo_backend_defaults_to_postgres_and_inmemory_needs_no_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PostgreSQL is the default; only the in-memory backend may run without DATABASE_URL."""
    monkeypatch.delenv("REPO_BACKEND", raising=False)
    secret = SecretStr("a-real-random-jwt-secret-with-more-than-32-bytes-0123456789")
    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        Settings(_env_file=None, jwt_secret_key=secret)  # type: ignore[call-arg]
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        jwt_secret_key=secret,
        repo_backend="inmemory",
    )
    assert settings.repo_backend == "inmemory"
    assert settings.database_url is None
    postgres = Settings(
        _env_file=None,  # type: ignore[call-arg]
        jwt_secret_key=secret,
        database_url=SecretStr("postgresql+psycopg://maatora_app:pw@localhost:5432/maatora_dev"),
    )
    assert postgres.repo_backend == "postgres"


def test_routes_receive_the_container_through_depends(client: TestClient) -> None:
    """``get_services`` is the injection point: overriding it swaps every route's backend."""
    seen: list[ServiceContainer] = []
    replacement = ServiceContainer.in_memory(InMemoryStore())

    def _override() -> ServiceContainer:
        seen.append(replacement)
        return replacement

    app = client.app
    app.dependency_overrides[get_services] = _override  # type: ignore[attr-defined]
    try:
        response = client.post(
            "/api/v1/auth/login", json={"email": "nobody@maatora.com", "password": "x" * 12}
        )
    finally:
        app.dependency_overrides.clear()  # type: ignore[attr-defined]
    assert response.status_code == 401
    assert seen == [replacement]
