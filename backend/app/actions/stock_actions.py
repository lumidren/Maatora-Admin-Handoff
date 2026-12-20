"""Device stock, purchases, installations, and company alerts HTTP endpoints (P007, P009, P014)."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, Path, Query, Request, UploadFile
from fastapi.responses import FileResponse

from app.actions.deps import ContainerDep, CurrentAdminDep, validate_search_query
from app.actions.file_upload import (
    build_pdf_file_response,
    delete_stored_file_quietly,
    reject_unexpected_form_fields,
    validate_and_stream_pdf,
)
from app.core.errors import NotFoundError
from app.schemas.alert_schemas import AlertAcknowledgeRequest, AlertResponse, AlertStatusFilter
from app.schemas.base import MAX_BIGINT, PaginatedResponse
from app.schemas.installation_schemas import (
    DeviceInstallRequest,
    DeviceRemoveRequest,
    InstallationRecord,
    InstallationResponse,
)
from app.schemas.stock_schemas import (
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceUpdate,
    MarkFaultRequest,
    PurchaseCreate,
    PurchaseResponse,
    PurchaseUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["stock-devices-alerts"])
_PURCHASE_FORM_KEYS = frozenset(
    {
        "purchased_on",
        "model",
        "quantity",
        "bought_by",
        "received_by",
        "supplier",
        "total_cost",
        "receipt",
    }
)


# ---- Purchases (P009) ----


@router.post("/purchases", response_model=PurchaseResponse, status_code=201)
async def create_purchase(
    request: Request,
    current: CurrentAdminDep,
    container: ContainerDep,
    purchased_on: Annotated[date, Form()],
    model: Annotated[str, Form()],
    quantity: Annotated[int, Form()],
    bought_by: Annotated[str, Form()],
    received_by: Annotated[str, Form()],
    supplier: Annotated[str | None, Form()] = None,
    total_cost: Annotated[str | None, Form()] = None,
    receipt: Annotated[UploadFile | None, File()] = None,
) -> PurchaseResponse:
    form = await request.form()
    reject_unexpected_form_fields(form.keys(), allowed_keys=_PURCHASE_FORM_KEYS)
    normalized_supplier = None if supplier is None or supplier.strip() == "" else supplier
    normalized_cost = None if total_cost is None or total_cost.strip() == "" else total_cost
    payload = PurchaseCreate.model_validate(
        {
            "purchased_on": purchased_on,
            "model": model,
            "quantity": quantity,
            "bought_by": bought_by,
            "received_by": received_by,
            "supplier": normalized_supplier,
            "total_cost": normalized_cost,
        }
    )
    receipt_file_id: UUID | None = None
    uploaded_path = None
    registered_file = False
    has_receipt = receipt is not None and bool((receipt.filename or "").strip())
    if has_receipt and receipt is not None:
        uploaded = await validate_and_stream_pdf(receipt)
        uploaded_path = uploaded.disk_path
        receipt_file_id = uploaded.file_id
    try:
        if receipt_file_id is not None and has_receipt and receipt is not None:
            container.companies.register_stored_file(
                file_id=receipt_file_id,
                original_name=uploaded.original_name,
                content_type=uploaded.content_type,
                size_bytes=uploaded.size_bytes,
                admin_id=current.admin.id,
            )
            registered_file = True
        return container.stock.create_purchase(
            payload=payload,
            receipt_file_id=receipt_file_id,
            admin_id=current.admin.id,
        )
    except Exception:
        if registered_file and receipt_file_id is not None:
            container.companies.delete_stored_file(receipt_file_id)
        if uploaded_path is not None:
            delete_stored_file_quietly(uploaded_path)
        raise


@router.get("/purchases", response_model=PaginatedResponse[PurchaseResponse])
def list_purchases(
    _current: CurrentAdminDep,
    container: ContainerDep,
    search: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[PurchaseResponse]:
    return container.stock.list_purchases(
        search=validate_search_query(search), page=page, page_size=page_size
    )


@router.patch("/purchases/{purchase_id}", response_model=PurchaseResponse)
def update_purchase(
    payload: PurchaseUpdate,
    current: CurrentAdminDep,
    container: ContainerDep,
    purchase_id: int = Path(ge=1, le=MAX_BIGINT),
) -> PurchaseResponse:
    return container.stock.update_purchase(
        purchase_id=purchase_id, payload=payload, admin_id=current.admin.id
    )


@router.get("/purchases/{purchase_id}/receipt")
def download_purchase_receipt(
    _current: CurrentAdminDep,
    container: ContainerDep,
    purchase_id: int = Path(ge=1, le=MAX_BIGINT),
) -> FileResponse:
    purchase = container.stock.get_purchase(purchase_id)
    if purchase.receipt_file_id is None or purchase.receipt_original_name is None:
        raise NotFoundError("Purchase has no receipt PDF")
    return build_pdf_file_response(
        file_id=purchase.receipt_file_id,
        original_name=purchase.receipt_original_name,
        fallback_filename="receipt.pdf",
    )


# ---- Devices (P009) ----


@router.post("/devices", response_model=DeviceResponse, status_code=201)
def create_device(
    payload: DeviceCreate,
    current: CurrentAdminDep,
    container: ContainerDep,
) -> DeviceResponse:
    return container.stock.create_device(payload=payload, admin_id=current.admin.id)


@router.get("/devices", response_model=PaginatedResponse[DeviceResponse])
def list_devices(
    _current: CurrentAdminDep,
    container: ContainerDep,
    status: Annotated[DeviceStatus | None, Query()] = None,
    include_archived: Annotated[bool, Query()] = False,
    search: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[DeviceResponse]:
    return container.stock.list_devices(
        status=status,
        include_archived=include_archived,
        search=validate_search_query(search),
        page=page,
        page_size=page_size,
    )


@router.patch("/devices/{device_id}", response_model=DeviceResponse)
def update_device(
    payload: DeviceUpdate,
    current: CurrentAdminDep,
    container: ContainerDep,
    device_id: int = Path(ge=1, le=MAX_BIGINT),
) -> DeviceResponse:
    return container.stock.update_device(
        device_id=device_id, payload=payload, admin_id=current.admin.id
    )


@router.post("/devices/{device_id}/mark-fault", response_model=DeviceResponse)
def mark_device_fault(
    payload: MarkFaultRequest,
    current: CurrentAdminDep,
    container: ContainerDep,
    device_id: int = Path(ge=1, le=MAX_BIGINT),
) -> DeviceResponse:
    return container.stock.mark_fault(
        device_id=device_id, payload=payload, admin_id=current.admin.id
    )


@router.post("/devices/{device_id}/mark-repaired", response_model=DeviceResponse)
def mark_device_repaired(
    current: CurrentAdminDep,
    container: ContainerDep,
    device_id: int = Path(ge=1, le=MAX_BIGINT),
) -> DeviceResponse:
    return container.stock.mark_repaired(device_id=device_id, admin_id=current.admin.id)


@router.post("/devices/{device_id}/archive", response_model=DeviceResponse)
def archive_device(
    current: CurrentAdminDep,
    container: ContainerDep,
    device_id: int = Path(ge=1, le=MAX_BIGINT),
) -> DeviceResponse:
    return container.stock.archive_device(device_id=device_id, admin_id=current.admin.id)


# ---- Installations (P007) ----


@router.post("/devices/{device_id}/install", response_model=InstallationRecord, status_code=201)
def install_device(
    payload: DeviceInstallRequest,
    current: CurrentAdminDep,
    container: ContainerDep,
    device_id: int = Path(ge=1, le=MAX_BIGINT),
) -> InstallationRecord:
    return container.installations.install_device(
        device_id=device_id, payload=payload, admin_id=current.admin.id
    )


@router.post("/devices/{device_id}/remove", response_model=InstallationRecord)
def remove_device(
    payload: DeviceRemoveRequest,
    current: CurrentAdminDep,
    container: ContainerDep,
    device_id: int = Path(ge=1, le=MAX_BIGINT),
) -> InstallationRecord:
    return container.installations.remove_device(
        device_id=device_id, payload=payload, admin_id=current.admin.id
    )


@router.get(
    "/companies/{company_id}/devices", response_model=PaginatedResponse[InstallationResponse]
)
def list_company_devices(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    active_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[InstallationResponse]:
    return container.installations.list_company_installations(
        company_id=company_id,
        active_only=active_only,
        page=page,
        page_size=page_size,
    )


# ---- Alerts (P014) ----


@router.get("/companies/{company_id}/alerts", response_model=PaginatedResponse[AlertResponse])
def list_company_alerts(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    status: Annotated[AlertStatusFilter, Query()] = "open",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[AlertResponse]:
    return container.alerts.list_company_alerts(
        company_id=company_id,
        status=status,
        page=page,
        page_size=page_size,
    )


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertResponse)
def acknowledge_alert(
    current: CurrentAdminDep,
    container: ContainerDep,
    alert_id: int = Path(ge=1, le=MAX_BIGINT),
    payload: AlertAcknowledgeRequest | None = None,
) -> AlertResponse:
    return container.alerts.acknowledge_alert(
        alert_id=alert_id,
        admin_id=current.admin.id,
        company_id=payload.company_id if payload else None,
    )
