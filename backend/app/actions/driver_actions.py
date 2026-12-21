"""Layer-2 HTTP routes for per-company drivers (P006)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.actions.auth_actions import require_admin
from app.actions.deps import get_services
from app.schemas.auth_schemas import VerifiedSession
from app.schemas.base import MAX_BIGINT, PaginatedResponse
from app.schemas.driver_schemas import DriverCreate, DriverResponse, DriverUpdate
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1/companies/{company_id}/drivers", tags=["drivers"])


@router.get("", response_model=PaginatedResponse[DriverResponse])
def list_company_drivers(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    search: Annotated[str | None, Query(max_length=100, pattern=r"^[^\x00]*$")] = None,
    show_archived: Annotated[bool, Query()] = False,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[DriverResponse]:
    """List one company's drivers ordered A-Z with name/phone search and archived toggle."""
    return services.drivers.list_drivers(
        company_id=company_id,
        search=search,
        show_archived=show_archived,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=DriverResponse, status_code=status.HTTP_201_CREATED)
def create_company_driver(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: DriverCreate,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DriverResponse:
    """Create a driver under ``company_id``."""
    return services.drivers.create_driver(
        company_id=company_id,
        payload=payload,
        admin_id=session_info.admin.id,
    )


@router.patch("/{driver_id}", response_model=DriverResponse)
def update_company_driver(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    driver_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: DriverUpdate,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DriverResponse:
    """Update an active driver with optimistic ``version`` locking."""
    return services.drivers.update_driver(
        company_id=company_id,
        driver_id=driver_id,
        payload=payload,
        admin_id=session_info.admin.id,
    )


@router.delete("/{driver_id}", response_model=DriverResponse)
def archive_company_driver(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    driver_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    confirm: Annotated[bool, Query()] = False,
) -> DriverResponse:
    """Soft-delete (archive) a driver."""
    return services.drivers.archive_driver(
        company_id=company_id,
        driver_id=driver_id,
        admin_id=session_info.admin.id,
        confirm=confirm,
    )


@router.post("/{driver_id}/restore", response_model=DriverResponse)
def restore_company_driver(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    driver_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DriverResponse:
    """Restore an archived driver."""
    return services.drivers.restore_driver(
        company_id=company_id,
        driver_id=driver_id,
        admin_id=session_info.admin.id,
    )
