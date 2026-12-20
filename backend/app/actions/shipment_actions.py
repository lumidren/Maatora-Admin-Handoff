"""Shipments, live tracking, and 7-day company activity HTTP endpoints (P008, P010, P011)."""

from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.actions.deps import (
    ContainerDep,
    CurrentAdminDep,
    CurrentAdminNoRefreshDep,
    validate_search_query,
)
from app.schemas.activity_stats_schemas import ActivityStatsResponse
from app.schemas.base import MAX_BIGINT, PaginatedResponse
from app.schemas.live_schemas import LiveReadingResponse
from app.schemas.shipment_schemas import (
    ShipmentCreate,
    ShipmentResponse,
    ShipmentStatusFilter,
    ShipmentTransitionRequest,
    ShipmentUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["shipments-live-activity"])


@router.post("/shipments", response_model=ShipmentResponse, status_code=201)
def create_shipment(
    payload: ShipmentCreate,
    current: CurrentAdminDep,
    container: ContainerDep,
) -> ShipmentResponse:
    return container.shipments.create_shipment(payload=payload, admin_id=current.admin.id)


@router.get("/shipments", response_model=PaginatedResponse[ShipmentResponse])
def list_shipments(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: Annotated[int | None, Query(ge=1, le=MAX_BIGINT)] = None,
    status: Annotated[ShipmentStatusFilter, Query()] = "all",
    search: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[ShipmentResponse]:
    return container.shipments.list_shipments(
        company_id=company_id,
        status=status,
        search=validate_search_query(search),
        page=page,
        page_size=page_size,
    )


@router.get("/shipments/{shipment_id}", response_model=ShipmentResponse)
def get_shipment(
    _current: CurrentAdminDep,
    container: ContainerDep,
    shipment_id: int = Path(ge=1, le=MAX_BIGINT),
) -> ShipmentResponse:
    return container.shipments.get_shipment(shipment_id)


@router.patch("/shipments/{shipment_id}", response_model=ShipmentResponse)
def update_shipment(
    payload: ShipmentUpdate,
    current: CurrentAdminDep,
    container: ContainerDep,
    shipment_id: int = Path(ge=1, le=MAX_BIGINT),
) -> ShipmentResponse:
    return container.shipments.update_shipment(
        shipment_id=shipment_id, payload=payload, admin_id=current.admin.id
    )


@router.post("/shipments/{shipment_id}/transition", response_model=ShipmentResponse)
def transition_shipment(
    payload: ShipmentTransitionRequest,
    current: CurrentAdminDep,
    container: ContainerDep,
    shipment_id: int = Path(ge=1, le=MAX_BIGINT),
) -> ShipmentResponse:
    return container.shipments.transition_shipment(
        shipment_id=shipment_id, payload=payload, admin_id=current.admin.id
    )


@router.get("/shipments/{shipment_id}/live", response_model=LiveReadingResponse)
def get_shipment_live(
    _current: CurrentAdminNoRefreshDep,
    container: ContainerDep,
    shipment_id: int = Path(ge=1, le=MAX_BIGINT),
) -> LiveReadingResponse:
    return container.live.get_shipment_live(shipment_id=shipment_id)


@router.get("/companies/{company_id}/activity", response_model=ActivityStatsResponse)
def get_company_activity(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
) -> ActivityStatsResponse:
    return container.activity_stats.get_company_7day_stats(company_id=company_id)
