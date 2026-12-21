"""In-memory ``CompanyRepository``: companies, stored files and contracts in RAM.

Mirrors ``app.repositories.postgres.company`` query for query, including the CHECK,
UNIQUE and FOREIGN KEY rules from ``alembic/versions/0004_companies_and_contracts.py``.
PostgreSQL evaluates CHECK constraints in name order, then UNIQUE indexes in creation
order, then FOREIGN KEY triggers; the same order is kept here. Violations the
PostgreSQL repository translates become the same domain errors; violations it lets
through untranslated (HTTP 500) are raised as plain ``ValueError``s.
"""

import dataclasses
import re
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from app.core.errors import (
    AlreadyExistsError,
    EditConflictError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.inmemory._helpers import ilike_contains, paginate, utc_now
from app.repositories.inmemory.store import (
    CompanyRow,
    ContractRow,
    InMemoryStore,
    StoredFileRow,
)
from app.schemas.company_schemas import (
    CompanyRecord,
    ContractWithFileRecord,
    StoredFileRecord,
)

_COMPANY_UNIQUE_MAP: dict[str, tuple[str, dict[str, str]]] = {
    "companies_name_key": ("A company with this name already exists", {"field": "name"}),
    "contracts_number_key": (
        "A contract with this number already exists for this company",
        {"field": "number"},
    ),
}

_E164_RE = re.compile(r"\+[1-9][0-9]{1,14}")
_OPEN_SHIPMENT_STATUSES = frozenset({"planned", "in_progress"})

# Inline column CHECKs get PostgreSQL's generated ``<table>_<column>_check`` names.
_COMPANY_CHECKS: tuple[tuple[str, Callable[[CompanyRow], bool]], ...] = (
    ("companies_contact_address_check", lambda r: 1 <= len(r.contact_address) <= 500),
    ("companies_contact_email_check", lambda r: 3 <= len(r.contact_email) <= 254),
    ("companies_contact_name_check", lambda r: 1 <= len(r.contact_name) <= 100),
    ("companies_contact_phone_check", lambda r: _E164_RE.fullmatch(r.contact_phone) is not None),
    ("companies_name_check", lambda r: 1 <= len(r.name) <= 100),
    ("companies_version_check", lambda r: r.version >= 1),
)
_STORED_FILE_CHECKS: tuple[tuple[str, Callable[[StoredFileRow], bool]], ...] = (
    ("stored_files_content_type_check", lambda r: r.content_type == "application/pdf"),
    ("stored_files_original_name_check", lambda r: 1 <= len(r.original_name) <= 255),
    ("stored_files_size_bytes_check", lambda r: 1 <= r.size_bytes <= 10485760),
)
_CONTRACT_CHECKS: tuple[tuple[str, Callable[[ContractRow], bool]], ...] = (
    ("contracts_contractor_name_check", lambda r: 1 <= len(r.contractor_name) <= 100),
    ("contracts_dates_in_order", lambda r: r.ends_on is None or r.ends_on >= r.starts_on),
    ("contracts_number_check", lambda r: 1 <= len(r.number) <= 100),
    ("contracts_version_check", lambda r: r.version >= 1),
)


def _enforce_checks[R](row: R, checks: Sequence[tuple[str, Callable[[R], bool]]]) -> None:
    """Raise what ``translate_integrity_error`` raises for the first failing CHECK."""
    for constraint, passes in checks:
        if not passes(row):
            raise ValidationFailedError(
                "Database validation constraint failed", details={"constraint": constraint}
            )


def _unique_error(constraint: str) -> AlreadyExistsError:
    message, details = _COMPANY_UNIQUE_MAP[constraint]
    return AlreadyExistsError(message, details=dict(details))


def _fk_error(constraint: str) -> ValidationFailedError:
    return ValidationFailedError(
        "Referenced record does not exist or violates company isolation",
        details={"constraint": constraint},
    )


def _raw_unique_error(constraint: str) -> ValueError:
    """The untranslated UniqueViolation PostgreSQL surfaces for unmapped indexes (HTTP 500)."""
    return ValueError(f'duplicate key value violates unique constraint "{constraint}"')


def _contract_record(
    row: ContractRow, *, pdf_original_name: str, pdf_size_bytes: int
) -> ContractWithFileRecord:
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


class InMemoryCompanyRepository:
    """In-memory implementation of ``CompanyRepository`` for companies, contracts and
    stored files."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    # -- constraint helpers -------------------------------------------------------------

    def _check_company_name_unique(self, row: CompanyRow) -> None:
        """``companies_name_key``: UNIQUE INDEX on ``lower(name)``."""
        lowered = row.name.lower()
        for other in self._store.companies.values():
            if other.id != row.id and other.name.lower() == lowered:
                raise _unique_error("companies_name_key")

    def _check_contract_constraints(self, row: ContractRow, old: ContractRow | None) -> None:
        """CHECKs, then UNIQUE(company_id, number), UNIQUE(pdf_file_id), then the FKs.

        On UPDATE, PostgreSQL only re-checks a FOREIGN KEY whose columns changed.
        """
        _enforce_checks(row, _CONTRACT_CHECKS)
        for other in self._store.contracts.values():
            if other.id == row.id:
                continue
            if other.company_id == row.company_id and other.number == row.number:
                raise _unique_error("contracts_number_key")
        for other in self._store.contracts.values():
            if other.id != row.id and other.pdf_file_id == row.pdf_file_id:
                raise _raw_unique_error("contracts_pdf_file_key")
        if (old is None or old.company_id != row.company_id) and (
            row.company_id not in self._store.companies
        ):
            raise _fk_error("contracts_company_id_fkey")
        if (old is None or old.pdf_file_id != row.pdf_file_id) and (
            row.pdf_file_id not in self._store.stored_files
        ):
            raise _fk_error("contracts_pdf_file_id_fkey")

    # -- companies ------------------------------------------------------------------------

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
        rows = list(self._store.companies.values())
        if status == "active":
            rows = [row for row in rows if row.is_active]
        elif status == "inactive":
            rows = [row for row in rows if not row.is_active]

        if search is not None and search.strip():
            term = search.strip()
            contractor_match = {
                contract.company_id
                for contract in self._store.contracts.values()
                if ilike_contains(contract.contractor_name, term)
            }
            rows = [
                row
                for row in rows
                if ilike_contains(row.name, term)
                or ilike_contains(row.contact_name, term)
                or ilike_contains(row.contact_email, term)
                or ilike_contains(row.contact_phone, term)
                or row.id in contractor_match
            ]

        # ORDER BY is_active DESC, lower(name) ASC, id ASC
        rows.sort(key=lambda row: (not row.is_active, row.name.lower(), row.id))
        page_rows = paginate(rows, page=page, page_size=page_size)
        return [CompanyRecord.model_validate(row) for row in page_rows], len(rows)

    def count_active_trucks_by_company_ids(self, company_ids: Sequence[int]) -> dict[int, int]:
        """Return active (non-archived) truck counts per company ID (P003 rule 2)."""
        if not company_ids:
            return {}
        wanted = set(company_ids)
        counts = Counter(
            truck.company_id
            for truck in self._store.trucks.values()
            if truck.company_id in wanted and truck.archived_at is None
        )
        return dict(counts)

    def count_active_drivers_by_company_ids(self, company_ids: Sequence[int]) -> dict[int, int]:
        """Return active (non-archived) driver counts per company ID (P003 rule 2)."""
        if not company_ids:
            return {}
        wanted = set(company_ids)
        counts = Counter(
            driver.company_id
            for driver in self._store.drivers.values()
            if driver.company_id in wanted and driver.archived_at is None
        )
        return dict(counts)

    def count_active_devices_by_company_ids(self, company_ids: Sequence[int]) -> dict[int, int]:
        """Return active installed device counts per company ID (P003 rule 2)."""
        if not company_ids:
            return {}
        wanted = set(company_ids)
        counts = Counter(
            installation.company_id
            for installation in self._store.installations.values()
            if installation.company_id in wanted and installation.removed_on is None
        )
        return dict(counts)

    def count_active_shipments_by_company_ids(self, company_ids: Sequence[int]) -> dict[int, int]:
        """Return open (Planned + In Progress) shipment counts per company ID (P003 rule 2)."""
        if not company_ids:
            return {}
        wanted = set(company_ids)
        counts: Counter[int] = Counter()
        for shipment in self._store.shipments.values():
            if (
                shipment.company_id is not None
                and shipment.company_id in wanted
                and shipment.status in _OPEN_SHIPMENT_STATUSES
            ):
                counts[shipment.company_id] += 1
        return dict(counts)

    def get_company_by_id(self, company_id: int) -> CompanyRecord | None:
        """Lookup one company by ID."""
        row = self._store.companies.get(company_id)
        if row is None:
            return None
        return CompanyRecord.model_validate(row)

    def lock_company_for_share(self, company_id: int) -> CompanyRecord | None:
        """``FOR SHARE`` is a no-op in RAM; returns the same row the locking SELECT would."""
        return self.get_company_by_id(company_id)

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
        """Insert a company (maps duplicate name to ALREADY_EXISTS)."""
        now = utc_now()
        row = CompanyRow(
            id=self._store.next_id("companies"),
            name=name,
            contract_signed_on=contract_signed_on,
            contract_starts_on=contract_starts_on,
            contact_name=contact_name,
            contact_phone=contact_phone,
            contact_email=contact_email,
            contact_address=contact_address,
            created_at=now,
            updated_at=now,
            is_active=is_active,
        )
        _enforce_checks(row, _COMPANY_CHECKS)
        self._check_company_name_unique(row)
        self._store.companies[row.id] = row
        return CompanyRecord.model_validate(row)

    def update_company(
        self, *, company_id: int, expected_version: int, updates: dict[str, Any], now: datetime
    ) -> CompanyRecord:
        """Update a company with optimistic ``version`` locking and explicit ``updated_at``."""
        row = self._store.companies.get(company_id)
        if row is None:
            raise NotFoundError("Company not found")
        if row.version != expected_version:
            raise EditConflictError()
        updated = dataclasses.replace(row, **updates, version=row.version + 1, updated_at=now)
        _enforce_checks(updated, _COMPANY_CHECKS)
        self._check_company_name_unique(updated)
        self._store.companies[company_id] = updated
        return CompanyRecord.model_validate(updated)

    # -- stored files ---------------------------------------------------------------------

    def create_stored_file(
        self,
        *,
        file_id: UUID,
        original_name: str,
        content_type: str,
        size_bytes: int,
        uploaded_by: int,
    ) -> StoredFileRecord:
        """Insert uploaded PDF metadata into ``stored_files``."""
        row = StoredFileRow(
            id=file_id,
            original_name=original_name,
            content_type=content_type,
            size_bytes=size_bytes,
            uploaded_by=uploaded_by,
            uploaded_at=utc_now(),
        )
        _enforce_checks(row, _STORED_FILE_CHECKS)
        if file_id in self._store.stored_files:
            raise _raw_unique_error("stored_files_pkey")
        if uploaded_by not in self._store.admin_users:
            raise _fk_error("stored_files_uploaded_by_fkey")
        self._store.stored_files[file_id] = row
        return StoredFileRecord.model_validate(row)

    def get_stored_file_by_id(self, file_id: UUID) -> StoredFileRecord | None:
        """Lookup one stored_files row by UUID."""
        row = self._store.stored_files.get(file_id)
        if row is None:
            return None
        return StoredFileRecord.model_validate(row)

    # -- contracts ------------------------------------------------------------------------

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
        """Insert a contract (maps duplicate number to ALREADY_EXISTS)."""
        now = utc_now()
        row = ContractRow(
            id=self._store.next_id("contracts"),
            company_id=company_id,
            number=number,
            contractor_name=contractor_name,
            signed_on=signed_on,
            starts_on=starts_on,
            ends_on=ends_on,
            pdf_file_id=pdf_file_id,
            created_at=now,
            updated_at=now,
        )
        self._check_contract_constraints(row, None)
        self._store.contracts[row.id] = row
        return _contract_record(
            row, pdf_original_name=pdf_original_name, pdf_size_bytes=pdf_size_bytes
        )

    def list_contracts(
        self, *, company_id: int, page: int = 1, page_size: int = 25
    ) -> tuple[list[ContractWithFileRecord], int]:
        """List one company's contracts newest-first (``signed_on DESC, id DESC``)."""
        contracts = [c for c in self._store.contracts.values() if c.company_id == company_id]
        total = len(contracts)
        # INNER JOIN stored_files ON contracts.pdf_file_id = stored_files.id
        joined = [
            (contract, self._store.stored_files[contract.pdf_file_id])
            for contract in contracts
            if contract.pdf_file_id in self._store.stored_files
        ]
        joined.sort(key=lambda pair: (pair[0].signed_on, pair[0].id), reverse=True)
        items = [
            _contract_record(
                contract,
                pdf_original_name=stored_file.original_name,
                pdf_size_bytes=stored_file.size_bytes,
            )
            for contract, stored_file in paginate(joined, page=page, page_size=page_size)
        ]
        return items, total

    def get_contract_for_company(
        self, *, company_id: int, contract_id: int
    ) -> tuple[ContractWithFileRecord, StoredFileRecord] | None:
        """Fetch a contract + stored PDF metadata strictly scoped to ``company_id``."""
        contract = self._store.contracts.get(contract_id)
        if contract is None or contract.company_id != company_id:
            return None
        stored_file = self._store.stored_files.get(contract.pdf_file_id)
        if stored_file is None:
            return None
        file_dto = StoredFileRecord.model_validate(stored_file)
        contract_dto = _contract_record(
            contract,
            pdf_original_name=file_dto.original_name,
            pdf_size_bytes=file_dto.size_bytes,
        )
        return contract_dto, file_dto

    def lock_contract_for_update(
        self, *, company_id: int, contract_id: int
    ) -> ContractWithFileRecord | None:
        """``FOR UPDATE`` is a no-op in RAM; returns the same record the locking SELECT would."""
        contract = self._store.contracts.get(contract_id)
        if contract is None or contract.company_id != company_id:
            return None
        stored_file = self._store.stored_files[contract.pdf_file_id]
        return _contract_record(
            contract,
            pdf_original_name=stored_file.original_name,
            pdf_size_bytes=stored_file.size_bytes,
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
        row = self._store.contracts.get(contract_id)
        if row is None or row.company_id != company_id:
            raise NotFoundError("Contract not found")
        if row.version != expected_version:
            raise EditConflictError()
        updated = dataclasses.replace(row, **updates, version=row.version + 1, updated_at=now)
        self._check_contract_constraints(updated, row)
        self._store.contracts[contract_id] = updated

        refreshed = self.get_contract_for_company(company_id=company_id, contract_id=contract_id)
        assert refreshed is not None
        return refreshed[0]
