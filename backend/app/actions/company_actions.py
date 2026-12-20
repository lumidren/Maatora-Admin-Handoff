"""Company directory, profile, contracts, and subscriptions HTTP endpoints (P003, P004)."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Path, Query, Request, UploadFile
from fastapi.responses import FileResponse

from app.actions.deps import ContainerDep, CurrentAdminDep, validate_search_query
from app.actions.file_upload import (
    build_pdf_file_response,
    delete_stored_file_quietly,
    reject_unexpected_form_fields,
    validate_and_stream_pdf,
)
from app.schemas.base import MAX_BIGINT, PaginatedResponse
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

router = APIRouter(prefix="/api/v1/companies", tags=["companies"])
_CONTRACT_FORM_KEYS = frozenset(
    {"number", "contractor_name", "signed_on", "starts_on", "ends_on", "pdf"}
)


@router.post("", response_model=CompanyResponse, status_code=201)
def create_company(
    payload: CompanyCreate,
    current: CurrentAdminDep,
    container: ContainerDep,
) -> CompanyResponse:
    return container.companies.create_company(payload=payload, admin_id=current.admin.id)


@router.get("", response_model=PaginatedResponse[CompanyListItemResponse])
def list_companies(
    _current: CurrentAdminDep,
    container: ContainerDep,
    search: str | None = Query(default=None, max_length=100),
    status: Literal["all", "active", "inactive"] = Query(default="all"),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[CompanyListItemResponse]:
    return container.companies.list_companies(
        search=validate_search_query(search),
        status=None if status == "all" else status,
        page=page,
        page_size=page_size,
    )


@router.get("/{company_id}", response_model=CompanyResponse)
def get_company(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
) -> CompanyResponse:
    return container.companies.get_company(company_id)


@router.patch("/{company_id}", response_model=CompanyResponse)
def update_company(
    payload: CompanyUpdate,
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
) -> CompanyResponse:
    return container.companies.update_company(
        company_id=company_id, payload=payload, admin_id=current.admin.id
    )


@router.post("/{company_id}/contracts", response_model=ContractResponse, status_code=201)
async def upload_contract(
    request: Request,
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    number: Annotated[str, Form()],
    contractor_name: Annotated[str, Form()],
    signed_on: Annotated[date, Form()],
    starts_on: Annotated[date, Form()],
    pdf: Annotated[UploadFile, File()],
    ends_on: Annotated[str | None, Form()] = None,
) -> ContractResponse:
    form = await request.form()
    reject_unexpected_form_fields(form.keys(), allowed_keys=_CONTRACT_FORM_KEYS)
    normalized_ends_on = None if ends_on is None or ends_on.strip() == "" else ends_on
    payload = ContractCreate.model_validate(
        {
            "number": number,
            "contractor_name": contractor_name,
            "signed_on": signed_on,
            "starts_on": starts_on,
            "ends_on": normalized_ends_on,
        }
    )
    uploaded = await validate_and_stream_pdf(pdf)
    registered_file = False
    try:
        container.companies.register_stored_file(
            file_id=uploaded.file_id,
            original_name=uploaded.original_name,
            content_type=uploaded.content_type,
            size_bytes=uploaded.size_bytes,
            admin_id=current.admin.id,
        )
        registered_file = True
        return container.companies.create_contract(
            company_id=company_id,
            payload=payload,
            pdf_file_id=uploaded.file_id,
            admin_id=current.admin.id,
        )
    except Exception:
        if registered_file:
            container.companies.delete_stored_file(uploaded.file_id)
        delete_stored_file_quietly(uploaded.disk_path)
        raise


@router.get("/{company_id}/contracts", response_model=list[ContractResponse])
def list_contracts(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
) -> list[ContractResponse]:
    return container.companies.list_contracts(company_id)


@router.patch("/{company_id}/contracts/{contract_id}", response_model=ContractResponse)
def update_contract(
    payload: ContractUpdate,
    current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    contract_id: int = Path(ge=1, le=MAX_BIGINT),
) -> ContractResponse:
    return container.companies.update_contract(
        company_id=company_id,
        contract_id=contract_id,
        payload=payload,
        admin_id=current.admin.id,
    )


@router.get("/{company_id}/contracts/{contract_id}/pdf")
def download_contract_pdf(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
    contract_id: int = Path(ge=1, le=MAX_BIGINT),
) -> FileResponse:
    contract = container.companies.get_contract(company_id=company_id, contract_id=contract_id)
    return build_pdf_file_response(
        file_id=contract.pdf_file_id,
        original_name=contract.pdf_original_name,
    )


@router.get("/{company_id}/subscriptions", response_model=list[SubscriptionResponse])
def list_subscriptions(
    _current: CurrentAdminDep,
    container: ContainerDep,
    company_id: int = Path(ge=1, le=MAX_BIGINT),
) -> list[SubscriptionResponse]:
    return container.companies.list_subscriptions(company_id)
