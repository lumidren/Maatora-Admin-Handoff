"""PostgreSQL repositories: the real SQL behind every ``app.repositories.protocols`` contract."""

from app.repositories.postgres.activity import PostgresActivityRepository
from app.repositories.postgres.activity_stats import PostgresActivityStatsRepository
from app.repositories.postgres.alert import PostgresAlertRepository
from app.repositories.postgres.auth import PostgresAdminRepository
from app.repositories.postgres.cleanup import PostgresCleanupRepository
from app.repositories.postgres.company import PostgresCompanyRepository
from app.repositories.postgres.driver import PostgresDriverRepository
from app.repositories.postgres.installation import PostgresInstallationRepository
from app.repositories.postgres.live import PostgresTelemetryRepository
from app.repositories.postgres.shipment import PostgresShipmentRepository
from app.repositories.postgres.stock import PostgresStockRepository
from app.repositories.postgres.subscription import PostgresSubscriptionRepository
from app.repositories.postgres.truck import PostgresTruckRepository
from app.repositories.postgres.unit_of_work import PostgresUnitOfWork

__all__ = [
    "PostgresActivityRepository",
    "PostgresActivityStatsRepository",
    "PostgresAdminRepository",
    "PostgresAlertRepository",
    "PostgresCleanupRepository",
    "PostgresCompanyRepository",
    "PostgresDriverRepository",
    "PostgresInstallationRepository",
    "PostgresShipmentRepository",
    "PostgresStockRepository",
    "PostgresSubscriptionRepository",
    "PostgresTelemetryRepository",
    "PostgresTruckRepository",
    "PostgresUnitOfWork",
]
