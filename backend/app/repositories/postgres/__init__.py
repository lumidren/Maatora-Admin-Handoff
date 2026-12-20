"""PostgreSQL repository implementations (ready to wire once DB schema is finalized)."""

from app.repositories.postgres.repositories import (
    PostgresActivityRepository,
    PostgresAdminRepository,
    PostgresAlertRepository,
    PostgresCompanyRepository,
    PostgresDriverRepository,
    PostgresInstallationRepository,
    PostgresShipmentRepository,
    PostgresStockRepository,
    PostgresTelemetryRepository,
    PostgresTruckRepository,
)

__all__ = [
    "PostgresActivityRepository",
    "PostgresAdminRepository",
    "PostgresAlertRepository",
    "PostgresCompanyRepository",
    "PostgresDriverRepository",
    "PostgresInstallationRepository",
    "PostgresShipmentRepository",
    "PostgresStockRepository",
    "PostgresTelemetryRepository",
    "PostgresTruckRepository",
]
