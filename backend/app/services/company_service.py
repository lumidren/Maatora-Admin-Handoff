"""Layer-3 service for company directory, profile edits, contracts, and read-only subscriptions."""

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from app.core.errors import EditConflictError, NotFoundError, ValidationFailedError
from app.repositories.protocols import CompanyRepository, SubscriptionRepository, UnitOfWork
from app.schemas.activity_schemas import ActivityEntryCreate, build_field_diff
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

_COMPANY_DIFF_FIELDS: tuple[str, ...] = (
    "name",
    "contract_signed_on",
    "contract_starts_on",
    "contact_name",
    "contact_phone",
    "contact_email",
    "contact_address",
    "is_active",
)


def _to_company_response(record: CompanyRecord) -> CompanyResponse:
    return CompanyResponse(
        id=record.id,
        name=record.name,
        contract_signed_on=record.contract_signed_on,
        contract_starts_on=record.contract_starts_on,
        contact_name=record.contact_name,
        contact_phone=record.contact_phone,
        contact_email=record.contact_email,
        contact_address=record.contact_address,
        is_active=record.is_active,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _to_company_list_item(
    record: CompanyRecord,
    *,
    trucks_count: int = 0,
    drivers_count: int = 0,
    devices_count: int = 0,
    active_shipments_count: int = 0,
) -> CompanyListItemResponse:
    return CompanyListItemResponse(
        id=record.id,
        name=record.name,
        contract_signed_on=record.contract_signed_on,
        contract_starts_on=record.contract_starts_on,
        contact_name=record.contact_name,
        contact_phone=record.contact_phone,
        contact_email=record.contact_email,
        contact_address=record.contact_address,
        is_active=record.is_active,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
        trucks_count=trucks_count,
        drivers_count=drivers_count,
        devices_count=devices_count,
        active_shipments_count=active_shipments_count,
    )


def _to_contract_response(record: ContractWithFileRecord) -> ContractResponse:
    return ContractResponse(
        id=record.id,
        company_id=record.company_id,
        number=record.number,
        contractor_name=record.contractor_name,
        signed_on=record.signed_on,
        starts_on=record.starts_on,
        ends_on=record.ends_on,
        pdf_file_id=record.pdf_file_id,
        pdf_original_name=record.pdf_original_name,
        pdf_size_bytes=record.pdf_size_bytes,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


_CONTRACT_DIFF_FIELDS: tuple[str, ...] = (
    "number",
    "contractor_name",
    "signed_on",
    "starts_on",
    "ends_on",
    "pdf_file_id",
)


class CompanyService:
    """Business rules for companies, profiles, contracts and subscriptions (P004)."""

    def __init__(
        self,
        *,
        uow: UnitOfWork,
        companies: CompanyRepository,
        subscriptions: SubscriptionRepository,
        activity: ActivityService,
    ) -> None:
        self._uow = uow
        self._companies = companies
        self._subscriptions = subscriptions
        self._activity = activity

    def list_companies(
        self,
        *,
        search: str | None = None,
        status: Literal["all", "active", "inactive"] = "all",
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[CompanyListItemResponse]:
        """Return paginated companies sorted Active-first then A-Z."""
        records, total = self._companies.list_companies(
            search=search,
            status=status,
            page=page,
            page_size=page_size,
        )
        company_ids = [row.id for row in records]
        truck_counts = self._companies.count_active_trucks_by_company_ids(company_ids)
        driver_counts = self._companies.count_active_drivers_by_company_ids(company_ids)
        device_counts = self._companies.count_active_devices_by_company_ids(company_ids)
        shipment_counts = self._companies.count_active_shipments_by_company_ids(company_ids)
        return PaginatedResponse[CompanyListItemResponse](
            items=[
                _to_company_list_item(
                    row,
                    trucks_count=truck_counts.get(row.id, 0),
                    drivers_count=driver_counts.get(row.id, 0),
                    devices_count=device_counts.get(row.id, 0),
                    active_shipments_count=shipment_counts.get(row.id, 0),
                )
                for row in records
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    def get_company(self, *, company_id: int) -> CompanyResponse:
        """Return one company profile or raise 404 ``Company not found``."""
        record = self._companies.get_company_by_id(company_id)
        if record is None:
            raise NotFoundError("Company not found")
        return _to_company_response(record)

    def create_company(
        self,
        *,
        payload: CompanyCreate,
        admin_id: int,
    ) -> CompanyResponse:
        """Create a company (no contract required) and log ``company.created`` in one
        transaction."""
        try:
            record = self._companies.create_company(
                name=payload.name,
                contract_signed_on=payload.contract_signed_on,
                contract_starts_on=payload.contract_starts_on,
                contact_name=payload.contact_name,
                contact_phone=payload.contact_phone,
                contact_email=payload.contact_email,
                contact_address=payload.contact_address,
                is_active=payload.is_active,
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="company.created",
                    record_type="company",
                    record_id=str(record.id),
                    admin_id=admin_id,
                    company_id=record.id,
                    details={"name": record.name, "is_active": record.is_active},
                ),
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_company_response(record)

    def update_company(
        self,
        *,
        company_id: int,
        payload: CompanyUpdate,
        admin_id: int,
    ) -> CompanyResponse:
        """Partially update a company with optimistic version check and field-diff audit log."""
        try:
            existing = self._companies.get_company_by_id(company_id)
            if existing is None:
                raise NotFoundError("Company not found")
            if existing.version != payload.version:
                raise EditConflictError()

            updates: dict[str, Any] = {}
            for field_name in _COMPANY_DIFF_FIELDS:
                if field_name in payload.model_fields_set:
                    updates[field_name] = getattr(payload, field_name)

            before_snapshot = {field: getattr(existing, field) for field in _COMPANY_DIFF_FIELDS}
            after_snapshot = {**before_snapshot, **updates}
            diff = build_field_diff(before_snapshot, after_snapshot)
            if not diff:
                self._uow.rollback()
                return _to_company_response(existing)

            updated = self._companies.update_company(
                company_id=company_id,
                expected_version=payload.version,
                updates=updates,
                now=datetime.now(UTC),
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="company.updated",
                    record_type="company",
                    record_id=str(updated.id),
                    admin_id=admin_id,
                    company_id=updated.id,
                    details={"changes": diff},
                ),
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_company_response(updated)

    def add_contract(
        self,
        *,
        company_id: int,
        payload: ContractCreate,
        file_id: UUID,
        original_name: str,
        content_type: str,
        size_bytes: int,
        admin_id: int,
    ) -> ContractResponse:
        """Persist ``stored_files`` + ``contracts`` + ``contract.created`` atomically."""
        try:
            existing = self._companies.get_company_by_id(company_id)
            if existing is None:
                raise NotFoundError("Company not found")

            stored = self._companies.create_stored_file(
                file_id=file_id,
                original_name=original_name,
                content_type=content_type,
                size_bytes=size_bytes,
                uploaded_by=admin_id,
            )
            contract = self._companies.create_contract(
                company_id=company_id,
                number=payload.number,
                contractor_name=payload.contractor_name,
                signed_on=payload.signed_on,
                starts_on=payload.starts_on,
                ends_on=payload.ends_on,
                pdf_file_id=stored.id,
                pdf_original_name=stored.original_name,
                pdf_size_bytes=stored.size_bytes,
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="contract.created",
                    record_type="contract",
                    record_id=str(contract.id),
                    admin_id=admin_id,
                    company_id=company_id,
                    details={
                        "number": contract.number,
                        "contractor_name": contract.contractor_name,
                        "signed_on": contract.signed_on,
                        "starts_on": contract.starts_on,
                        "ends_on": contract.ends_on,
                        "pdf_file_id": stored.id,
                    },
                ),
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_contract_response(contract)

    def update_contract(
        self,
        *,
        company_id: int,
        contract_id: int,
        payload: ContractUpdate,
        admin_id: int,
        new_pdf_file_id: UUID | None = None,
        new_pdf_original_name: str | None = None,
        new_pdf_content_type: str | None = None,
        new_pdf_size_bytes: int | None = None,
    ) -> ContractResponse:
        """Edit a company contract with optimistic version lock, date order check, and
        optional PDF."""
        try:
            existing = self._companies.lock_contract_for_update(
                company_id=company_id,
                contract_id=contract_id,
            )
            if existing is None:
                raise NotFoundError("Contract not found")
            if existing.version != payload.version:
                raise EditConflictError()

            updates: dict[str, Any] = {}
            for field_name in ("number", "contractor_name", "signed_on", "starts_on", "ends_on"):
                if field_name in payload.model_fields_set:
                    updates[field_name] = getattr(payload, field_name)

            effective_starts_on = updates.get("starts_on", existing.starts_on)
            effective_ends_on = updates.get("ends_on", existing.ends_on)
            if effective_ends_on is not None and effective_ends_on < effective_starts_on:
                raise ValidationFailedError("Contract end date cannot be before start date")

            if new_pdf_file_id is not None:
                assert new_pdf_original_name is not None
                assert new_pdf_content_type is not None
                assert new_pdf_size_bytes is not None
                self._companies.create_stored_file(
                    file_id=new_pdf_file_id,
                    original_name=new_pdf_original_name,
                    content_type=new_pdf_content_type,
                    size_bytes=new_pdf_size_bytes,
                    uploaded_by=admin_id,
                )
                updates["pdf_file_id"] = new_pdf_file_id

            before_snapshot = {field: getattr(existing, field) for field in _CONTRACT_DIFF_FIELDS}
            after_snapshot = {**before_snapshot, **updates}
            diff = build_field_diff(before_snapshot, after_snapshot)
            if not diff and new_pdf_file_id is None:
                self._uow.rollback()
                return _to_contract_response(existing)

            updated = self._companies.update_contract_with_version(
                company_id=company_id,
                contract_id=contract_id,
                expected_version=payload.version,
                updates=updates,
                now=datetime.now(UTC),
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="contract.updated",
                    record_type="contract",
                    record_id=str(updated.id),
                    admin_id=admin_id,
                    company_id=company_id,
                    details={"changes": diff},
                ),
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_contract_response(updated)

    def list_contracts(
        self,
        *,
        company_id: int,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[ContractResponse]:
        """List one company's contracts newest-first (404 if company doesn't exist)."""
        if self._companies.get_company_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        records, total = self._companies.list_contracts(
            company_id=company_id,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse[ContractResponse](
            items=[_to_contract_response(row) for row in records],
            total=total,
            page=page,
            page_size=page_size,
        )

    def get_contract_pdf_meta(
        self,
        *,
        company_id: int,
        contract_id: int,
    ) -> StoredFileRecord:
        """Verify contract belongs to company and return its ``StoredFileRecord`` (404
        otherwise)."""
        found = self._companies.get_contract_for_company(
            company_id=company_id,
            contract_id=contract_id,
        )
        if found is None:
            raise NotFoundError("Contract not found")
        _, stored_file = found
        return stored_file

    def list_subscriptions(
        self,
        *,
        company_id: int,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[SubscriptionResponse]:
        """Return read-only paginated subscriptions for ``company_id`` (P004 rules 3, 5, 6)."""
        if self._companies.get_company_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        items, total = self._subscriptions.list_company_subscriptions(
            company_id=company_id,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse[SubscriptionResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
        )
