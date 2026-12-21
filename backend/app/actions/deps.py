"""FastAPI dependency giving each request its own ``ServiceContainer`` (dependency injection).

Routes ask for ``services: Annotated[ServiceContainer, Depends(get_services)]`` and call
``services.trucks.create_truck(...)``; they never see a database session. Tests swap the
backend with ``app.dependency_overrides[get_services]``.
"""

from collections.abc import Iterator

from app.services.container import ServiceContainer, open_services


def get_services() -> Iterator[ServiceContainer]:
    """Yield the request's services on the backend chosen by ``REPO_BACKEND``."""
    with open_services() as services:
        yield services
