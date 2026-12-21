"""Layer-2 HTTP routes for hardware purchases (with receipt PDFs) and device stock."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.actions.auth_actions import apply_verified_session_cookie, require_admin
from app.actions.deps import get_services
from app.actions.file_upload import (
    ValidatedPdfUpload,
    build_pdf_file_response,
    delete_stored_file_quietly,
    reject_unexpected_form_fields,
    validate_and_stream_pdf,
)
from app.core.errors import ValidationFailedError
from app.schemas.auth_schemas import VerifiedSession
from app.schemas.base import MAX_BIGINT, MAX_INT32, PaginatedResponse
from app.schemas.stock_schemas import (
    DeviceCreate,
    DeviceResponse,
    DeviceUpdate,
    MarkFaultRequest,
    PurchaseCreate,
    PurchaseResponse,
    PurchaseUpdate,
)
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1", tags=["stock"])

_ALLOWED_PURCHASE_CREATE_FIELDS: frozenset[str] = frozenset(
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
_ALLOWED_PURCHASE_UPDATE_FIELDS: frozenset[str] = _ALLOWED_PURCHASE_CREATE_FIELDS | {"version"}

_PURCHASE_CREATE_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["purchased_on", "model", "quantity", "bought_by", "received_by"],
                    "properties": {
                        "purchased_on": {"type": "string", "format": "date"},
                        "model": {"type": "string", "minLength": 1, "maxLength": 100},
                        "quantity": {"type": "integer", "minimum": 1, "maximum": MAX_INT32},
                        "bought_by": {"type": "string", "minLength": 1, "maxLength": 100},
                        "received_by": {"type": "string", "minLength": 1, "maxLength": 100},
                        "supplier": {
                            "anyOf": [
                                {"type": "string", "minLength": 1, "maxLength": 100},
                                {"type": "null"},
                            ]
                        },
                        "total_cost": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                        "receipt": {
                            "anyOf": [{"type": "string", "format": "binary"}, {"type": "null"}]
                        },
                    },
                }
            }
        },
    }
}

_PURCHASE_UPDATE_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["version"],
                    "properties": {
                        "version": {"type": "integer", "minimum": 1, "maximum": MAX_INT32},
                        "purchased_on": {"type": "string", "format": "date"},
                        "model": {"type": "string", "minLength": 1, "maxLength": 100},
                        "quantity": {"type": "integer", "minimum": 1, "maximum": MAX_INT32},
                        "bought_by": {"type": "string", "minLength": 1, "maxLength": 100},
                        "received_by": {"type": "string", "minLength": 1, "maxLength": 100},
                        "supplier": {
                            "anyOf": [
                                {"type": "string", "minLength": 1, "maxLength": 100},
                                {"type": "null"},
                            ]
                        },
                        "total_cost": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                        "receipt": {
                            "anyOf": [{"type": "string", "format": "binary"}, {"type": "null"}]
                        },
                    },
                }
            }
        },
    }
}


def _coerce_optional_str(value: Any, *, field_name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, StarletteUploadFile):
        raise ValidationFailedError(
            "Validation failed",
            details=[
                {
                    "loc": ["body", field_name],
                    "msg": "Expected a text value, not a file upload",
                    "type": "string_type",
                }
            ],
        )
    if isinstance(value, str):
        return value if value.strip() != "" else None
    return str(value)


def _raise_pydantic_422(exc: ValidationError) -> None:
    sanitized = [
        {
            "loc": ["body", *err["loc"]],
            "msg": err["msg"],
            "type": err["type"],
        }
        for err in exc.errors()
    ]
    raise ValidationFailedError("Validation failed", details=sanitized) from exc


def _extract_optional_receipt(raw_receipt: Any) -> StarletteUploadFile | None:
    if raw_receipt is None:
        return None
    if isinstance(raw_receipt, str):
        if raw_receipt.strip() == "":
            return None
        raise ValidationFailedError(
            "Validation failed",
            details=[
                {
                    "loc": ["body", "receipt"],
                    "msg": "Receipt must be a PDF file upload",
                    "type": "value_error",
                }
            ],
        )
    if isinstance(raw_receipt, StarletteUploadFile):
        # Browsers submit an empty <input type="file"> as filename="" + application/octet-stream.
        if not (raw_receipt.filename or "").strip() and (raw_receipt.size or 0) == 0:
            return None
        return raw_receipt
    return None


@router.get("/purchases", response_model=PaginatedResponse[PurchaseResponse])
def list_purchases(
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
    search: Annotated[str | None, Query(max_length=100, pattern=r"^[^\x00]*$")] = None,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[PurchaseResponse]:
    """List hardware purchases newest-first."""
    return services.stock.list_purchases(search=search, page=page, page_size=page_size)


@router.post(
    "/purchases",
    response_model=PurchaseResponse,
    status_code=status.HTTP_201_CREATED,
    responses={422: {"description": "Validation Error"}},
    openapi_extra=_PURCHASE_CREATE_OPENAPI,
)
async def create_purchase(
    request: Request,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> PurchaseResponse:
    """Record a single-model purchase via multipart/form-data with optional receipt PDF."""
    # Close auth read transaction before streaming upload body so connection is not idle in tx.
    await run_in_threadpool(services.repositories.uow.rollback)
    form = await request.form()
    saved_pdf: ValidatedPdfUpload | None = None
    try:
        reject_unexpected_form_fields(form.keys(), allowed_keys=_ALLOWED_PURCHASE_CREATE_FIELDS)

        try:
            payload = PurchaseCreate.model_validate(
                {
                    "purchased_on": form.get("purchased_on"),
                    "model": form.get("model"),
                    "quantity": form.get("quantity"),
                    "bought_by": form.get("bought_by"),
                    "received_by": form.get("received_by"),
                    "supplier": _coerce_optional_str(form.get("supplier"), field_name="supplier"),
                    "total_cost": _coerce_optional_str(
                        form.get("total_cost"), field_name="total_cost"
                    ),
                }
            )
        except ValidationError as exc:
            _raise_pydantic_422(exc)
            raise AssertionError("unreachable") from exc

        receipt_upload = _extract_optional_receipt(form.get("receipt"))
        if receipt_upload is not None:
            saved_pdf = await validate_and_stream_pdf(receipt_upload)
    finally:
        await form.close()

    try:
        return await run_in_threadpool(
            services.stock.create_purchase,
            payload=payload,
            admin_id=verified.admin.id,
            receipt_file_id=saved_pdf.file_id if saved_pdf else None,
            receipt_original_name=saved_pdf.original_name if saved_pdf else None,
            receipt_content_type=saved_pdf.content_type if saved_pdf else None,
            receipt_size_bytes=saved_pdf.size_bytes if saved_pdf else None,
        )
    except Exception:
        if saved_pdf is not None:
            await run_in_threadpool(delete_stored_file_quietly, saved_pdf.disk_path)
        raise


@router.get("/purchases/{purchase_id}", response_model=PurchaseResponse)
def get_purchase(
    purchase_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> PurchaseResponse:
    """Return one hardware purchase."""
    return services.stock.get_purchase(purchase_id=purchase_id)


@router.patch(
    "/purchases/{purchase_id}",
    response_model=PurchaseResponse,
    openapi_extra=_PURCHASE_UPDATE_OPENAPI,
)
async def update_purchase(
    purchase_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    request: Request,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> PurchaseResponse:
    """Edit a hardware purchase via multipart/form-data with optional replacement receipt PDF."""
    # Verify purchase exists before writing any replacement PDF to disk.
    await run_in_threadpool(services.stock.get_purchase, purchase_id=purchase_id)
    # Close read transaction before streaming upload body so connection is not idle in transaction.
    await run_in_threadpool(services.repositories.uow.rollback)

    form = await request.form()
    saved_pdf: ValidatedPdfUpload | None = None
    try:
        reject_unexpected_form_fields(form.keys(), allowed_keys=_ALLOWED_PURCHASE_UPDATE_FIELDS)

        raw_data: dict[str, Any] = {}
        for key in ("version", "purchased_on", "model", "quantity", "bought_by", "received_by"):
            if key in form:
                raw_data[key] = form.get(key)
        for opt_key in ("supplier", "total_cost"):
            if opt_key in form:
                raw_data[opt_key] = _coerce_optional_str(form.get(opt_key), field_name=opt_key)

        try:
            payload = PurchaseUpdate.model_validate(raw_data)
        except ValidationError as exc:
            _raise_pydantic_422(exc)
            raise AssertionError("unreachable") from exc

        receipt_upload = _extract_optional_receipt(form.get("receipt"))
        if receipt_upload is not None:
            saved_pdf = await validate_and_stream_pdf(receipt_upload)
    finally:
        await form.close()

    try:
        return await run_in_threadpool(
            services.stock.update_purchase,
            purchase_id=purchase_id,
            payload=payload,
            admin_id=verified.admin.id,
            new_receipt_file_id=saved_pdf.file_id if saved_pdf else None,
            new_receipt_original_name=saved_pdf.original_name if saved_pdf else None,
            new_receipt_content_type=saved_pdf.content_type if saved_pdf else None,
            new_receipt_size_bytes=saved_pdf.size_bytes if saved_pdf else None,
        )
    except Exception:
        if saved_pdf is not None:
            await run_in_threadpool(delete_stored_file_quietly, saved_pdf.disk_path)
        raise


@router.get("/purchases/{purchase_id}/receipt")
def get_purchase_receipt(
    purchase_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> FileResponse:
    """Stream a purchase's receipt PDF inline with hardened headers and cookie refresh."""
    stored = services.stock.get_purchase_receipt_meta(purchase_id=purchase_id)
    file_resp = build_pdf_file_response(
        file_id=stored.id,
        original_name=stored.original_name,
        fallback_filename="receipt.pdf",
    )
    apply_verified_session_cookie(file_resp, verified)
    return file_resp


