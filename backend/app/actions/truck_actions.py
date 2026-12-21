"""Layer-2 HTTP routes for per-company trucks (P005)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.actions.auth_actions import require_admin
from app.actions.deps import get_services
from app.schemas.auth_schemas import VerifiedSession
from app.schemas.base import MAX_BIGINT, PaginatedResponse
from app.schemas.truck_schemas import TruckCreate, TruckResponse, TruckUpdate
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1/companies/{company_id}/trucks", tags=["trucks"])


@router.get("", response_model=PaginatedResponse[TruckResponse])
def list_company_trucks(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    search: Annotated[str | None, Query(max_length=100, pattern=r"^[^\x00]*$")] = None,
    show_archived: Annotated[bool, Query()] = False,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[TruckResponse]:
    """List one company's trucks with normalised plate search and archived toggle."""
    return services.trucks.list_trucks(
        company_id=company_id,
        search=search,
        show_archived=show_archived,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=TruckResponse, status_code=status.HTTP_201_CREATED)
def create_company_truck(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: TruckCreate,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> TruckResponse:
    """Create a truck under ``company_id``."""
    return services.trucks.create_truck(
        company_id=company_id,
        payload=payload,
        admin_id=session_info.admin.id,
    )


@router.patch("/{truck_id}", response_model=TruckResponse)
def update_company_truck(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    truck_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: TruckUpdate,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> TruckResponse:
    """Update an active truck with optimistic ``version`` locking."""
    return services.trucks.update_truck(
        company_id=company_id,
        truck_id=truck_id,
        payload=payload,
        admin_id=session_info.admin.id,
    )


@router.delete("/{truck_id}", response_model=TruckResponse)
def archive_company_truck(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    truck_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    confirm: Annotated[bool, Query()] = False,
) -> TruckResponse:
    """Soft-delete (archive) a truck."""
    return services.trucks.archive_truck(
        company_id=company_id,
        truck_id=truck_id,
        admin_id=session_info.admin.id,
        confirm=confirm,
    )


@router.post("/{truck_id}/restore", response_model=TruckResponse)
def restore_company_truck(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    truck_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> TruckResponse:
    """Restore an archived truck."""
    return services.trucks.restore_truck(
        company_id=company_id,
        truck_id=truck_id,
        admin_id=session_info.admin.id,
    )
