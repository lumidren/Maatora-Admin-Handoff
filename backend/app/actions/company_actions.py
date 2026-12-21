"""Layer-2 HTTP routes for companies, company contracts, PDF downloads, and subscriptions."""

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
from app.schemas.company_schemas import (
    CompanyCreate,
    CompanyListItemResponse,
    CompanyResponse,
    CompanyUpdate,
    ContractCreate,
    ContractResponse,
    ContractUpdate,
    SubscriptionResponse,
)
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1/companies", tags=["companies"])

_ALLOWED_CONTRACT_FORM_FIELDS: frozenset[str] = frozenset(
    {"number", "contractor_name", "signed_on", "starts_on", "ends_on", "pdf"}
)
_ALLOWED_CONTRACT_UPDATE_FIELDS: frozenset[str] = _ALLOWED_CONTRACT_FORM_FIELDS | {"version"}

_CONTRACT_CREATE_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["number", "contractor_name", "signed_on", "starts_on", "pdf"],
                    "properties": {
                        "number": {"type": "string", "minLength": 1, "maxLength": 100},
                        "contractor_name": {"type": "string", "minLength": 1, "maxLength": 100},
                        "signed_on": {"type": "string", "format": "date"},
                        "starts_on": {"type": "string", "format": "date"},
                        "ends_on": {
                            "anyOf": [{"type": "string", "format": "date"}, {"type": "null"}]
                        },
                        "pdf": {"type": "string", "format": "binary"},
                    },
                }
            }
        },
    }
}

_CONTRACT_UPDATE_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["version"],
                    "properties": {
                        "version": {"type": "integer", "minimum": 1, "maximum": MAX_INT32},
                        "number": {"type": "string", "minLength": 1, "maxLength": 100},
                        "contractor_name": {"type": "string", "minLength": 1, "maxLength": 100},
                        "signed_on": {"type": "string", "format": "date"},
                        "starts_on": {"type": "string", "format": "date"},
                        "ends_on": {
                            "anyOf": [{"type": "string", "format": "date"}, {"type": "null"}]
                        },
                        "pdf": {
                            "anyOf": [{"type": "string", "format": "binary"}, {"type": "null"}]
                        },
                    },
                }
            }
        },
    }
}


def _extract_optional_text(raw: Any, *, field_name: str) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, StarletteUploadFile):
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
    if isinstance(raw, str):
        return raw if raw.strip() != "" else None
    return str(raw)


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


def _extract_optional_pdf(raw_pdf: Any) -> StarletteUploadFile | None:
    if raw_pdf is None:
        return None
    if isinstance(raw_pdf, str):
        if raw_pdf.strip() == "":
            return None
        raise ValidationFailedError(
            "Validation failed",
            details=[
                {
                    "loc": ["body", "pdf"],
                    "msg": "Contract PDF must be a PDF file upload",
                    "type": "value_error",
                }
            ],
        )
    if isinstance(raw_pdf, StarletteUploadFile):
        # Browsers submit an empty <input type="file"> as filename="" + application/octet-stream.
        if not (raw_pdf.filename or "").strip() and (raw_pdf.size or 0) == 0:
            return None
        return raw_pdf
    return None


