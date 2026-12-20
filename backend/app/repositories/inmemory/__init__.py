"""In-memory repository implementations for fast unit tests and DB-less development."""

from app.repositories.inmemory.repositories import (
    InMemoryActivityRepository,
    InMemoryAdminRepository,
    InMemoryAlertRepository,
    InMemoryCompanyRepository,
    InMemoryDriverRepository,
    InMemoryInstallationRepository,
    InMemoryShipmentRepository,
    InMemoryStockRepository,
    InMemoryTelemetryRepository,
    InMemoryTruckRepository,
)
from app.repositories.inmemory.store import InMemoryStore

__all__ = [
    "InMemoryActivityRepository",
    "InMemoryAdminRepository",
    "InMemoryAlertRepository",
    "InMemoryCompanyRepository",
    "InMemoryDriverRepository",
    "InMemoryInstallationRepository",
    "InMemoryShipmentRepository",
    "InMemoryStockRepository",
    "InMemoryStore",
    "InMemoryTelemetryRepository",
    "InMemoryTruckRepository",
]
