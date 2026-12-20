"""Tests proving Dependency Injection, Protocol conformance, and dual-repo swappability."""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session

from app.repositories.inmemory import InMemoryStore
from app.repositories.protocols import (
    ActivityRepository,
    AdminRepository,
    AlertRepository,
    CompanyRepository,
    DriverRepository,
    InstallationRepository,
    ShipmentRepository,
    StockRepository,
    TelemetryRepository,
    TruckRepository,
)
from app.services.container import ServiceContainer


def test_both_inmemory_and_postgres_repositories_conform_to_protocols() -> None:
    """Every InMemory* and Postgres* repository implements its @runtime_checkable Protocol."""
    inmem = ServiceContainer.in_memory(InMemoryStore())
    mock_session = MagicMock(spec=Session)
    pg = ServiceContainer.postgres(mock_session)

    pairs: list[tuple[str, type[object]]] = [
        ("admins", AdminRepository),
        ("activity", ActivityRepository),
        ("companies", CompanyRepository),
        ("trucks", TruckRepository),
        ("drivers", DriverRepository),
        ("stock", StockRepository),
        ("installations", InstallationRepository),
        ("alerts", AlertRepository),
        ("shipments", ShipmentRepository),
        ("telemetry", TelemetryRepository),
    ]

    for attr, proto in pairs:
        assert isinstance(getattr(inmem.repos, attr), proto), f"InMemory {attr} failed Protocol"
        assert isinstance(getattr(pg.repos, attr), proto), f"Postgres {attr} failed Protocol"


def test_postgres_repositories_raise_clear_not_implemented_until_schema_lands() -> None:
    """Postgres repositories wire cleanly through DI and report pending schema on call."""
    mock_session = MagicMock(spec=Session)
    pg = ServiceContainer.postgres(mock_session)

    with pytest.raises(NotImplementedError, match="engineering/database.md"):
        pg.companies.list_companies()

    with pytest.raises(NotImplementedError, match="engineering/database.md"):
        pg.auth.login(email="admin@maatora.com", password="Password123!")


def test_inmemory_containers_are_completely_isolated_when_injected() -> None:
    """Two ServiceContainers with separate InMemoryStores share zero state."""
    c1 = ServiceContainer.in_memory(InMemoryStore())
    c2 = ServiceContainer.in_memory(InMemoryStore())

    c1.auth.create_admin(full_name="Admin One", email="one@maatora.com", password="Password123!")

    assert c1.repos.admins.get_by_email("one@maatora.com") is not None
    assert c2.repos.admins.get_by_email("one@maatora.com") is None
