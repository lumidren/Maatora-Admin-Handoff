"""In-memory repositories: every ``app.repositories.protocols`` contract, in RAM, no database."""

from app.repositories.inmemory.activity import InMemoryActivityRepository
from app.repositories.inmemory.activity_stats import InMemoryActivityStatsRepository
from app.repositories.inmemory.alert import InMemoryAlertRepository
from app.repositories.inmemory.auth import InMemoryAdminRepository
from app.repositories.inmemory.cleanup import InMemoryCleanupRepository
from app.repositories.inmemory.company import InMemoryCompanyRepository
from app.repositories.inmemory.driver import InMemoryDriverRepository
from app.repositories.inmemory.installation import InMemoryInstallationRepository
from app.repositories.inmemory.live import InMemoryTelemetryRepository
from app.repositories.inmemory.shipment import InMemoryShipmentRepository
from app.repositories.inmemory.stock import InMemoryStockRepository
from app.repositories.inmemory.store import InMemoryStore, InMemoryUnitOfWork, default_store
from app.repositories.inmemory.subscription import InMemorySubscriptionRepository
from app.repositories.inmemory.truck import InMemoryTruckRepository

__all__ = [
    "InMemoryActivityRepository",
    "InMemoryActivityStatsRepository",
    "InMemoryAdminRepository",
    "InMemoryAlertRepository",
    "InMemoryCleanupRepository",
    "InMemoryCompanyRepository",
    "InMemoryDriverRepository",
    "InMemoryInstallationRepository",
    "InMemoryShipmentRepository",
    "InMemoryStockRepository",
    "InMemoryStore",
    "InMemorySubscriptionRepository",
    "InMemoryTelemetryRepository",
    "InMemoryTruckRepository",
    "InMemoryUnitOfWork",
    "default_store",
]