@router.get("", response_model=PaginatedResponse[CompanyListItemResponse])
def list_companies(
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
    search: Annotated[str | None, Query(max_length=100, pattern=r"^[^\x00]*$")] = None,
    status_filter: Annotated[Literal["all", "active", "inactive"], Query(alias="status")] = "all",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[CompanyListItemResponse]:
    """List companies sorted Active-first then A-Z with search and status filters."""
    return services.companies.list_companies(
        search=search,
        status=status_filter,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=CompanyResponse, status_code=status.HTTP_201_CREATED)
def create_company(
    payload: CompanyCreate,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> CompanyResponse:
    """Create a new company profile (no contract required on create)."""
    return services.companies.create_company(payload=payload, admin_id=verified.admin.id)


@router.get("/{company_id}", response_model=CompanyResponse)
def get_company(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> CompanyResponse:
    """Return one company profile (404 ``Company not found`` if missing)."""
    return services.companies.get_company(company_id=company_id)


@router.patch("/{company_id}", response_model=CompanyResponse)
def update_company(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: CompanyUpdate,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> CompanyResponse:
    """Partially update a company profile or Active/Inactive status with optimistic locking."""
    return services.companies.update_company(
        company_id=company_id,
        payload=payload,
        admin_id=verified.admin.id,
    )


@router.get("/{company_id}/contracts", response_model=PaginatedResponse[ContractResponse])
def list_contracts(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[ContractResponse]:
    """List one company's contracts newest-first."""
    return services.companies.list_contracts(
        company_id=company_id,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/{company_id}/contracts",
    response_model=ContractResponse,
    status_code=status.HTTP_201_CREATED,
    openapi_extra=_CONTRACT_CREATE_OPENAPI,
)
async def add_contract(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    request: Request,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> ContractResponse:
    """Upload a mandatory PDF (<= 10 MB) and create a company contract atomically."""
    # Verify company exists BEFORE touching disk (tasks/T004 step 4).
    await run_in_threadpool(services.companies.get_company, company_id=company_id)
    # Close read transaction before streaming upload body so connection is not idle in transaction.
    await run_in_threadpool(services.repositories.uow.rollback)

    form = await request.form()
    try:
        reject_unexpected_form_fields(form.keys(), allowed_keys=_ALLOWED_CONTRACT_FORM_FIELDS)

        raw_pdf = form.get("pdf")
        if not isinstance(raw_pdf, StarletteUploadFile):
            raise ValidationFailedError(
                "Validation failed",
                details=[
                    {
                        "loc": ["body", "pdf"],
                        "msg": "Contract PDF is required",
                        "type": "missing",
                    }
                ],
            )

        ends_on_val = _extract_optional_text(form.get("ends_on"), field_name="ends_on")
        try:
            contract_payload = ContractCreate.model_validate(
                {
                    "number": form.get("number"),
                    "contractor_name": form.get("contractor_name"),
                    "signed_on": form.get("signed_on"),
                    "starts_on": form.get("starts_on"),
                    "ends_on": ends_on_val,
                }
            )
        except ValidationError as exc:
            sanitized = [
                {
                    "loc": ["body", *err["loc"]],
                    "msg": err["msg"],
                    "type": err["type"],
                }
                for err in exc.errors()
            ]
            raise ValidationFailedError("Validation failed", details=sanitized) from exc

        saved_pdf = await validate_and_stream_pdf(raw_pdf)
    finally:
        await form.close()

    try:
        return await run_in_threadpool(
            services.companies.add_contract,
            company_id=company_id,
            payload=contract_payload,
            file_id=saved_pdf.file_id,
            original_name=saved_pdf.original_name,
            content_type=saved_pdf.content_type,
            size_bytes=saved_pdf.size_bytes,
            admin_id=verified.admin.id,
        )
    except Exception:
        await run_in_threadpool(delete_stored_file_quietly, saved_pdf.disk_path)
        raise


@router.patch(
    "/{company_id}/contracts/{contract_id}",
    response_model=ContractResponse,
    openapi_extra=_CONTRACT_UPDATE_OPENAPI,
)
async def update_contract(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    contract_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    request: Request,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> ContractResponse:
    """Edit a company contract via multipart/form-data with optional replacement PDF."""
    # Verify contract belongs to company before writing any replacement PDF to disk.
    await run_in_threadpool(
        services.companies.get_contract_pdf_meta,
        company_id=company_id,
        contract_id=contract_id,
    )
    # Close read transaction before streaming upload body so connection is not idle in transaction.
    await run_in_threadpool(services.repositories.uow.rollback)

    form = await request.form()
    saved_pdf: ValidatedPdfUpload | None = None
    try:
        reject_unexpected_form_fields(form.keys(), allowed_keys=_ALLOWED_CONTRACT_UPDATE_FIELDS)

        raw_data: dict[str, Any] = {}
        for key in ("version", "number", "contractor_name", "signed_on", "starts_on"):
            if key in form:
                raw_data[key] = form.get(key)
        if "ends_on" in form:
            raw_data["ends_on"] = _extract_optional_text(form.get("ends_on"), field_name="ends_on")

        try:
            contract_payload = ContractUpdate.model_validate(raw_data)
        except ValidationError as exc:
            _raise_pydantic_422(exc)
            raise AssertionError("unreachable") from exc

        pdf_upload = _extract_optional_pdf(form.get("pdf"))
        if pdf_upload is not None:
            saved_pdf = await validate_and_stream_pdf(pdf_upload)
    finally:
        await form.close()

    try:
        return await run_in_threadpool(
            services.companies.update_contract,
            company_id=company_id,
            contract_id=contract_id,
            payload=contract_payload,
            admin_id=verified.admin.id,
            new_pdf_file_id=saved_pdf.file_id if saved_pdf else None,
            new_pdf_original_name=saved_pdf.original_name if saved_pdf else None,
            new_pdf_content_type=saved_pdf.content_type if saved_pdf else None,
            new_pdf_size_bytes=saved_pdf.size_bytes if saved_pdf else None,
        )
    except Exception:
        if saved_pdf is not None:
            await run_in_threadpool(delete_stored_file_quietly, saved_pdf.disk_path)
        raise


@router.get("/{company_id}/contracts/{contract_id}/pdf")
def get_contract_pdf(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    contract_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> FileResponse:
    """Stream a company contract's PDF inline with hardened headers and sliding cookie refresh."""
    stored_file = services.companies.get_contract_pdf_meta(
        company_id=company_id,
        contract_id=contract_id,
    )
    file_resp = build_pdf_file_response(
        file_id=stored_file.id,
        original_name=stored_file.original_name,
        fallback_filename="contract.pdf",
    )
    apply_verified_session_cookie(file_resp, verified)
    return file_resp


@router.get("/{company_id}/subscriptions", response_model=PaginatedResponse[SubscriptionResponse])
def list_subscriptions(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    services: Annotated[ServiceContainer, Depends(get_services)],
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[SubscriptionResponse]:
    """Return read-only paginated company subscriptions (P004 rules 3, 5, 6)."""
    return services.companies.list_subscriptions(
        company_id=company_id,
        page=page,
        page_size=page_size,
    )
