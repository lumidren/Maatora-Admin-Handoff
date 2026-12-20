"""Company trucks and drivers HTTP endpoints (P005, P006)."""

from fastapi import APIRouter, Path, Query

from app.actions.deps import ContainerDep, CurrentAdminDep, validate_search_query
from app.schemas.base import MAX_BIGINT, MAX_INT32, PaginatedResponse
from app.schemas.driver_schemas import DriverCreate, DriverResponse, DriverUpdate
from app.schemas.truck_schemas import TruckCreate, TruckResponse, TruckUpdate

router = APIRouter(prefix="/api/v1/companies/{company_id}", tags=["fleet"])


# ---- Trucks (P005) ----


@router.post("/trucks", response_model=TruckResponse, status_code=201)
def create_truck(
    payload: TruckCreate,
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
) -> TruckResponse:
    return container.trucks.create_truck(
        company_id=company_id, payload=payload, admin_id=current.admin.id
    )


@router.get("/trucks", response_model=PaginatedResponse[TruckResponse])
def list_trucks(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    search: str | None = Query(default=None, max_length=100),
    include_archived: bool = Query(default=False),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[TruckResponse]:
    return container.trucks.list_trucks(
        company_id=company_id,
        search=validate_search_query(search),
        include_archived=include_archived,
        page=page,
        page_size=page_size,
    )


@router.patch("/trucks/{truck_id}", response_model=TruckResponse)
def update_truck(
    payload: TruckUpdate,
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    truck_id: int = Path(ge=1, le=MAX_BIGINT),
) -> TruckResponse:
    return container.trucks.update_truck(
        company_id=company_id,
        truck_id=truck_id,
        payload=payload,
        admin_id=current.admin.id,
    )


@router.delete("/trucks/{truck_id}", response_model=TruckResponse)
def archive_truck(
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    truck_id: int = Path(ge=1, le=MAX_BIGINT),
    version: int = Query(ge=1, le=MAX_INT32),
    confirm: bool = Query(default=False),
) -> TruckResponse:
    return container.trucks.archive_truck(
        company_id=company_id,
        truck_id=truck_id,
        version=version,
        confirm=confirm,
        admin_id=current.admin.id,
    )


@router.post("/trucks/{truck_id}/restore", response_model=TruckResponse)
def restore_truck(
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    truck_id: int = Path(ge=1, le=MAX_BIGINT),
    version: int = Query(ge=1, le=MAX_INT32),
) -> TruckResponse:
    return container.trucks.restore_truck(
        company_id=company_id,
        truck_id=truck_id,
        version=version,
        admin_id=current.admin.id,
    )


# ---- Drivers (P006) ----


@router.post("/drivers", response_model=DriverResponse, status_code=201)
def create_driver(
    payload: DriverCreate,
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
) -> DriverResponse:
    return container.drivers.create_driver(
        company_id=company_id, payload=payload, admin_id=current.admin.id
    )


@router.get("/drivers", response_model=PaginatedResponse[DriverResponse])
def list_drivers(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    search: str | None = Query(default=None, max_length=100),
    include_archived: bool = Query(default=False),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[DriverResponse]:
    return container.drivers.list_drivers(
        company_id=company_id,
        search=validate_search_query(search),
        include_archived=include_archived,
        page=page,
        page_size=page_size,
    )


@router.patch("/drivers/{driver_id}", response_model=DriverResponse)
def update_driver(
    payload: DriverUpdate,
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    driver_id: int = Path(ge=1, le=MAX_BIGINT),
) -> DriverResponse:
    return container.drivers.update_driver(
        company_id=company_id,
        driver_id=driver_id,
        payload=payload,
        admin_id=current.admin.id,
    )


@router.delete("/drivers/{driver_id}", response_model=DriverResponse)
def archive_driver(
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    driver_id: int = Path(ge=1, le=MAX_BIGINT),
    version: int = Query(ge=1, le=MAX_INT32),
    confirm: bool = Query(default=False),
) -> DriverResponse:
    return container.drivers.archive_driver(
        company_id=company_id,
        driver_id=driver_id,
        version=version,
        confirm=confirm,
        admin_id=current.admin.id,
    )


@router.post("/drivers/{driver_id}/restore", response_model=DriverResponse)
def restore_driver(
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    driver_id: int = Path(ge=1, le=MAX_BIGINT),
    version: int = Query(ge=1, le=MAX_INT32),
) -> DriverResponse:
    return container.drivers.restore_driver(
        company_id=company_id,
        driver_id=driver_id,
        version=version,
        admin_id=current.admin.id,
    )
