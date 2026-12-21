"""Composition root: builds every repository and service and injects them (no globals).

Two ways to build the same ``ServiceContainer``:

- ``ServiceContainer.postgres(session)``: ``Postgres*Repository`` classes on one SQLAlchemy
  session, the real database (the default, ``REPO_BACKEND=postgres``).
- ``ServiceContainer.in_memory(store)``: ``InMemory*Repository`` classes on one
  ``InMemoryStore``, no PostgreSQL at all (unit tests, ``REPO_BACKEND=inmemory``).

Services only see the ``Protocol``s in ``app.repositories.protocols``, so they cannot tell
the two apart. This module is the one place in the services layer allowed to know about
``Session`` and ``InMemoryStore`` (``tests/unit/test_layers.py`` enforces that).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.database import get_session_factory
from app.core.settings import get_settings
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
from app.repositories.postgres import (
    PostgresActivityRepository,
    PostgresActivityStatsRepository,
    PostgresAdminRepository,
    PostgresAlertRepository,
    PostgresCleanupRepository,
    PostgresCompanyRepository,
    PostgresDriverRepository,
    PostgresInstallationRepository,
    PostgresShipmentRepository,
    PostgresStockRepository,
    PostgresSubscriptionRepository,
    PostgresTelemetryRepository,
    PostgresTruckRepository,
    PostgresUnitOfWork,
)
from app.repositories.protocols import (
    ActivityRepository,
    ActivityStatsRepository,
    AdminRepository,
    AlertRepository,
    CleanupRepository,
    CompanyRepository,
    DriverRepository,
    InstallationRepository,
    ShipmentRepository,
    StockRepository,
    SubscriptionRepository,
    TelemetryRepository,
    TruckRepository,
    UnitOfWork,
)
from app.schemas.activity_schemas import CleanupSummary
from app.services.activity_service import ActivityService
from app.services.activity_stats_service import ActivityStatsService
from app.services.alert_service import AlertService
from app.services.auth_service import AuthService
from app.services.cleanup_service import (
    ArchiveCleanupHandler,
    CleanupService,
    PruningHandler,
)
from app.services.company_service import CompanyService
from app.services.driver_service import DriverService
from app.services.installation_service import InstallationService
from app.services.live_service import LiveService
from app.services.shipment_service import ShipmentService
from app.services.stock_service import StockService
from app.services.truck_service import TruckService


@dataclass(frozen=True, slots=True)
class Repositories:
    """One unit of work plus the 13 repositories that share it."""

    uow: UnitOfWork
    admins: AdminRepository
    activity_log: ActivityRepository
    activity_stats: ActivityStatsRepository
    alerts: AlertRepository
    cleanup: CleanupRepository
    companies: CompanyRepository
    drivers: DriverRepository
    installations: InstallationRepository
    shipments: ShipmentRepository
    stock: StockRepository
    subscriptions: SubscriptionRepository
    telemetry: TelemetryRepository
    trucks: TruckRepository

    @classmethod
    def postgres(cls, session: Session) -> "Repositories":
        """Every repository on one SQLAlchemy session (one transaction)."""
        return cls(
            uow=PostgresUnitOfWork(session),
            admins=PostgresAdminRepository(session),
            activity_log=PostgresActivityRepository(session),
            activity_stats=PostgresActivityStatsRepository(session),
            alerts=PostgresAlertRepository(session),
            cleanup=PostgresCleanupRepository(session),
            companies=PostgresCompanyRepository(session),
            drivers=PostgresDriverRepository(session),
            installations=PostgresInstallationRepository(session),
            shipments=PostgresShipmentRepository(session),
            stock=PostgresStockRepository(session),
            subscriptions=PostgresSubscriptionRepository(session),
            telemetry=PostgresTelemetryRepository(session),
            trucks=PostgresTruckRepository(session),
        )

    @classmethod
    def in_memory(cls, store: InMemoryStore) -> "Repositories":
        """Every repository on one ``InMemoryStore`` (no database)."""
        return cls(
            uow=InMemoryUnitOfWork(store),
            admins=InMemoryAdminRepository(store),
            activity_log=InMemoryActivityRepository(store),
            activity_stats=InMemoryActivityStatsRepository(store),
            alerts=InMemoryAlertRepository(store),
            cleanup=InMemoryCleanupRepository(store),
            companies=InMemoryCompanyRepository(store),
            drivers=InMemoryDriverRepository(store),
            installations=InMemoryInstallationRepository(store),
            shipments=InMemoryShipmentRepository(store),
            stock=InMemoryStockRepository(store),
            subscriptions=InMemorySubscriptionRepository(store),
            telemetry=InMemoryTelemetryRepository(store),
            trucks=InMemoryTruckRepository(store),
        )


def default_archive_handlers(repos: Repositories) -> dict[str, ArchiveCleanupHandler]:
    """90-day hard deletes run by the daily cleanup, in this order."""
    return {
        "trucks": repos.trucks.purge_archived_trucks,
        "drivers": repos.drivers.purge_archived_drivers,
    }


def default_pruning_handlers(repos: Repositories) -> dict[str, PruningHandler]:
    """Housekeeping prunes run by the daily cleanup, in this order."""
    return {
        "sign_in_attempts": repos.admins.prune_stale_sign_in_attempts,
        "live_view_visits": repos.telemetry.prune_stale_visits,
    }


@dataclass(frozen=True, slots=True)
class ServiceContainer:
    """Every service, wired to one set of repositories (one request or one CLI command)."""

    repositories: Repositories
    activity: ActivityService
    activity_stats: ActivityStatsService
    alerts: AlertService
    auth: AuthService
    cleanup: CleanupService
    companies: CompanyService
    drivers: DriverService
    installations: InstallationService
    live: LiveService
    shipments: ShipmentService
    stock: StockService
    trucks: TruckService

    @classmethod
    def from_repositories(cls, repos: Repositories) -> "ServiceContainer":
        """Inject the repositories into every service."""
        uow = repos.uow
        activity = ActivityService(activity_log=repos.activity_log)
        return cls(
            repositories=repos,
            activity=activity,
            activity_stats=ActivityStatsService(
                activity_stats=repos.activity_stats, companies=repos.companies
            ),
            alerts=AlertService(
                uow=uow, alerts=repos.alerts, companies=repos.companies, activity=activity
            ),
            auth=AuthService(
                uow=uow,
                admins=repos.admins,
                activity=activity,
                logout_hooks=(repos.telemetry.delete_visits_for_session,),
            ),
            cleanup=CleanupService(
                uow=uow,
                cleanup=repos.cleanup,
                activity=activity,
                archive_handlers=default_archive_handlers(repos),
                pruning_handlers=default_pruning_handlers(repos),
            ),
            companies=CompanyService(
                uow=uow,
                companies=repos.companies,
                subscriptions=repos.subscriptions,
                activity=activity,
            ),
            drivers=DriverService(
                uow=uow,
                companies=repos.companies,
                drivers=repos.drivers,
                shipments=repos.shipments,
                activity=activity,
            ),
            installations=InstallationService(
                uow=uow,
                companies=repos.companies,
                installations=repos.installations,
                stock=repos.stock,
                subscriptions=repos.subscriptions,
                trucks=repos.trucks,
                activity=activity,
            ),
            live=LiveService(
                uow=uow,
                telemetry=repos.telemetry,
                shipments=repos.shipments,
                activity=activity,
            ),
            shipments=ShipmentService(
                uow=uow,
                companies=repos.companies,
                drivers=repos.drivers,
                shipments=repos.shipments,
                trucks=repos.trucks,
                activity=activity,
            ),
            stock=StockService(
                uow=uow,
                alerts=repos.alerts,
                companies=repos.companies,
                installations=repos.installations,
                stock=repos.stock,
                subscriptions=repos.subscriptions,
                activity=activity,
            ),
            trucks=TruckService(
                uow=uow,
                companies=repos.companies,
                installations=repos.installations,
                shipments=repos.shipments,
                trucks=repos.trucks,
                activity=activity,
            ),
        )

    @classmethod
    def postgres(cls, session: Session) -> "ServiceContainer":
        """Services on the real PostgreSQL database through ``session``."""
        return cls.from_repositories(Repositories.postgres(session))

    @classmethod
    def in_memory(cls, store: InMemoryStore | None = None) -> "ServiceContainer":
        """Services on an in-memory store (a fresh one unless ``store`` is given)."""
        return cls.from_repositories(
            Repositories.in_memory(store if store is not None else InMemoryStore())
        )


@contextmanager
def open_services() -> Iterator[ServiceContainer]:
    """One request's or command's services on the backend chosen by ``REPO_BACKEND``.

    ``postgres``: a new session, closed afterwards. ``inmemory``: the process-wide store,
    locked for the whole scope so one request's rollback never undoes another's writes.
    """
    if get_settings().repo_backend == "inmemory":
        store = default_store()
        with store.lock:
            yield ServiceContainer.in_memory(store)
        return
    session = get_session_factory()()
    try:
        yield ServiceContainer.postgres(session)
    finally:
        session.close()


def run_cleanup_once(*, now: datetime | None = None) -> CleanupSummary:
    """Run the daily cleanup in its own unit of work (used by the scheduler and the CLI)."""
    with open_services() as services:
        return services.cleanup.run_cleanup_and_commit(now=now)
