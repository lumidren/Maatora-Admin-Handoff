"""In-memory implementations of all 10 Maatora Repository Protocols."""

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.errors import (
    AlreadyBookedError,
    AlreadyExistsError,
    DeviceInstalledError,
    EditConflictError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.inmemory.store import (
    AlertRow,
    ContractRow,
    DeviceRow,
    InMemoryStore,
    PurchaseRow,
    ShipmentRow,
    SubscriptionRow,
    TelemetryRow,
)
from app.schemas.activity_schemas import (
    CAIRO_TZ,
    ActivityEntryCreate,
    ActivityFilterOptions,
    ActivityLogQuery,
    ActivityLogRecord,
    AdminFilterOption,
    CompanyFilterOption,
)
from app.schemas.activity_stats_schemas import (
    ActivityStatsResponse,
    DailyShipmentStats,
    ShipmentStatusCounts,
)
from app.schemas.alert_schemas import AlertRecord, AlertStatusFilter
from app.schemas.auth_schemas import AdminUserRecord, SignInAttemptRecord
from app.schemas.company_schemas import (
    CompanyRecord,
    ContractWithFileRecord,
    StoredFileRecord,
    SubscriptionResponse,
)
from app.schemas.driver_schemas import DriverRecord
from app.schemas.installation_schemas import (
    CompanyDeviceInstallationRecord,
    InstallationEndReason,
    InstallationRecord,
)
from app.schemas.live_schemas import (
    ActiveInstalledDeviceRecord,
    ActiveTelemetryTarget,
    LiveDeviceSummary,
    LiveTelemetryPayload,
    TelemetryReadingCreate,
)
from app.schemas.plate import normalize_plate
from app.schemas.shipment_schemas import (
    OpenShipmentSummary,
    ShipmentRecord,
    ShipmentStatus,
    ShipmentStatusFilter,
)
from app.schemas.stock_schemas import DeviceRecord, DeviceStatus, PurchaseRecord
from app.schemas.truck_schemas import TruckRecord


def _paginate[T](items: list[T], *, page: int, page_size: int) -> tuple[list[T], int]:
    total = len(items)
    start = (page - 1) * page_size
    return items[start : start + page_size], total


def _phone_digits(raw: str) -> str:
    return "".join(ch for ch in raw if ch.isdigit())


class InMemoryAdminRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def get_by_id(self, admin_id: int) -> AdminUserRecord | None:
        with self._store.lock:
            return self._store.admins.get(admin_id)

    def get_by_email(self, email: str) -> AdminUserRecord | None:
        target = email.strip().lower()
        with self._store.lock:
            for admin in self._store.admins.values():
                if admin.email.lower() == target:
                    return admin
            return None

    def list_all(self) -> list[AdminUserRecord]:
        with self._store.lock:
            return sorted(self._store.admins.values(), key=lambda a: a.id)

    def create_admin(self, *, full_name: str, email: str, password_hash: str) -> AdminUserRecord:
        now = datetime.now(UTC)
        normalized = email.strip().lower()
        with self._store.lock:
            if any(a.email.lower() == normalized for a in self._store.admins.values()):
                raise AlreadyExistsError(f"An admin with email {normalized} already exists")
            admin_id = self._store.next_id("admins")
            record = AdminUserRecord(
                id=admin_id,
                full_name=full_name,
                email=normalized,
                password_hash=password_hash,
                is_active=True,
                password_changed_at=None,
                created_at=now,
                updated_at=now,
            )
            self._store.admins[admin_id] = record
            return record

    def set_password(
        self, *, admin_id: int, password_hash: str, changed_at: datetime
    ) -> AdminUserRecord:
        with self._store.lock:
            existing = self._store.admins.get(admin_id)
            if existing is None:
                raise NotFoundError("Admin not found")
            updated = existing.model_copy(
                update={
                    "password_hash": password_hash,
                    "password_changed_at": changed_at,
                    "updated_at": changed_at,
                }
            )
            self._store.admins[admin_id] = updated
            return updated

    def deactivate_admin(self, *, admin_id: int, updated_at: datetime) -> AdminUserRecord:
        with self._store.lock:
            existing = self._store.admins.get(admin_id)
            if existing is None:
                raise NotFoundError("Admin not found")
            updated = existing.model_copy(update={"is_active": False, "updated_at": updated_at})
            self._store.admins[admin_id] = updated
            return updated

    def get_sign_in_attempt(self, email: str) -> SignInAttemptRecord | None:
        with self._store.lock:
            return self._store.sign_in_attempts.get(email.strip().lower())

    def record_failed_attempt(
        self, *, email: str, failed_count: int, locked_until: datetime | None, now: datetime
    ) -> SignInAttemptRecord:
        key = email.strip().lower()
        with self._store.lock:
            rec = SignInAttemptRecord(
                email=key,
                failed_count=failed_count,
                locked_until=locked_until,
                updated_at=now,
            )
            self._store.sign_in_attempts[key] = rec
            return rec

    def reset_sign_in_attempts(self, email: str) -> None:
        with self._store.lock:
            self._store.sign_in_attempts.pop(email.strip().lower(), None)

    def revoke_token(self, *, jti: UUID, expires_at: datetime) -> None:
        with self._store.lock:
            self._store.revoked_tokens[jti] = expires_at

    def is_token_revoked(self, jti: UUID) -> bool:
        with self._store.lock:
            return jti in self._store.revoked_tokens

    def prune_revoked_tokens(self, *, before: datetime) -> int:
        with self._store.lock:
            expired = [jti for jti, exp in self._store.revoked_tokens.items() if exp < before]
            for jti in expired:
                del self._store.revoked_tokens[jti]
            return len(expired)


class InMemoryActivityRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def append_chained(
        self,
        *,
        entry: ActivityEntryCreate,
        occurred_at: datetime,
        genesis_hash: str,
        compute_hash: Callable[[str], str],
    ) -> ActivityLogRecord:
        with self._store.lock:
            prev_hash = (
                self._store.activity_logs[-1].hash if self._store.activity_logs else genesis_hash
            )
            entry_hash = compute_hash(prev_hash)
            row_id = self._store.next_id("activity_log")
            rec = ActivityLogRecord(
                id=row_id,
                occurred_at=occurred_at,
                admin_id=entry.admin_id,
                action=entry.action,
                record_type=entry.record_type,
                record_id=entry.record_id,
                company_id=entry.company_id,
                details=dict(entry.details),
                prev_hash=prev_hash,
                hash=entry_hash,
            )
            self._store.activity_logs.append(rec)
            return rec

    def list_all_ordered(self) -> list[ActivityLogRecord]:
        with self._store.lock:
            return list(self._store.activity_logs)

    def query(
        self,
        query: ActivityLogQuery,
    ) -> tuple[list[ActivityLogRecord], int, ActivityFilterOptions]:
        with self._store.lock:
            rows = list(reversed(self._store.activity_logs))
            if query.admin_id is not None:
                rows = [r for r in rows if r.admin_id == query.admin_id]
            if query.action is not None:
                rows = [r for r in rows if r.action == query.action]
            if query.company_id is not None:
                rows = [r for r in rows if r.company_id == query.company_id]
            if query.from_ts is not None:
                rows = [r for r in rows if r.occurred_at >= query.from_ts]
            if query.to_ts is not None:
                if query.to_exclusive:
                    rows = [r for r in rows if r.occurred_at < query.to_ts]
                else:
                    rows = [r for r in rows if r.occurred_at <= query.to_ts]

            page_rows, total = _paginate(rows, page=query.page, page_size=query.page_size)
            admins = [
                AdminFilterOption(id=a.id, full_name=a.full_name)
                for a in sorted(self._store.admins.values(), key=lambda x: x.full_name.lower())
            ]
            companies = [
                CompanyFilterOption(id=c.id, name=c.name)
                for c in sorted(self._store.companies.values(), key=lambda x: x.name.lower())
            ]
            actions = sorted({r.action for r in self._store.activity_logs})
            options = ActivityFilterOptions(admins=admins, companies=companies, actions=actions)
            return page_rows, total, options


class InMemoryCompanyRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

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
        now: datetime,
    ) -> CompanyRecord:
        with self._store.lock:
            if any(c.name.lower() == name.lower() for c in self._store.companies.values()):
                raise AlreadyExistsError(f"Company '{name}' already exists")
            cid = self._store.next_id("companies")
            rec = CompanyRecord(
                id=cid,
                name=name,
                contract_signed_on=contract_signed_on,
                contract_starts_on=contract_starts_on,
                contact_name=contact_name,
                contact_phone=contact_phone,
                contact_email=contact_email,
                contact_address=contact_address,
                is_active=is_active,
                version=1,
                created_at=now,
                updated_at=now,
            )
            self._store.companies[cid] = rec
            return rec

    def get_by_id(self, company_id: int) -> CompanyRecord | None:
        with self._store.lock:
            return self._store.companies.get(company_id)

    def list_companies(
        self,
        *,
        search: str | None,
        status: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[CompanyRecord], int]:
        with self._store.lock:
            rows = sorted(self._store.companies.values(), key=lambda c: c.name.lower())
            if status == "active":
                rows = [c for c in rows if c.is_active]
            elif status == "inactive":
                rows = [c for c in rows if not c.is_active]
            if search:
                needle = search.lower()
                rows = [
                    c
                    for c in rows
                    if needle in c.name.lower()
                    or needle in c.contact_name.lower()
                    or needle in c.contact_email.lower()
                ]
            return _paginate(rows, page=page, page_size=page_size)

    def update_company(
        self,
        *,
        company_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> CompanyRecord:
        with self._store.lock:
            existing = self._store.companies.get(company_id)
            if existing is None:
                raise NotFoundError("Company not found")
            if existing.version != expected_version:
                raise EditConflictError()
            new_name = updates.get("name")
            if isinstance(new_name, str) and any(
                c.id != company_id and c.name.lower() == new_name.lower()
                for c in self._store.companies.values()
            ):
                raise AlreadyExistsError(f"Company '{new_name}' already exists")
            updated = existing.model_copy(
                update={**updates, "version": existing.version + 1, "updated_at": now}
            )
            self._store.companies[company_id] = updated
            return updated

    def get_summary_counts(
        self, company_ids: Sequence[int]
    ) -> dict[int, tuple[int, int, int, int]]:
        with self._store.lock:
            result: dict[int, tuple[int, int, int, int]] = {}
            for cid in company_ids:
                trucks_count = sum(
                    1
                    for t in self._store.trucks.values()
                    if t.company_id == cid and t.archived_at is None
                )
                drivers_count = sum(
                    1
                    for d in self._store.drivers.values()
                    if d.company_id == cid and d.archived_at is None
                )
                devices_count = sum(
                    1
                    for inst in self._store.installations.values()
                    if inst.company_id == cid and inst.removed_at is None
                )
                active_shipments = sum(
                    1
                    for s in self._store.shipments.values()
                    if s.company_id == cid and s.status in {"planned", "in_progress"}
                )
                result[cid] = (trucks_count, drivers_count, devices_count, active_shipments)
            return result

    def save_stored_file(
        self,
        *,
        file_id: UUID,
        original_name: str,
        content_type: str,
        size_bytes: int,
        uploaded_by: int,
        uploaded_at: datetime,
    ) -> StoredFileRecord:
        with self._store.lock:
            rec = StoredFileRecord(
                id=file_id,
                original_name=original_name,
                content_type=content_type,
                size_bytes=size_bytes,
                uploaded_by=uploaded_by,
                uploaded_at=uploaded_at,
            )
            self._store.stored_files[file_id] = rec
            return rec

    def get_stored_file(self, file_id: UUID) -> StoredFileRecord | None:
        with self._store.lock:
            return self._store.stored_files.get(file_id)

    def delete_stored_file(self, file_id: UUID) -> None:
        with self._store.lock:
            self._store.stored_files.pop(file_id, None)

    def _to_contract_record(self, row: ContractRow) -> ContractWithFileRecord:
        f = self._store.stored_files[row.pdf_file_id]
        return ContractWithFileRecord(
            id=row.id,
            company_id=row.company_id,
            number=row.number,
            contractor_name=row.contractor_name,
            signed_on=row.signed_on,
            starts_on=row.starts_on,
            ends_on=row.ends_on,
            pdf_file_id=row.pdf_file_id,
            pdf_original_name=f.original_name,
            pdf_size_bytes=f.size_bytes,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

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
        now: datetime,
    ) -> ContractWithFileRecord:
        with self._store.lock:
            if company_id not in self._store.companies:
                raise NotFoundError("Company not found")
            if any(
                c.company_id == company_id and c.number.lower() == number.lower()
                for c in self._store.contracts.values()
            ):
                raise AlreadyExistsError(f"Contract number '{number}' already exists")
            contract_id = self._store.next_id("contracts")
            row = ContractRow(
                id=contract_id,
                company_id=company_id,
                number=number,
                contractor_name=contractor_name,
                signed_on=signed_on,
                starts_on=starts_on,
                ends_on=ends_on,
                pdf_file_id=pdf_file_id,
                version=1,
                created_at=now,
                updated_at=now,
            )
            self._store.contracts[contract_id] = row
            return self._to_contract_record(row)

    def list_contracts(self, company_id: int) -> list[ContractWithFileRecord]:
        with self._store.lock:
            rows = [c for c in self._store.contracts.values() if c.company_id == company_id]
            rows.sort(key=lambda c: (c.starts_on, c.id), reverse=True)
            return [self._to_contract_record(r) for r in rows]

    def get_contract(self, *, company_id: int, contract_id: int) -> ContractWithFileRecord | None:
        with self._store.lock:
            row = self._store.contracts.get(contract_id)
            if row is None or row.company_id != company_id:
                return None
            return self._to_contract_record(row)

    def update_contract(
        self,
        *,
        company_id: int,
        contract_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> ContractWithFileRecord:
        with self._store.lock:
            row = self._store.contracts.get(contract_id)
            if row is None or row.company_id != company_id:
                raise NotFoundError("Contract not found")
            if row.version != expected_version:
                raise EditConflictError()
            new_number = updates.get("number")
            if isinstance(new_number, str) and any(
                c.id != contract_id
                and c.company_id == company_id
                and c.number.lower() == new_number.lower()
                for c in self._store.contracts.values()
            ):
                raise AlreadyExistsError(f"Contract number '{new_number}' already exists")
            for k, v in updates.items():
                setattr(row, k, v)
            row.version += 1
            row.updated_at = now
            return self._to_contract_record(row)

    def list_subscriptions(self, company_id: int) -> list[SubscriptionResponse]:
        with self._store.lock:
            rows = [s for s in self._store.subscriptions.values() if s.company_id == company_id]
            rows.sort(key=lambda s: (s.ends_on is not None, -s.id))
            out: list[SubscriptionResponse] = []
            for s in rows:
                dev = self._store.devices[s.device_id]
                purchase = self._store.purchases[dev.purchase_id]
                truck = self._store.trucks[s.truck_id]
                out.append(
                    SubscriptionResponse(
                        id=s.id,
                        company_id=s.company_id,
                        installation_id=s.installation_id,
                        device_id=s.device_id,
                        device_code=dev.code,
                        device_model=purchase.model,
                        truck_id=s.truck_id,
                        truck_plate=truck.plate,
                        starts_on=s.starts_on,
                        ends_on=s.ends_on,
                        monthly_amount=s.monthly_amount,
                        currency=s.currency,
                    )
                )
            return out


class InMemoryTruckRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def create_truck(
        self,
        *,
        company_id: int,
        plate: str,
        model: str | None,
        note: str | None,
        now: datetime,
    ) -> TruckRecord:
        with self._store.lock:
            if company_id not in self._store.companies:
                raise NotFoundError("Company not found")
            if any(t.plate == plate and t.archived_at is None for t in self._store.trucks.values()):
                raise AlreadyExistsError(f"An active truck with plate {plate} already exists")
            tid = self._store.next_id("trucks")
            rec = TruckRecord(
                id=tid,
                company_id=company_id,
                plate=plate,
                model=model,
                note=note,
                archived_at=None,
                archived_by=None,
                version=1,
                created_at=now,
                updated_at=now,
            )
            self._store.trucks[tid] = rec
            return rec

    def get_by_id(self, *, company_id: int, truck_id: int) -> TruckRecord | None:
        with self._store.lock:
            rec = self._store.trucks.get(truck_id)
            if rec is None or rec.company_id != company_id:
                return None
            return rec

    def get_by_id_any_company(self, truck_id: int) -> TruckRecord | None:
        with self._store.lock:
            return self._store.trucks.get(truck_id)

    def list_trucks(
        self,
        *,
        company_id: int,
        search: str | None,
        include_archived: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[TruckRecord], int]:
        with self._store.lock:
            rows = [t for t in self._store.trucks.values() if t.company_id == company_id]
            if not include_archived:
                rows = [t for t in rows if t.archived_at is None]
            if search:
                norm_q = normalize_plate(search)
                low_q = search.lower()
                rows = [
                    t
                    for t in rows
                    if (norm_q and norm_q in t.plate)
                    or low_q in (t.model or "").lower()
                    or low_q in (t.note or "").lower()
                ]
            rows.sort(key=lambda t: (t.archived_at is not None, t.plate))
            return _paginate(rows, page=page, page_size=page_size)

    def update_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> TruckRecord:
        with self._store.lock:
            existing = self._store.trucks.get(truck_id)
            if existing is None or existing.company_id != company_id:
                raise NotFoundError("Truck not found")
            if existing.version != expected_version:
                raise EditConflictError()
            new_plate = updates.get("plate")
            if (
                isinstance(new_plate, str)
                and existing.archived_at is None
                and any(
                    t.id != truck_id and t.plate == new_plate and t.archived_at is None
                    for t in self._store.trucks.values()
                )
            ):
                raise AlreadyExistsError(f"An active truck with plate {new_plate} already exists")
            updated = existing.model_copy(
                update={**updates, "version": existing.version + 1, "updated_at": now}
            )
            self._store.trucks[truck_id] = updated
            return updated

    def archive_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        admin_id: int,
        now: datetime,
    ) -> TruckRecord:
        with self._store.lock:
            existing = self._store.trucks.get(truck_id)
            if existing is None or existing.company_id != company_id:
                raise NotFoundError("Truck not found")
            if existing.version != expected_version:
                raise EditConflictError()
            updated = existing.model_copy(
                update={
                    "archived_at": now,
                    "archived_by": admin_id,
                    "version": existing.version + 1,
                    "updated_at": now,
                }
            )
            self._store.trucks[truck_id] = updated
            return updated

    def restore_truck(
        self,
        *,
        company_id: int,
        truck_id: int,
        expected_version: int,
        now: datetime,
    ) -> TruckRecord:
        with self._store.lock:
            existing = self._store.trucks.get(truck_id)
            if existing is None or existing.company_id != company_id:
                raise NotFoundError("Truck not found")
            if existing.version != expected_version:
                raise EditConflictError()
            if any(
                t.id != truck_id and t.plate == existing.plate and t.archived_at is None
                for t in self._store.trucks.values()
            ):
                raise AlreadyExistsError(
                    f"An active truck with plate {existing.plate} already exists"
                )
            updated = existing.model_copy(
                update={
                    "archived_at": None,
                    "archived_by": None,
                    "version": existing.version + 1,
                    "updated_at": now,
                }
            )
            self._store.trucks[truck_id] = updated
            return updated

    def purge_archived_before(self, *, cutoff: datetime) -> list[TruckRecord]:
        with self._store.lock:
            to_delete: list[TruckRecord] = []
            for t in list(self._store.trucks.values()):
                if t.archived_at is None or t.archived_at >= cutoff:
                    continue
                has_installs = any(i.truck_id == t.id for i in self._store.installations.values())
                has_shipments = any(s.truck_id == t.id for s in self._store.shipments.values())
                if has_installs or has_shipments:
                    continue
                del self._store.trucks[t.id]
                to_delete.append(t)
            return to_delete


class InMemoryDriverRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def create_driver(
        self,
        *,
        company_id: int,
        full_name: str,
        phone: str,
        now: datetime,
    ) -> DriverRecord:
        with self._store.lock:
            if company_id not in self._store.companies:
                raise NotFoundError("Company not found")
            if any(
                d.company_id == company_id and d.phone == phone and d.archived_at is None
                for d in self._store.drivers.values()
            ):
                raise AlreadyExistsError(
                    f"An active driver with phone {phone} already exists in this company"
                )
            did = self._store.next_id("drivers")
            rec = DriverRecord(
                id=did,
                company_id=company_id,
                full_name=full_name,
                phone=phone,
                archived_at=None,
                archived_by=None,
                version=1,
                created_at=now,
                updated_at=now,
            )
            self._store.drivers[did] = rec
            return rec

    def get_by_id(self, *, company_id: int, driver_id: int) -> DriverRecord | None:
        with self._store.lock:
            rec = self._store.drivers.get(driver_id)
            if rec is None or rec.company_id != company_id:
                return None
            return rec

    def list_drivers(
        self,
        *,
        company_id: int,
        search: str | None,
        include_archived: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[DriverRecord], int]:
        with self._store.lock:
            rows = [d for d in self._store.drivers.values() if d.company_id == company_id]
            if not include_archived:
                rows = [d for d in rows if d.archived_at is None]
            if search:
                low_q = search.lower()
                digits_q = _phone_digits(search)
                if digits_q.startswith("0020"):
                    digits_q = digits_q[2:]
                elif digits_q.startswith("0") and len(digits_q) > 1:
                    digits_q = "20" + digits_q[1:]
                rows = [
                    d
                    for d in rows
                    if low_q in d.full_name.lower()
                    or low_q in d.phone.lower()
                    or (digits_q and digits_q in _phone_digits(d.phone))
                ]
            rows.sort(key=lambda d: (d.archived_at is not None, d.full_name.lower()))
            return _paginate(rows, page=page, page_size=page_size)

    def update_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DriverRecord:
        with self._store.lock:
            existing = self._store.drivers.get(driver_id)
            if existing is None or existing.company_id != company_id:
                raise NotFoundError("Driver not found")
            if existing.version != expected_version:
                raise EditConflictError()
            new_phone = updates.get("phone")
            if (
                isinstance(new_phone, str)
                and existing.archived_at is None
                and any(
                    d.id != driver_id
                    and d.company_id == company_id
                    and d.phone == new_phone
                    and d.archived_at is None
                    for d in self._store.drivers.values()
                )
            ):
                raise AlreadyExistsError(
                    f"An active driver with phone {new_phone} already exists in this company"
                )
            updated = existing.model_copy(
                update={**updates, "version": existing.version + 1, "updated_at": now}
            )
            self._store.drivers[driver_id] = updated
            return updated

    def archive_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        admin_id: int,
        now: datetime,
    ) -> DriverRecord:
        with self._store.lock:
            existing = self._store.drivers.get(driver_id)
            if existing is None or existing.company_id != company_id:
                raise NotFoundError("Driver not found")
            if existing.version != expected_version:
                raise EditConflictError()
            updated = existing.model_copy(
                update={
                    "archived_at": now,
                    "archived_by": admin_id,
                    "version": existing.version + 1,
                    "updated_at": now,
                }
            )
            self._store.drivers[driver_id] = updated
            return updated

    def restore_driver(
        self,
        *,
        company_id: int,
        driver_id: int,
        expected_version: int,
        now: datetime,
    ) -> DriverRecord:
        with self._store.lock:
            existing = self._store.drivers.get(driver_id)
            if existing is None or existing.company_id != company_id:
                raise NotFoundError("Driver not found")
            if existing.version != expected_version:
                raise EditConflictError()
            if any(
                d.id != driver_id
                and d.company_id == company_id
                and d.phone == existing.phone
                and d.archived_at is None
                for d in self._store.drivers.values()
            ):
                raise AlreadyExistsError(
                    f"An active driver with phone {existing.phone} already exists in this company"
                )
            updated = existing.model_copy(
                update={
                    "archived_at": None,
                    "archived_by": None,
                    "version": existing.version + 1,
                    "updated_at": now,
                }
            )
            self._store.drivers[driver_id] = updated
            return updated

    def purge_archived_before(self, *, cutoff: datetime) -> list[DriverRecord]:
        with self._store.lock:
            to_delete: list[DriverRecord] = []
            for d in list(self._store.drivers.values()):
                if d.archived_at is None or d.archived_at >= cutoff:
                    continue
                if any(s.driver_id == d.id for s in self._store.shipments.values()):
                    continue
                del self._store.drivers[d.id]
                to_delete.append(d)
            return to_delete


class InMemoryStockRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _to_purchase_record(self, row: PurchaseRow) -> PurchaseRecord:
        registered_count = sum(1 for d in self._store.devices.values() if d.purchase_id == row.id)
        receipt = self._store.stored_files.get(row.receipt_file_id) if row.receipt_file_id else None
        return PurchaseRecord(
            id=row.id,
            purchased_on=row.purchased_on,
            model=row.model,
            quantity=row.quantity,
            registered_count=registered_count,
            bought_by=row.bought_by,
            received_by=row.received_by,
            supplier=row.supplier,
            total_cost=row.total_cost,
            currency=row.currency,
            receipt_file_id=row.receipt_file_id,
            receipt_original_name=receipt.original_name if receipt else None,
            receipt_size_bytes=receipt.size_bytes if receipt else None,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _to_device_record(self, row: DeviceRow) -> DeviceRecord:
        purchase = self._store.purchases[row.purchase_id]
        active_inst = next(
            (
                inst
                for inst in self._store.installations.values()
                if inst.device_id == row.id and inst.removed_at is None
            ),
            None,
        )
        company_id: int | None = None
        company_name: str | None = None
        truck_id: int | None = None
        truck_plate: str | None = None
        if active_inst is not None:
            company_id = active_inst.company_id
            company = self._store.companies.get(active_inst.company_id)
            company_name = company.name if company else None
            truck_id = active_inst.truck_id
            truck = self._store.trucks.get(active_inst.truck_id)
            truck_plate = truck.plate if truck else None
        return DeviceRecord(
            id=row.id,
            code=row.code,
            serial_number=row.serial_number,
            purchase_id=row.purchase_id,
            model=purchase.model,
            purchased_on=purchase.purchased_on,
            purchase_quantity=purchase.quantity,
            status=row.status,
            fault_on=row.fault_on,
            fault_note=row.fault_note,
            archived_at=row.archived_at,
            archived_by=row.archived_by,
            company_id=company_id,
            company_name=company_name,
            truck_id=truck_id,
            truck_plate=truck_plate,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def create_purchase(
        self,
        *,
        purchased_on: date,
        model: str,
        quantity: int,
        bought_by: str,
        received_by: str,
        supplier: str | None,
        total_cost: Decimal | None,
        receipt_file_id: UUID | None,
        now: datetime,
    ) -> PurchaseRecord:
        with self._store.lock:
            pid = self._store.next_id("purchases")
            row = PurchaseRow(
                id=pid,
                purchased_on=purchased_on,
                model=model,
                quantity=quantity,
                bought_by=bought_by,
                received_by=received_by,
                supplier=supplier,
                total_cost=total_cost,
                currency="EGP",
                receipt_file_id=receipt_file_id,
                version=1,
                created_at=now,
                updated_at=now,
            )
            self._store.purchases[pid] = row
            return self._to_purchase_record(row)

    def get_purchase(self, purchase_id: int) -> PurchaseRecord | None:
        with self._store.lock:
            row = self._store.purchases.get(purchase_id)
            return self._to_purchase_record(row) if row else None

    def list_purchases(
        self,
        *,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[PurchaseRecord], int]:
        with self._store.lock:
            rows = sorted(
                self._store.purchases.values(),
                key=lambda p: (p.purchased_on, p.id),
                reverse=True,
            )
            if search:
                low = search.lower()
                rows = [
                    p
                    for p in rows
                    if low in p.model.lower()
                    or low in p.bought_by.lower()
                    or low in p.received_by.lower()
                    or low in (p.supplier or "").lower()
                ]
            records = [self._to_purchase_record(r) for r in rows]
            return _paginate(records, page=page, page_size=page_size)

    def update_purchase(
        self,
        *,
        purchase_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> PurchaseRecord:
        with self._store.lock:
            row = self._store.purchases.get(purchase_id)
            if row is None:
                raise NotFoundError("Purchase not found")
            if row.version != expected_version:
                raise EditConflictError()
            for k, v in updates.items():
                setattr(row, k, v)
            row.version += 1
            row.updated_at = now
            return self._to_purchase_record(row)

    def create_device(
        self,
        *,
        purchase_id: int,
        code: str,
        serial_number: str,
        now: datetime,
    ) -> DeviceRecord:
        with self._store.lock:
            purchase = self._store.purchases.get(purchase_id)
            if purchase is None:
                raise NotFoundError("Purchase not found")
            registered = sum(
                1 for d in self._store.devices.values() if d.purchase_id == purchase_id
            )
            if registered >= purchase.quantity:
                raise ValidationFailedError(
                    f"Purchase batch is full ({registered}/{purchase.quantity})"
                )
            if any(d.code.lower() == code.lower() for d in self._store.devices.values()):
                raise AlreadyExistsError(f"Device code '{code}' already exists")
            if any(
                d.serial_number.lower() == serial_number.lower()
                for d in self._store.devices.values()
            ):
                raise AlreadyExistsError(f"Serial number '{serial_number}' already exists")
            did = self._store.next_id("devices")
            row = DeviceRow(
                id=did,
                purchase_id=purchase_id,
                code=code,
                serial_number=serial_number,
                status="in_stock",
                fault_on=None,
                fault_note=None,
                archived_at=None,
                archived_by=None,
                version=1,
                created_at=now,
                updated_at=now,
            )
            self._store.devices[did] = row
            return self._to_device_record(row)

    def get_device(self, device_id: int) -> DeviceRecord | None:
        with self._store.lock:
            row = self._store.devices.get(device_id)
            return self._to_device_record(row) if row else None

    def list_devices(
        self,
        *,
        status: DeviceStatus | None,
        include_archived: bool,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[DeviceRecord], int]:
        with self._store.lock:
            records = [self._to_device_record(r) for r in self._store.devices.values()]
            if status is not None:
                records = [r for r in records if r.status == status]
            elif not include_archived:
                records = [r for r in records if r.status != "archived"]
            if search:
                low = search.lower()
                records = [
                    r
                    for r in records
                    if low in r.code.lower()
                    or low in r.serial_number.lower()
                    or low in r.model.lower()
                    or low in (r.company_name or "").lower()
                    or low in (r.truck_plate or "").lower()
                ]
            records.sort(key=lambda r: r.code.lower())
            return _paginate(records, page=page, page_size=page_size)

    def update_device(
        self,
        *,
        device_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> DeviceRecord:
        with self._store.lock:
            row = self._store.devices.get(device_id)
            if row is None:
                raise NotFoundError("Device not found")
            if row.version != expected_version:
                raise EditConflictError()
            new_code = updates.get("code")
            if isinstance(new_code, str) and any(
                d.id != device_id and d.code.lower() == new_code.lower()
                for d in self._store.devices.values()
            ):
                raise AlreadyExistsError(f"Device code '{new_code}' already exists")
            new_sn = updates.get("serial_number")
            if isinstance(new_sn, str) and any(
                d.id != device_id and d.serial_number.lower() == new_sn.lower()
                for d in self._store.devices.values()
            ):
                raise AlreadyExistsError(f"Serial number '{new_sn}' already exists")
            for k, v in updates.items():
                setattr(row, k, v)
            row.version += 1
            row.updated_at = now
            return self._to_device_record(row)

    def set_device_status(
        self,
        *,
        device_id: int,
        status: DeviceStatus,
        fault_on: date | None,
        fault_note: str | None,
        archived_at: datetime | None,
        archived_by: int | None,
        now: datetime,
    ) -> DeviceRecord:
        with self._store.lock:
            row = self._store.devices.get(device_id)
            if row is None:
                raise NotFoundError("Device not found")
            row.status = status
            row.fault_on = fault_on
            row.fault_note = fault_note
            row.archived_at = archived_at
            row.archived_by = archived_by
            row.version += 1
            row.updated_at = now
            return self._to_device_record(row)


class InMemoryInstallationRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def create_installation(
        self,
        *,
        company_id: int,
        truck_id: int,
        device_id: int,
        installer_name: str,
        installer_phone: str,
        installed_on: date,
        now: datetime,
    ) -> InstallationRecord:
        with self._store.lock:
            truck = self._store.trucks.get(truck_id)
            if truck is None or truck.archived_at is not None or truck.company_id != company_id:
                raise NotFoundError("Active truck not found")
            dev = self._store.devices.get(device_id)
            if dev is None:
                raise NotFoundError("Device not found")
            if dev.status != "in_stock":
                raise DeviceInstalledError("Only in-stock devices can be installed")
            if any(
                i.device_id == device_id and i.removed_at is None
                for i in self._store.installations.values()
            ):
                raise DeviceInstalledError("This device is already installed in a truck")
            if any(
                i.truck_id == truck_id and i.removed_at is None
                for i in self._store.installations.values()
            ):
                raise DeviceInstalledError("This truck already has an installed device")
            inst_id = self._store.next_id("installations")
            rec = InstallationRecord(
                id=inst_id,
                company_id=company_id,
                truck_id=truck_id,
                device_id=device_id,
                installer_name=installer_name,
                installer_phone=installer_phone,
                installed_on=installed_on,
                end_reason=None,
                removed_on=None,
                removed_by_name=None,
                removed_by_phone=None,
                removed_at=None,
                created_at=now,
                updated_at=now,
            )
            self._store.installations[inst_id] = rec
            # Auto-create read-only subscription on installation (P007 / P004)
            sub_id = self._store.next_id("subscriptions")
            self._store.subscriptions[sub_id] = SubscriptionRow(
                id=sub_id,
                company_id=company_id,
                installation_id=inst_id,
                device_id=device_id,
                truck_id=truck_id,
                starts_on=installed_on,
                ends_on=None,
                monthly_amount=None,
                currency="EGP",
            )
            return rec

    def get_active_by_device(self, device_id: int) -> InstallationRecord | None:
        with self._store.lock:
            return next(
                (
                    i
                    for i in self._store.installations.values()
                    if i.device_id == device_id and i.removed_at is None
                ),
                None,
            )

    def get_active_by_truck(self, truck_id: int) -> InstallationRecord | None:
        with self._store.lock:
            return next(
                (
                    i
                    for i in self._store.installations.values()
                    if i.truck_id == truck_id and i.removed_at is None
                ),
                None,
            )

    def get_active_installed_device_for_truck(
        self, truck_id: int
    ) -> ActiveInstalledDeviceRecord | None:
        with self._store.lock:
            inst = self.get_active_by_truck(truck_id)
            if inst is None:
                return None
            dev = self._store.devices[inst.device_id]
            purchase = self._store.purchases[dev.purchase_id]
            return ActiveInstalledDeviceRecord(
                device=LiveDeviceSummary(
                    id=dev.id,
                    code=dev.code,
                    serial_number=dev.serial_number,
                    model=purchase.model,
                ),
                installed_at=inst.created_at,
            )

    def list_company_installations(
        self,
        *,
        company_id: int,
        active_only: bool,
        page: int,
        page_size: int,
    ) -> tuple[list[CompanyDeviceInstallationRecord], int]:
        with self._store.lock:
            rows = [i for i in self._store.installations.values() if i.company_id == company_id]
            if active_only:
                rows = [i for i in rows if i.removed_at is None]
            rows.sort(key=lambda i: (i.removed_at is not None, -i.id))
            out: list[CompanyDeviceInstallationRecord] = []
            for i in rows:
                truck = self._store.trucks[i.truck_id]
                dev = self._store.devices[i.device_id]
                purchase = self._store.purchases[dev.purchase_id]
                out.append(
                    CompanyDeviceInstallationRecord(
                        id=i.id,
                        company_id=i.company_id,
                        truck_id=i.truck_id,
                        truck_plate=truck.plate,
                        device_id=i.device_id,
                        device_code=dev.code,
                        device_serial_number=dev.serial_number,
                        device_model=purchase.model,
                        purchase_id=purchase.id,
                        purchased_on=purchase.purchased_on,
                        purchase_quantity=purchase.quantity,
                        device_status=dev.status,
                        installer_name=i.installer_name,
                        installer_phone=i.installer_phone,
                        installed_on=i.installed_on,
                        end_reason=i.end_reason,
                        removed_on=i.removed_on,
                        removed_by_name=i.removed_by_name,
                        removed_by_phone=i.removed_by_phone,
                        removed_at=i.removed_at,
                        created_at=i.created_at,
                        updated_at=i.updated_at,
                    )
                )
            return _paginate(out, page=page, page_size=page_size)

    def end_installation(
        self,
        *,
        installation_id: int,
        end_reason: InstallationEndReason,
        removed_on: date,
        removed_by_name: str,
        removed_by_phone: str,
        now: datetime,
    ) -> InstallationRecord:
        with self._store.lock:
            existing = self._store.installations.get(installation_id)
            if existing is None:
                raise NotFoundError("Installation not found")
            if existing.removed_at is not None:
                raise EditConflictError("Installation was already ended")
            updated = existing.model_copy(
                update={
                    "end_reason": end_reason,
                    "removed_on": removed_on,
                    "removed_by_name": removed_by_name,
                    "removed_by_phone": removed_by_phone,
                    "removed_at": now,
                    "updated_at": now,
                }
            )
            self._store.installations[installation_id] = updated
            for sub in self._store.subscriptions.values():
                if sub.installation_id == installation_id and sub.ends_on is None:
                    sub.ends_on = removed_on
            return updated

    def earliest_install_date_for_purchase(self, purchase_id: int) -> date | None:
        with self._store.lock:
            device_ids = {
                d.id for d in self._store.devices.values() if d.purchase_id == purchase_id
            }
            dates = [
                i.installed_on
                for i in self._store.installations.values()
                if i.device_id in device_ids
            ]
            return min(dates) if dates else None


class InMemoryAlertRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _to_record(self, row: AlertRow) -> AlertRecord:
        dev = self._store.devices[row.device_id]
        truck = self._store.trucks[row.truck_id]
        ack_admin = self._store.admins.get(row.acknowledged_by) if row.acknowledged_by else None
        return AlertRecord(
            id=row.id,
            company_id=row.company_id,
            installation_id=row.installation_id,
            device_id=row.device_id,
            device_code=dev.code,
            truck_id=row.truck_id,
            truck_plate=truck.plate,
            fault_on=row.fault_on,
            fault_note=row.fault_note,
            acknowledged_by=row.acknowledged_by,
            acknowledged_by_name=ack_admin.full_name if ack_admin else None,
            acknowledged_at=row.acknowledged_at,
            resolved_at=row.resolved_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def create_alert(
        self,
        *,
        company_id: int,
        installation_id: int,
        device_id: int,
        truck_id: int,
        fault_on: date,
        fault_note: str,
        now: datetime,
    ) -> AlertRecord:
        with self._store.lock:
            aid = self._store.next_id("alerts")
            row = AlertRow(
                id=aid,
                company_id=company_id,
                installation_id=installation_id,
                device_id=device_id,
                truck_id=truck_id,
                fault_on=fault_on,
                fault_note=fault_note,
                acknowledged_by=None,
                acknowledged_at=None,
                resolved_at=None,
                created_at=now,
                updated_at=now,
            )
            self._store.alerts[aid] = row
            return self._to_record(row)

    def get_by_id(self, alert_id: int) -> AlertRecord | None:
        with self._store.lock:
            row = self._store.alerts.get(alert_id)
            return self._to_record(row) if row else None

    def list_company_alerts(
        self,
        *,
        company_id: int,
        status: AlertStatusFilter,
        page: int,
        page_size: int,
    ) -> tuple[list[AlertRecord], int]:
        with self._store.lock:
            rows = [a for a in self._store.alerts.values() if a.company_id == company_id]
            if status == "open":
                rows = [a for a in rows if a.resolved_at is None]
            elif status == "resolved":
                rows = [a for a in rows if a.resolved_at is not None]
            rows.sort(key=lambda a: (a.resolved_at is not None, -a.id))
            return _paginate([self._to_record(r) for r in rows], page=page, page_size=page_size)

    def acknowledge_alert(
        self,
        *,
        alert_id: int,
        admin_id: int,
        now: datetime,
    ) -> AlertRecord:
        with self._store.lock:
            row = self._store.alerts.get(alert_id)
            if row is None:
                raise NotFoundError("Alert not found")
            if row.acknowledged_at is None:
                row.acknowledged_by = admin_id
                row.acknowledged_at = now
                row.updated_at = now
            return self._to_record(row)

    def resolve_open_alerts_for_device(self, *, device_id: int, now: datetime) -> int:
        with self._store.lock:
            count = 0
            for row in self._store.alerts.values():
                if row.device_id == device_id and row.resolved_at is None:
                    row.resolved_at = now
                    row.updated_at = now
                    count += 1
            return count


class InMemoryShipmentRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _to_record(self, row: ShipmentRow) -> ShipmentRecord:
        company = self._store.companies.get(row.company_id) if row.company_id else None
        truck = self._store.trucks.get(row.truck_id) if row.truck_id else None
        driver = self._store.drivers.get(row.driver_id) if row.driver_id else None
        cancelled_admin = self._store.admins.get(row.cancelled_by) if row.cancelled_by else None
        device_id: int | None = None
        device_code: str | None = None
        if truck is not None:
            active_inst = next(
                (
                    i
                    for i in self._store.installations.values()
                    if i.truck_id == truck.id and i.removed_at is None
                ),
                None,
            )
            if active_inst is not None:
                dev = self._store.devices.get(active_inst.device_id)
                if dev is not None:
                    device_id = dev.id
                    device_code = dev.code
        return ShipmentRecord(
            id=row.id,
            code=row.code,
            status=row.status,
            company_id=row.company_id,
            company_name=company.name if company else None,
            company_is_active=company.is_active if company else None,
            truck_id=row.truck_id,
            truck_plate=truck.plate if truck else None,
            truck_archived=(truck.archived_at is not None) if truck else None,
            driver_id=row.driver_id,
            driver_name=driver.full_name if driver else None,
            driver_archived=(driver.archived_at is not None) if driver else None,
            device_id=device_id,
            device_code=device_code,
            origin=row.origin,
            destination=row.destination,
            temp_min_c=row.temp_min_c,
            temp_max_c=row.temp_max_c,
            planned_start=row.planned_start,
            planned_end=row.planned_end,
            actual_start=row.actual_start,
            actual_end=row.actual_end,
            cancel_reason=row.cancel_reason,
            cancelled_by=row.cancelled_by,
            cancelled_by_name=cancelled_admin.full_name if cancelled_admin else None,
            cancelled_at=row.cancelled_at,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _assert_not_double_booked(
        self,
        *,
        status: ShipmentStatus,
        truck_id: int | None,
        driver_id: int | None,
        exclude_id: int | None = None,
    ) -> None:
        if status not in {"planned", "in_progress"}:
            return
        if truck_id is not None:
            blocker = self.find_open_shipment_for_truck(truck_id, exclude_shipment_id=exclude_id)
            if blocker is not None:
                label = "In Progress" if blocker.status == "in_progress" else "Planned"
                raise AlreadyBookedError(
                    f"Truck is already on {label} shipment {blocker.code}",
                    details={"shipment_id": blocker.id, "shipment_code": blocker.code},
                )
        if driver_id is not None:
            blocker = self.find_open_shipment_for_driver(driver_id, exclude_shipment_id=exclude_id)
            if blocker is not None:
                label = "In Progress" if blocker.status == "in_progress" else "Planned"
                raise AlreadyBookedError(
                    f"Driver is already on {label} shipment {blocker.code}",
                    details={"shipment_id": blocker.id, "shipment_code": blocker.code},
                )

    def create_shipment(
        self,
        *,
        status: ShipmentStatus,
        company_id: int | None,
        truck_id: int | None,
        driver_id: int | None,
        origin: str | None,
        destination: str | None,
        temp_min_c: Decimal | None,
        temp_max_c: Decimal | None,
        planned_start: datetime | None,
        planned_end: datetime | None,
        now: datetime,
    ) -> ShipmentRecord:
        with self._store.lock:
            self._assert_not_double_booked(status=status, truck_id=truck_id, driver_id=driver_id)
            sid = self._store.next_id("shipments")
            code_num = self._store.next_id("shipment_code_seq", start=101)
            row = ShipmentRow(
                id=sid,
                code=f"S-{code_num}",
                status=status,
                company_id=company_id,
                truck_id=truck_id,
                driver_id=driver_id,
                origin=origin,
                destination=destination,
                temp_min_c=temp_min_c,
                temp_max_c=temp_max_c,
                planned_start=planned_start,
                planned_end=planned_end,
                actual_start=None,
                actual_end=None,
                cancel_reason=None,
                cancelled_by=None,
                cancelled_at=None,
                version=1,
                created_at=now,
                updated_at=now,
            )
            self._store.shipments[sid] = row
            return self._to_record(row)

    def get_by_id(self, shipment_id: int) -> ShipmentRecord | None:
        with self._store.lock:
            row = self._store.shipments.get(shipment_id)
            return self._to_record(row) if row else None

    def list_shipments(
        self,
        *,
        company_id: int | None,
        status: ShipmentStatusFilter,
        search: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[ShipmentRecord], int]:
        with self._store.lock:
            records = [self._to_record(r) for r in self._store.shipments.values()]
            if company_id is not None:
                records = [r for r in records if r.company_id == company_id]
            if status != "all":
                records = [r for r in records if r.status == status]
            if search:
                low = search.lower()
                records = [
                    r
                    for r in records
                    if low in r.code.lower()
                    or low in (r.company_name or "").lower()
                    or low in (r.origin or "").lower()
                    or low in (r.destination or "").lower()
                    or low in (r.truck_plate or "").lower()
                    or low in (r.driver_name or "").lower()
                ]
            records.sort(key=lambda r: r.id, reverse=True)
            return _paginate(records, page=page, page_size=page_size)

    def update_shipment(
        self,
        *,
        shipment_id: int,
        expected_version: int,
        updates: dict[str, Any],
        now: datetime,
    ) -> ShipmentRecord:
        with self._store.lock:
            row = self._store.shipments.get(shipment_id)
            if row is None:
                raise NotFoundError("Shipment not found")
            if row.version != expected_version:
                raise EditConflictError()
            next_status = updates.get("status", row.status)
            next_truck = updates.get("truck_id", row.truck_id)
            next_driver = updates.get("driver_id", row.driver_id)
            self._assert_not_double_booked(
                status=next_status,
                truck_id=next_truck,
                driver_id=next_driver,
                exclude_id=shipment_id,
            )
            for k, v in updates.items():
                setattr(row, k, v)
            row.version += 1
            row.updated_at = now
            return self._to_record(row)

    def find_open_shipment_for_truck(
        self, truck_id: int, *, exclude_shipment_id: int | None = None
    ) -> OpenShipmentSummary | None:
        with self._store.lock:
            for row in self._store.shipments.values():
                if row.id == exclude_shipment_id:
                    continue
                if row.truck_id == truck_id and row.status in {"planned", "in_progress"}:
                    return OpenShipmentSummary(
                        id=row.id,
                        code=row.code,
                        status=row.status,
                    )
            return None

    def find_open_shipment_for_driver(
        self, driver_id: int, *, exclude_shipment_id: int | None = None
    ) -> OpenShipmentSummary | None:
        with self._store.lock:
            for row in self._store.shipments.values():
                if row.id == exclude_shipment_id:
                    continue
                if row.driver_id == driver_id and row.status in {"planned", "in_progress"}:
                    return OpenShipmentSummary(
                        id=row.id,
                        code=row.code,
                        status=row.status,
                    )
            return None

    def list_active_telemetry_targets(self) -> list[ActiveTelemetryTarget]:
        with self._store.lock:
            targets: list[ActiveTelemetryTarget] = []
            for row in self._store.shipments.values():
                if (
                    row.status != "in_progress"
                    or row.company_id is None
                    or row.truck_id is None
                    or row.temp_min_c is None
                    or row.temp_max_c is None
                ):
                    continue
                inst = next(
                    (
                        i
                        for i in self._store.installations.values()
                        if i.truck_id == row.truck_id and i.removed_at is None
                    ),
                    None,
                )
                if inst is None:
                    continue
                dev = self._store.devices[inst.device_id]
                targets.append(
                    ActiveTelemetryTarget(
                        shipment_id=row.id,
                        shipment_code=row.code,
                        company_id=row.company_id,
                        device_id=dev.id,
                        device_code=dev.code,
                        temp_min_c=row.temp_min_c,
                        temp_max_c=row.temp_max_c,
                    )
                )
            return targets


class InMemoryTelemetryRepository:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def add_reading(self, payload: TelemetryReadingCreate) -> LiveTelemetryPayload:
        with self._store.lock:
            rid = self._store.next_id("telemetry")
            rec = LiveTelemetryPayload(
                recorded_at=payload.recorded_at.astimezone(UTC),
                latitude=payload.latitude,
                longitude=payload.longitude,
                temperature_c=payload.temperature_c,
                device_status=payload.device_status,
                warning_note=payload.warning_note,
            )
            self._store.telemetry.append(
                TelemetryRow(id=rid, device_id=payload.device_id, payload=rec)
            )
            return rec

    def get_latest_reading(
        self, device_id: int, *, since: datetime | None = None
    ) -> LiveTelemetryPayload | None:
        with self._store.lock:
            since_utc = since.astimezone(UTC) if since is not None else None
            matches = [
                r.payload
                for r in self._store.telemetry
                if r.device_id == device_id
                and (since_utc is None or r.payload.recorded_at >= since_utc)
            ]
            if not matches:
                return None
            return max(matches, key=lambda p: p.recorded_at)

    def compute_company_7day_stats(
        self,
        *,
        company_id: int,
        now: datetime,
        offline_minutes: int,
    ) -> ActivityStatsResponse:
        with self._store.lock:
            now_utc = now.astimezone(UTC)
            now_cairo = now_utc.astimezone(CAIRO_TZ)
            window_end = now_cairo.date()
            window_start = window_end - timedelta(days=6)
            days = [window_start + timedelta(days=i) for i in range(7)]

            daily_map: dict[date, dict[str, int]] = {
                d: {
                    "draft": 0,
                    "planned": 0,
                    "in_progress": 0,
                    "completed": 0,
                    "cancelled": 0,
                }
                for d in days
            }
            totals = {
                "draft": 0,
                "planned": 0,
                "in_progress": 0,
                "completed": 0,
                "cancelled": 0,
            }

            company_shipments = [
                s for s in self._store.shipments.values() if s.company_id == company_id
            ]
            for s in company_shipments:
                s_date = s.created_at.astimezone(CAIRO_TZ).date()
                if window_start <= s_date <= window_end:
                    daily_map[s_date][s.status] += 1
                    totals[s.status] += 1

            company_installs = [
                i for i in self._store.installations.values() if i.company_id == company_id
            ]
            active_installs = [i for i in company_installs if i.removed_at is None]
            offline_cutoff = now_utc - timedelta(minutes=offline_minutes)
            devices_online = 0
            devices_offline = 0
            trucks_with_data_set: set[int] = set()

            for inst in active_installs:
                latest = self.get_latest_reading(inst.device_id, since=inst.created_at)
                if latest is not None and latest.recorded_at >= offline_cutoff:
                    devices_online += 1
                else:
                    devices_offline += 1

            for inst in company_installs:
                inst_start = inst.created_at.astimezone(UTC)
                inst_end = inst.removed_at.astimezone(UTC) if inst.removed_at else now_utc
                for t_row in self._store.telemetry:
                    if t_row.device_id != inst.device_id:
                        continue
                    rec_at = t_row.payload.recorded_at
                    if not (inst_start <= rec_at <= inst_end):
                        continue
                    r_date = rec_at.astimezone(CAIRO_TZ).date()
                    if window_start <= r_date <= window_end:
                        trucks_with_data_set.add(inst.truck_id)
                        break

            # Out-of-limits readings bounded by both installation window and shipment runtime,
            # deduplicated by telemetry row ID so no reading is ever double-counted.
            out_of_limits_ids: set[int] = set()
            for s in company_shipments:
                if (
                    s.truck_id is None
                    or s.temp_min_c is None
                    or s.temp_max_c is None
                    or s.actual_start is None
                    or s.status not in {"in_progress", "completed"}
                ):
                    continue
                ship_start = s.actual_start.astimezone(UTC)
                ship_end = s.actual_end.astimezone(UTC) if s.actual_end else now_utc
                truck_installs = [i for i in company_installs if i.truck_id == s.truck_id]
                for inst in truck_installs:
                    inst_start = inst.created_at.astimezone(UTC)
                    inst_end = inst.removed_at.astimezone(UTC) if inst.removed_at else now_utc
                    for t_row in self._store.telemetry:
                        if t_row.device_id != inst.device_id:
                            continue
                        rec_at = t_row.payload.recorded_at
                        if not (inst_start <= rec_at <= inst_end):
                            continue
                        if not (ship_start <= rec_at <= ship_end):
                            continue
                        r_date = rec_at.astimezone(CAIRO_TZ).date()
                        if not (window_start <= r_date <= window_end):
                            continue
                        if (
                            t_row.payload.temperature_c < s.temp_min_c
                            or t_row.payload.temperature_c > s.temp_max_c
                        ):
                            out_of_limits_ids.add(t_row.id)

            return ActivityStatsResponse(
                window_start=window_start,
                window_end=window_end,
                shipments_by_status=ShipmentStatusCounts(**totals),
                readings_out_of_limits=len(out_of_limits_ids),
                trucks_with_data=len(trucks_with_data_set),
                devices_online=devices_online,
                devices_offline=devices_offline,
                daily=[DailyShipmentStats(date=d, **daily_map[d]) for d in days],
            )
