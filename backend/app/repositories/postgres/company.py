"""Layer-4 repository for companies, stored_files, and company contracts."""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import EditConflictError, NotFoundError
from app.models.company import Company, Contract
from app.models.driver import Driver
from app.models.installation import DeviceInstallation
from app.models.shipment import Shipment
from app.models.stored_file import StoredFile
from app.models.truck import Truck
from app.repositories.query_utils import escape_ilike, translate_integrity_error
from app.schemas.company_schemas import (
    CompanyRecord,
    ContractWithFileRecord,
    StoredFileRecord,
)

_COMPANY_UNIQUE_MAP = {
    "companies_name_key": ("A company with this name already exists", {"field": "name"}),
    "contracts_number_key": (
        "A contract with this number already exists for this company",
        {"field": "number"},
    ),
}


class PostgresCompanyRepository:
    """PostgreSQL implementation of ``CompanyRepository`` for companies, contracts and
    stored files."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_companies(
        self,
        *,
        search: str | None = None,
        status: Literal["all", "active", "inactive"] = "all",
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[CompanyRecord], int]:
        """List companies sorted Active-first then A-Z with EXISTS contractor search (no
        duplicates)."""
        filters: list[Any] = []
        if status == "active":
            filters.append(Company.is_active.is_(True))
        elif status == "inactive":
            filters.append(Company.is_active.is_(False))

        if search is not None and search.strip():
            pattern = f"%{escape_ilike(search.strip())}%"
            contractor_match = exists(
                select(1).where(
                    Contract.company_id == Company.id,
                    Contract.contractor_name.ilike(pattern, escape="\\"),
                )
            )
            filters.append(
                or_(
                    Company.name.ilike(pattern, escape="\\"),
                    Company.contact_name.ilike(pattern, escape="\\"),
                    Company.contact_email.ilike(pattern, escape="\\"),
                    Company.contact_phone.ilike(pattern, escape="\\"),
                    contractor_match,
                )
            )

        total = int(
            self._session.execute(select(func.count(Company.id)).where(*filters)).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = (
            self._session.execute(
                select(Company)
                .where(*filters)
                .order_by(
                    Company.is_active.desc(), func.lower(Company.name).asc(), Company.id.asc()
                )
                .offset(offset)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        return [CompanyRecord.model_validate(row) for row in rows], total

    def count_active_trucks_by_company_ids(
        self,
        company_ids: Sequence[int],
    ) -> dict[int, int]:
        """Return active (non-archived) truck counts per company ID (P003 rule 2)."""
        if not company_ids:
            return {}
        rows = self._session.execute(
            select(Truck.company_id, func.count(Truck.id))
            .where(Truck.company_id.in_(company_ids), Truck.archived_at.is_(None))
            .group_by(Truck.company_id)
        ).all()
        return {int(company_id): int(count) for company_id, count in rows}

    def count_active_drivers_by_company_ids(
        self,
        company_ids: Sequence[int],
    ) -> dict[int, int]:
        """Return active (non-archived) driver counts per company ID (P003 rule 2)."""
        if not company_ids:
            return {}
        rows = self._session.execute(
            select(Driver.company_id, func.count(Driver.id))
            .where(Driver.company_id.in_(company_ids), Driver.archived_at.is_(None))
            .group_by(Driver.company_id)
        ).all()
        return {int(company_id): int(count) for company_id, count in rows}

    def count_active_devices_by_company_ids(
        self,
        company_ids: Sequence[int],
    ) -> dict[int, int]:
        """Return active installed device counts per company ID (P003 rule 2)."""
        if not company_ids:
            return {}
        rows = self._session.execute(
            select(DeviceInstallation.company_id, func.count(DeviceInstallation.id))
            .where(
                DeviceInstallation.company_id.in_(company_ids),
                DeviceInstallation.removed_on.is_(None),
            )
            .group_by(DeviceInstallation.company_id)
        ).all()
        return {int(company_id): int(count) for company_id, count in rows}

    def count_active_shipments_by_company_ids(
        self,
        company_ids: Sequence[int],
    ) -> dict[int, int]:
        """Return open (Planned + In Progress) shipment counts per company ID (P003 rule 2)."""
        if not company_ids:
            return {}
        rows = self._session.execute(
            select(Shipment.company_id, func.count(Shipment.id))
            .where(
                Shipment.company_id.in_(company_ids),
                Shipment.status.in_(("planned", "in_progress")),
            )
            .group_by(Shipment.company_id)
        ).all()
        return {int(company_id): int(count) for company_id, count in rows if company_id is not None}

    def get_company_by_id(self, company_id: int) -> CompanyRecord | None:
        """Lookup one company by ID."""
        row = self._session.execute(
            select(Company).where(Company.id == company_id)
        ).scalar_one_or_none()
        if row is None:
            return None
        return CompanyRecord.model_validate(row)

    def lock_company_for_share(self, company_id: int) -> CompanyRecord | None:
        """Acquire ``FOR SHARE`` on a company row (prevents deactivation TOCTOU during booking)."""
        row = self._session.execute(
            select(Company).where(Company.id == company_id).with_for_update(read=True)
        ).scalar_one_or_none()
        if row is None:
            return None
        return CompanyRecord.model_validate(row)

    def create_company(
        self,
        *,
        name: str,
        contract_signed_on: date,
        contract_starts_on: date,
        contact_name: str,
        contact_phone: str,
        contact_email: str,
        contact_address: str,
        is_active: bool,
    ) -> CompanyRecord:
        """Insert a company via ``session.flush()`` (maps duplicate name to ALREADY_EXISTS)."""
        row = Company(
            name=name,
            contract_signed_on=contract_signed_on,
            contract_starts_on=contract_starts_on,
            contact_name=contact_name,
            contact_phone=contact_phone,
            contact_email=contact_email,
            contact_address=contact_address,
            is_active=is_active,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_COMPANY_UNIQUE_MAP)
        return CompanyRecord.model_validate(row)

    def update_company(
        self,
        *,
        company_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> CompanyRecord:
        """Update a company with optimistic ``version`` locking and explicit ``updated_at``."""
        stmt = (
            update(Company)
            .where(Company.id == company_id, Company.version == expected_version)
            .values(
                **updates,
                version=Company.version + 1,
                updated_at=now,
            )
            .returning(Company)
        )
        try:
            updated = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_COMPANY_UNIQUE_MAP)

        if updated is None:
            exists_row = self._session.execute(
                select(Company.id).where(Company.id == company_id)
            ).scalar_one_or_none()
            if exists_row is None:
                raise NotFoundError("Company not found")
            raise EditConflictError()

        return CompanyRecord.model_validate(updated)

    def create_stored_file(
        self,
        *,
        file_id: UUID,
        original_name: str,
        content_type: str,
        size_bytes: int,
        uploaded_by: int,
    ) -> StoredFileRecord:
        """Insert uploaded PDF metadata into ``stored_files`` via ``session.flush()``."""
        row = StoredFile(
            id=file_id,
            original_name=original_name,
            content_type=content_type,
            size_bytes=size_bytes,
            uploaded_by=uploaded_by,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc)
        return StoredFileRecord.model_validate(row)

    def get_stored_file_by_id(self, file_id: UUID) -> StoredFileRecord | None:
        """Lookup one stored_files row by UUID."""
        row = self._session.execute(
            select(StoredFile).where(StoredFile.id == file_id)
        ).scalar_one_or_none()
        if row is None:
            return None
        return StoredFileRecord.model_validate(row)

    def create_contract(
        self,
        *,
        company_id: int,
        number: str,
        contractor_name: str,
        signed_on: date,
        starts_on: date,
        ends_on: date | None,
        pdf_file_id: UUID,
        pdf_original_name: str,
        pdf_size_bytes: int,
    ) -> ContractWithFileRecord:
        """Insert a contract via ``session.flush()`` (maps duplicate number to ALREADY_EXISTS)."""
        row = Contract(
            company_id=company_id,
            number=number,
            contractor_name=contractor_name,
            signed_on=signed_on,
            starts_on=starts_on,
            ends_on=ends_on,
            pdf_file_id=pdf_file_id,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_COMPANY_UNIQUE_MAP)
        return ContractWithFileRecord(
            id=row.id,
            company_id=row.company_id,
            number=row.number,
            contractor_name=row.contractor_name,
            signed_on=row.signed_on,
            starts_on=row.starts_on,
            ends_on=row.ends_on,
            pdf_file_id=row.pdf_file_id,
            pdf_original_name=pdf_original_name,
            pdf_size_bytes=pdf_size_bytes,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def list_contracts(
        self,
        *,
        company_id: int,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[ContractWithFileRecord], int]:
        """List one company's contracts newest-first (``signed_on DESC, id DESC``)."""
        total = int(
            self._session.execute(
                select(func.count(Contract.id)).where(Contract.company_id == company_id)
            ).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = self._session.execute(
            select(Contract, StoredFile.original_name, StoredFile.size_bytes)
            .join(StoredFile, Contract.pdf_file_id == StoredFile.id)
            .where(Contract.company_id == company_id)
            .order_by(Contract.signed_on.desc(), Contract.id.desc())
            .offset(offset)
            .limit(page_size)
        ).all()

        items = [
            ContractWithFileRecord(
                id=contract.id,
                company_id=contract.company_id,
                number=contract.number,
                contractor_name=contract.contractor_name,
                signed_on=contract.signed_on,
                starts_on=contract.starts_on,
                ends_on=contract.ends_on,
                pdf_file_id=contract.pdf_file_id,
                pdf_original_name=original_name,
                pdf_size_bytes=size_bytes,
                version=contract.version,
                created_at=contract.created_at,
                updated_at=contract.updated_at,
            )
            for contract, original_name, size_bytes in rows
        ]
        return items, total

    def get_contract_for_company(
        self,
        *,
        company_id: int,
        contract_id: int,
    ) -> tuple[ContractWithFileRecord, StoredFileRecord] | None:
        """Fetch a contract + stored PDF metadata strictly scoped to ``company_id``."""
        row = self._session.execute(
            select(Contract, StoredFile)
            .join(StoredFile, Contract.pdf_file_id == StoredFile.id)
            .where(Contract.id == contract_id, Contract.company_id == company_id)
        ).one_or_none()
        if row is None:
            return None
        contract, stored_file = row
        file_dto = StoredFileRecord.model_validate(stored_file)
        contract_dto = ContractWithFileRecord(
            id=contract.id,
            company_id=contract.company_id,
            number=contract.number,
            contractor_name=contract.contractor_name,
            signed_on=contract.signed_on,
            starts_on=contract.starts_on,
            ends_on=contract.ends_on,
            pdf_file_id=contract.pdf_file_id,
            pdf_original_name=file_dto.original_name,
            pdf_size_bytes=file_dto.size_bytes,
            version=contract.version,
            created_at=contract.created_at,
            updated_at=contract.updated_at,
        )
        return contract_dto, file_dto

    def lock_contract_for_update(
        self,
        *,
        company_id: int,
        contract_id: int,
    ) -> ContractWithFileRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on a contract strictly scoped to ``company_id``."""
        contract = self._session.execute(
            select(Contract)
            .where(Contract.id == contract_id, Contract.company_id == company_id)
            .with_for_update()
        ).scalar_one_or_none()
        if contract is None:
            return None
        stored_file = self._session.execute(
            select(StoredFile).where(StoredFile.id == contract.pdf_file_id)
        ).scalar_one()
        return ContractWithFileRecord(
            id=contract.id,
            company_id=contract.company_id,
            number=contract.number,
            contractor_name=contract.contractor_name,
            signed_on=contract.signed_on,
            starts_on=contract.starts_on,
            ends_on=contract.ends_on,
            pdf_file_id=contract.pdf_file_id,
            pdf_original_name=stored_file.original_name,
            pdf_size_bytes=stored_file.size_bytes,
            version=contract.version,
            created_at=contract.created_at,
            updated_at=contract.updated_at,
        )

    def update_contract_with_version(
        self,
        *,
        company_id: int,
        contract_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> ContractWithFileRecord:
        """Update a contract with optimistic ``version`` locking and explicit ``updated_at``."""
        stmt = (
            update(Contract)
            .where(
                Contract.id == contract_id,
                Contract.company_id == company_id,
                Contract.version == expected_version,
            )
            .values(
                **updates,
                version=Contract.version + 1,
                updated_at=now,
            )
            .returning(Contract.id)
        )
        try:
            updated_id = self._session.execute(stmt).scalar_one_or_none()
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_COMPANY_UNIQUE_MAP)

        if updated_id is None:
            exists_row = self._session.execute(
                select(Contract.id).where(
                    Contract.id == contract_id, Contract.company_id == company_id
                )
            ).scalar_one_or_none()
            if exists_row is None:
                raise NotFoundError("Contract not found")
            raise EditConflictError()

        refreshed = self.get_contract_for_company(company_id=company_id, contract_id=contract_id)
        assert refreshed is not None
        return refreshed[0]
