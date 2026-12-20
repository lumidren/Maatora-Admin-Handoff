"""Company directory, profile, contracts, and read-only subscriptions service (P003, P004)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.errors import EditConflictError, NotFoundError, ValidationFailedError
from app.repositories.protocols import CompanyRepository
from app.schemas.activity_schemas import build_field_diff
from app.schemas.base import PaginatedResponse
from app.schemas.company_schemas import (
    CompanyCreate,
    CompanyListItemResponse,
    CompanyRecord,
    CompanyResponse,
    CompanyUpdate,
    ContractCreate,
    ContractResponse,
    ContractUpdate,
    ContractWithFileRecord,
    StoredFileRecord,
    SubscriptionResponse,
)
from app.services.activity_service import ActivityService


def _to_company_response(rec: CompanyRecord) -> CompanyResponse:
    return CompanyResponse(
        id=rec.id,
        name=rec.name,
        contract_signed_on=rec.contract_signed_on,
        contract_starts_on=rec.contract_starts_on,
        contact_name=rec.contact_name,
        contact_phone=rec.contact_phone,
        contact_email=rec.contact_email,
        contact_address=rec.contact_address,
        is_active=rec.is_active,
        version=rec.version,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _to_contract_response(rec: ContractWithFileRecord) -> ContractResponse:
    return ContractResponse(
        id=rec.id,
        company_id=rec.company_id,
        number=rec.number,
        contractor_name=rec.contractor_name,
        signed_on=rec.signed_on,
        starts_on=rec.starts_on,
        ends_on=rec.ends_on,
        pdf_file_id=rec.pdf_file_id,
        pdf_original_name=rec.pdf_original_name,
        pdf_size_bytes=rec.pdf_size_bytes,
        version=rec.version,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


class CompanyService:
    """Service layer for companies, contracts, stored files, and subscriptions."""

    def __init__(
        self,
        company_repo: CompanyRepository,
        activity_service: ActivityService,
    ) -> None:
        self._company_repo = company_repo
        self._activity = activity_service

    def create_company(self, *, payload: CompanyCreate, admin_id: int) -> CompanyResponse:
        now = datetime.now(UTC)
        rec = self._company_repo.create_company(
            name=payload.name,
            contract_signed_on=payload.contract_signed_on,
            contract_starts_on=payload.contract_starts_on,
            contact_name=payload.contact_name,
            contact_phone=payload.contact_phone,
            contact_email=payload.contact_email,
            contact_address=payload.contact_address,
            is_active=payload.is_active,
            now=now,
        )
        self._activity.log(
            action="company.created",
            record_type="company",
            record_id=rec.id,
            admin_id=admin_id,
            company_id=rec.id,
            details={"name": rec.name, "is_active": rec.is_active},
            occurred_at=now,
        )
        return _to_company_response(rec)

    def get_company(self, company_id: int) -> CompanyResponse:
        rec = self._company_repo.get_by_id(company_id)
        if rec is None:
            raise NotFoundError("Company not found")
        return _to_company_response(rec)

    def list_companies(
        self,
        *,
        search: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[CompanyListItemResponse]:
        records, total = self._company_repo.list_companies(
            search=search,
            status=status,
            page=page,
            page_size=page_size,
        )
        counts = self._company_repo.get_summary_counts([r.id for r in records])
        items: list[CompanyListItemResponse] = []
        for rec in records:
            trucks_c, drivers_c, devices_c, active_s = counts.get(rec.id, (0, 0, 0, 0))
            items.append(
                CompanyListItemResponse(
                    **_to_company_response(rec).model_dump(),
                    trucks_count=trucks_c,
                    drivers_count=drivers_c,
                    devices_count=devices_c,
                    active_shipments_count=active_s,
                )
            )
        return PaginatedResponse(items=items, total=total, page=page, page_size=page_size)

    def update_company(
        self, *, company_id: int, payload: CompanyUpdate, admin_id: int
    ) -> CompanyResponse:
        existing = self._company_repo.get_by_id(company_id)
        if existing is None:
            raise NotFoundError("Company not found")
        fields = payload.model_fields_set - {"version"}
        updates: dict[str, Any] = {f: getattr(payload, f) for f in fields}
        before = {f: getattr(existing, f) for f in updates}
        diff = build_field_diff(before, updates)
        if not diff:
            if existing.version != payload.version:
                self._company_repo.update_company(
                    company_id=company_id,
                    expected_version=payload.version,
                    updates={},
                    now=datetime.now(UTC),
                )
            return _to_company_response(existing)

        now = datetime.now(UTC)
        updated = self._company_repo.update_company(
            company_id=company_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        self._activity.log(
            action="company.updated",
            record_type="company",
            record_id=updated.id,
            admin_id=admin_id,
            company_id=updated.id,
            details={"changes": diff},
            occurred_at=now,
        )
        return _to_company_response(updated)

    def register_stored_file(
        self,
        *,
        file_id: UUID,
        original_name: str,
        content_type: str,
        size_bytes: int,
        admin_id: int,
    ) -> StoredFileRecord:
        return self._company_repo.save_stored_file(
            file_id=file_id,
            original_name=original_name,
            content_type=content_type,
            size_bytes=size_bytes,
            uploaded_by=admin_id,
            uploaded_at=datetime.now(UTC),
        )

    def get_stored_file(self, file_id: UUID) -> StoredFileRecord:
        rec = self._company_repo.get_stored_file(file_id)
        if rec is None:
            raise NotFoundError("File not found")
        return rec

    def delete_stored_file(self, file_id: UUID) -> None:
        self._company_repo.delete_stored_file(file_id)

    def create_contract(
        self,
        *,
        company_id: int,
        payload: ContractCreate,
        pdf_file_id: UUID,
        admin_id: int,
    ) -> ContractResponse:
        now = datetime.now(UTC)
        rec = self._company_repo.create_contract(
            company_id=company_id,
            number=payload.number,
            contractor_name=payload.contractor_name,
            signed_on=payload.signed_on,
            starts_on=payload.starts_on,
            ends_on=payload.ends_on,
            pdf_file_id=pdf_file_id,
            now=now,
        )
        self._activity.log(
            action="contract.uploaded",
            record_type="contract",
            record_id=rec.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"number": rec.number, "contractor_name": rec.contractor_name},
            occurred_at=now,
        )
        return _to_contract_response(rec)

    def list_contracts(self, company_id: int) -> list[ContractResponse]:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        return [_to_contract_response(r) for r in self._company_repo.list_contracts(company_id)]

    def get_contract(self, *, company_id: int, contract_id: int) -> ContractResponse:
        rec = self._company_repo.get_contract(company_id=company_id, contract_id=contract_id)
        if rec is None:
            raise NotFoundError("Contract not found")
        return _to_contract_response(rec)

    def update_contract(
        self,
        *,
        company_id: int,
        contract_id: int,
        payload: ContractUpdate,
        admin_id: int,
    ) -> ContractResponse:
        existing = self._company_repo.get_contract(company_id=company_id, contract_id=contract_id)
        if existing is None:
            raise NotFoundError("Contract not found")
        if existing.version != payload.version:
            raise EditConflictError()
        fields = payload.model_fields_set - {"version"}
        updates: dict[str, Any] = {f: getattr(payload, f) for f in fields}
        next_starts = updates.get("starts_on", existing.starts_on)
        next_ends = updates.get("ends_on", existing.ends_on)
        if next_ends is not None and next_ends < next_starts:
            raise ValidationFailedError("Contract end date cannot be before start date")
        before = {f: getattr(existing, f) for f in updates}
        diff = build_field_diff(before, updates)
        if not diff:
            return _to_contract_response(existing)
        now = datetime.now(UTC)
        updated = self._company_repo.update_contract(
            company_id=company_id,
            contract_id=contract_id,
            expected_version=payload.version,
            updates=updates,
            now=now,
        )
        self._activity.log(
            action="contract.updated",
            record_type="contract",
            record_id=updated.id,
            admin_id=admin_id,
            company_id=company_id,
            details={"changes": diff},
            occurred_at=now,
        )
        return _to_contract_response(updated)

    def list_subscriptions(self, company_id: int) -> list[SubscriptionResponse]:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        return self._company_repo.list_subscriptions(company_id)