@router.get("/devices", response_model=PaginatedResponse[DeviceResponse])
def list_devices(
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
    search: Annotated[str | None, Query(max_length=100, pattern=r"^[^\x00]*$")] = None,
    status_filter: Annotated[
        Literal["all", "in_stock", "installed", "fault", "archived"], Query(alias="status")
    ] = "all",
    show_archived: bool = False,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[DeviceResponse]:
    """List devices (All devices / Fault devices / Show archived)."""
    return services.stock.list_devices(
        search=search,
        status=status_filter,
        show_archived=show_archived,
        page=page,
        page_size=page_size,
    )


@router.post("/devices", response_model=DeviceResponse, status_code=status.HTTP_201_CREATED)
def register_device(
    payload: DeviceCreate,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DeviceResponse:
    """Register one physical device from a purchase batch."""
    return services.stock.register_device(payload=payload, admin_id=verified.admin.id)


@router.get("/devices/{device_id}", response_model=DeviceResponse)
def get_device(
    device_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DeviceResponse:
    """Return one device."""
    return services.stock.get_device(device_id=device_id)


@router.patch("/devices/{device_id}", response_model=DeviceResponse)
def update_device(
    device_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: DeviceUpdate,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DeviceResponse:
    """Edit device code or serial_number with optimistic version locking."""
    return services.stock.update_device(
        device_id=device_id,
        payload=payload,
        admin_id=verified.admin.id,
    )


@router.post("/devices/{device_id}/mark-fault", response_model=DeviceResponse)
def mark_fault(
    device_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: MarkFaultRequest,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DeviceResponse:
    """Mark a device Fault (with fault_on and required fault_note)."""
    return services.stock.mark_fault(
        device_id=device_id,
        payload=payload,
        admin_id=verified.admin.id,
    )


@router.post("/devices/{device_id}/mark-repaired", response_model=DeviceResponse)
def mark_repaired(
    device_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DeviceResponse:
    """Return a Fault device to In stock and clear fault_on/fault_note."""
    return services.stock.mark_repaired(device_id=device_id, admin_id=verified.admin.id)


@router.delete("/devices/{device_id}", response_model=DeviceResponse)
def archive_device(
    device_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DeviceResponse:
    """Archive an In stock or Fault device (refuses Installed with 409 DEVICE_INSTALLED)."""
    return services.stock.archive_device(device_id=device_id, admin_id=verified.admin.id)


@router.post("/devices/{device_id}/restore", response_model=DeviceResponse)
def restore_device(
    device_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> DeviceResponse:
    """Restore an Archived device back to In stock."""
    return services.stock.restore_device(device_id=device_id, admin_id=verified.admin.id)
