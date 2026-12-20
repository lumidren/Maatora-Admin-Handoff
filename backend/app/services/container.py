"""Dependency Injection composition root wiring repositories -> services.

Switches cleanly between:
- ``InMemory*Repository`` (default, zero database required, ideal for unit tests & Phase 1)
- ``Postgres*Repository`` (wired to SQLAlchemy ``Session``, ready once DB schema lands)

Services only depend on the ``Protocol`` interfaces in ``app.repositories.protocols``,
so swapping implementations requires zero changes in ``app/services/`` or ``app/actions/``.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.repositories.inmemory import (
    InMemoryActivityRepository,
    InMemoryAdminRepository,
    InMemoryAlertRepository,
    InMemoryCompanyRepository,
    InMemoryDriverRepository,
    InMemoryInstallationRepository,
    InMemoryShipmentRepository,
    InMemoryStockRepository,
    InMemoryStore,
    InMemoryTelemetryRepository,
    InMemoryTruckRepository,
)
from app.repositories.postgres import (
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
from app.services.activity_service import ActivityService
from app.services.alert_service import AlertService
from app.services.auth_service import AuthService
from app.services.company_service import CompanyService
from app.services.driver_service import DriverService
from app.services.installation_service import InstallationService
from app.services.live_service import ActivityStatsService, CleanupService, LiveTrackingService
from app.services.shipment_service import ShipmentService
from app.services.stock_service import StockService
from app.services.truck_service import TruckService


@dataclass(frozen=True, slots=True)
class RepositoryBundle:
    """All 10 domain repository instances conforming to their Protocols."""

    admins: AdminRepository
    activity: ActivityRepository
    companies: CompanyRepository
    trucks: TruckRepository
    drivers: DriverRepository
    stock: StockRepository
    installations: InstallationRepository
    alerts: AlertRepository
    shipments: ShipmentRepository
    telemetry: TelemetryRepository


@dataclass(frozen=True, slots=True)
class ServiceContainer:
    """DI container exposing all domain services constructed from a RepositoryBundle."""

    repos: RepositoryBundle
    activity: ActivityService
    auth: AuthService
    companies: CompanyService
    trucks: TruckService
    drivers: DriverService
    stock: StockService
    installations: InstallationService
    alerts: AlertService
    shipments: ShipmentService
    live: LiveTrackingService
    activity_stats: ActivityStatsService
    cleanup: CleanupService

    @classmethod
    def from_repos(cls, repos: RepositoryBundle) -> "ServiceContainer":
        activity_svc = ActivityService(repos.activity, repos.admins, repos.companies)
        auth_svc = AuthService(repos.admins, activity_svc)
        company_svc = CompanyService(repos.companies, activity_svc)
        truck_svc = TruckService(
            repos.trucks, repos.companies, repos.installations, repos.shipments, activity_svc
        )
        driver_svc = DriverService(repos.drivers, repos.companies, repos.shipments, activity_svc)
        stock_svc = StockService(repos.stock, repos.installations, repos.alerts, activity_svc)
        installation_svc = InstallationService(
            repos.installations, repos.stock, repos.trucks, repos.companies, activity_svc
        )
        alert_svc = AlertService(repos.alerts, repos.companies, activity_svc)
        shipment_svc = ShipmentService(
            repos.shipments, repos.companies, repos.trucks, repos.drivers, activity_svc
        )
        live_svc = LiveTrackingService(repos.shipments, repos.installations, repos.telemetry)
        stats_svc = ActivityStatsService(repos.companies, repos.telemetry)
        cleanup_svc = CleanupService(repos.trucks, repos.drivers, repos.admins, activity_svc)
        return cls(
            repos=repos,
            activity=activity_svc,
            auth=auth_svc,
            companies=company_svc,
            trucks=truck_svc,
            drivers=driver_svc,
            stock=stock_svc,
            installations=installation_svc,
            alerts=alert_svc,
            shipments=shipment_svc,
            live=live_svc,
            activity_stats=stats_svc,
            cleanup=cleanup_svc,
        )

    @classmethod
    def in_memory(cls, store: InMemoryStore | None = None) -> "ServiceContainer":
        """Build a fully wired ServiceContainer backed by InMemory*Repository."""
        backing = store if store is not None else InMemoryStore()
        repos = RepositoryBundle(
            admins=InMemoryAdminRepository(backing),
            activity=InMemoryActivityRepository(backing),
            companies=InMemoryCompanyRepository(backing),
            trucks=InMemoryTruckRepository(backing),
            drivers=InMemoryDriverRepository(backing),
            stock=InMemoryStockRepository(backing),
            installations=InMemoryInstallationRepository(backing),
            alerts=InMemoryAlertRepository(backing),
            shipments=InMemoryShipmentRepository(backing),
            telemetry=InMemoryTelemetryRepository(backing),
        )
        return cls.from_repos(repos)

    @classmethod
    def postgres(cls, session: Session) -> "ServiceContainer":
        """Build a fully wired ServiceContainer backed by Postgres*Repository."""
        repos = RepositoryBundle(
            admins=PostgresAdminRepository(session),
            activity=PostgresActivityRepository(session),
            companies=PostgresCompanyRepository(session),
            trucks=PostgresTruckRepository(session),
            drivers=PostgresDriverRepository(session),
            stock=PostgresStockRepository(session),
            installations=PostgresInstallationRepository(session),
            alerts=PostgresAlertRepository(session),
            shipments=PostgresShipmentRepository(session),
            telemetry=PostgresTelemetryRepository(session),
        )
        return cls.from_repos(repos)


_DEFAULT_INMEMORY_STORE = InMemoryStore()


def get_default_inmemory_store() -> InMemoryStore:
    """Return the process-wide default InMemoryStore (resettable in tests)."""
    return _DEFAULT_INMEMORY_STORE
