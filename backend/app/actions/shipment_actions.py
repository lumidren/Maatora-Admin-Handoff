"""Layer-2 HTTP routes for shipments (create, edit, list, Draft <-> Planned transition)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.actions.auth_actions import require_admin
from app.actions.deps import get_services
from app.schemas.auth_schemas import VerifiedSession
from app.schemas.base import PaginatedResponse
from app.schemas.shipment_schemas import (
    ShipmentCreate,
    ShipmentResponse,
    ShipmentStatusFilter,
    ShipmentTransitionRequest,
    ShipmentUpdate,
)
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1", tags=["shipments"])

_MAX_BIGINT = 9_223_372_036_854_775_807


@router.get("/shipments", response_model=PaginatedResponse[ShipmentResponse])
def list_all_shipments(
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    status_filter: Annotated[ShipmentStatusFilter, Query(alias="status")] = "all",
    search: Annotated[str | None, Query(max_length=100, pattern=r"^[^\x00]*$")] = None,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[ShipmentResponse]:
    """List all shipments (including unassigned Drafts) newest-first."""
    return services.shipments.list_shipments(
        company_id=None,
        status=status_filter,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/companies/{company_id}/shipments",
    response_model=PaginatedResponse[ShipmentResponse],
)
def list_company_shipments(
    company_id: Annotated[int, Path(ge=1, le=_MAX_BIGINT)],
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    status_filter: Annotated[ShipmentStatusFilter, Query(alias="status")] = "all",
    search: Annotated[str | None, Query(max_length=100, pattern=r"^[^\x00]*$")] = None,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[ShipmentResponse]:
    """List one company's shipments newest-first."""
    return services.shipments.list_shipments(
        company_id=company_id,
        status=status_filter,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.post("/shipments", response_model=ShipmentResponse, status_code=status.HTTP_201_CREATED)
def create_shipment(
    payload: ShipmentCreate,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> ShipmentResponse:
    """Create a Draft or Planned shipment."""
    return services.shipments.create_shipment(
        payload=payload,
        admin_id=session_info.admin.id,
    )


@router.get("/shipments/{shipment_id}", response_model=ShipmentResponse)
def get_shipment(
    shipment_id: Annotated[int, Path(ge=1, le=_MAX_BIGINT)],
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> ShipmentResponse:
    """Fetch one shipment with company, truck, driver, and installed device info."""
    return services.shipments.get_shipment(shipment_id=shipment_id)


@router.patch("/shipments/{shipment_id}", response_model=ShipmentResponse)
def update_shipment(
    shipment_id: Annotated[int, Path(ge=1, le=_MAX_BIGINT)],
    payload: ShipmentUpdate,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> ShipmentResponse:
    """Edit a Draft/Planned shipment or swap truck/driver on an In Progress shipment."""
    return services.shipments.update_shipment(
        shipment_id=shipment_id,
        payload=payload,
        admin_id=session_info.admin.id,
    )


@router.post("/shipments/{shipment_id}/transition", response_model=ShipmentResponse)
def transition_shipment(
    shipment_id: Annotated[int, Path(ge=1, le=_MAX_BIGINT)],
    payload: ShipmentTransitionRequest,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> ShipmentResponse:
    """Transition a shipment's status along allowed P008 rule 5 moves."""
    return services.shipments.transition_shipment(
        shipment_id=shipment_id,
        payload=payload,
        admin_id=session_info.admin.id,
    )
