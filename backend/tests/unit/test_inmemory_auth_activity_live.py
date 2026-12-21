"""Unit tests for the in-memory admin, activity, cleanup, telemetry and activity-stats
repositories (no PostgreSQL, no network)."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from app.core.errors import AlreadyExistsError, NotFoundError, ValidationFailedError
from app.repositories.inmemory.activity import InMemoryActivityRepository
from app.repositories.inmemory.activity_stats import InMemoryActivityStatsRepository
from app.repositories.inmemory.auth import InMemoryAdminRepository
from app.repositories.inmemory.cleanup import InMemoryCleanupRepository
from app.repositories.inmemory.live import InMemoryTelemetryRepository
from app.repositories.inmemory.store import (
    AdminUserRow,
    CompanyRow,
    DeviceRow,
    InMemoryStore,
    InMemoryUnitOfWork,
    InstallationRow,
    PurchaseRow,
    ShipmentRow,
    TelemetryReadingRow,
    TruckRow,
)
from app.repositories.protocols import (
    ActivityRepository,
    ActivityStatsRepository,
    AdminRepository,
    CleanupRepository,
    TelemetryRepository,
)
from app.schemas.activity_schemas import GENESIS_HASH
from app.schemas.live_schemas import TelemetryReadingCreate

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def compute_entry_hash(
    *,
    prev_hash: str,
    occurred_at: datetime,
    admin_id: int | None,
    action: str,
    record_type: str,
    record_id: str,
    company_id: int | None,
    details: dict[str, Any],
) -> str:
    """Same canonical SHA-256 preimage as ``activity_service.compute_entry_hash``."""
    payload = json.dumps(
        [
            prev_hash,
            occurred_at.astimezone(UTC).isoformat(timespec="microseconds"),
            admin_id,
            action,
            record_type,
            record_id,
            company_id,
            details,
        ],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


# ---------------------------------------------------------------- fixtures / builders


def _company(store: InMemoryStore, name: str = "Acme") -> CompanyRow:
    cid = store.next_id("companies")
    row = CompanyRow(
        id=cid,
        name=name,
        contract_signed_on=date(2026, 1, 1),
        contract_starts_on=date(2026, 1, 1),
        contact_name="C",
        contact_phone="+201000000000",
        contact_email="c@example.com",
        contact_address="Cairo",
        created_at=T0,
        updated_at=T0,
    )
    store.companies[cid] = row
    return row


def _admin(store: InMemoryStore, name: str = "Ada") -> AdminUserRow:
    aid = store.next_id("admin_users")
    row = AdminUserRow(
        id=aid,
        full_name=name,
        email=f"{name.lower().replace(' ', '')}{aid}@example.com",
        password_hash="h",
        created_at=T0,
        updated_at=T0,
    )
    store.admin_users[aid] = row
    return row


def _device(store: InMemoryStore, code: str = "D-1") -> DeviceRow:
    pid = store.next_id("purchases")
    store.purchases[pid] = PurchaseRow(
        id=pid,
        purchased_on=date(2026, 1, 1),
        model="TX-9",
        quantity=5,
        bought_by="B",
        received_by="R",
        supplier=None,
        total_cost=None,
        receipt_file_id=None,
        created_at=T0,
        updated_at=T0,
    )
    did = store.next_id("devices")
    row = DeviceRow(
        id=did,
        code=code,
        serial_number=f"SN-{code}",
        purchase_id=pid,
        created_at=T0,
        updated_at=T0,
        status="installed",
    )
    store.devices[did] = row
    return row


def _truck(store: InMemoryStore, company_id: int, plate: str = "ABC-1") -> TruckRow:
    tid = store.next_id("trucks")
    row = TruckRow(
        id=tid,
        company_id=company_id,
        plate=plate,
        model=None,
        note=None,
        created_at=T0,
        updated_at=T0,
    )
    store.trucks[tid] = row
    return row


def _install(
    store: InMemoryStore,
    *,
    company_id: int,
    truck_id: int,
    device_id: int,
    created_at: datetime = T0,
    removed_at: datetime | None = None,
) -> InstallationRow:
    iid = store.next_id("installations")
    row = InstallationRow(
        id=iid,
        company_id=company_id,
        truck_id=truck_id,
        device_id=device_id,
        installer_name="I",
        installer_phone="+201000000001",
        installed_on=created_at.date(),
        created_at=created_at,
        updated_at=created_at,
    )
    if removed_at is not None:
        row.removed_at = removed_at
        row.removed_on = removed_at.date()
        row.end_reason = "removed"
    store.installations[iid] = row
    return row


def _shipment(
    store: InMemoryStore, company_id: int | None, truck_id: int | None, **kw: Any
) -> ShipmentRow:
    sid = store.next_id("shipments")
    fields: dict[str, Any] = {
        "origin": "A",
        "destination": "B",
        "temp_min_c": Decimal("2.00"),
        "temp_max_c": Decimal("8.00"),
        "planned_start": T0,
        "planned_end": T0 + timedelta(days=1),
        "status": "in_progress",
    }
    fields.update(kw)
    row = ShipmentRow(
        id=sid,
        code=store.next_shipment_code(),
        company_id=company_id,
        truck_id=truck_id,
        driver_id=None,
        created_at=T0,
        updated_at=T0,
        **fields,
    )
    store.shipments[sid] = row
    return row


def _reading(
    store: InMemoryStore, device_id: int, at: datetime, temp: str = "5.00"
) -> TelemetryReadingRow:
    rid = store.next_id("telemetry_readings")
    row = TelemetryReadingRow(
        id=rid,
        device_id=device_id,
        recorded_at=at,
        latitude=Decimal("30.000000"),
        longitude=Decimal("31.000000"),
        temperature_c=Decimal(temp),
        device_status="ok",
        warning_note=None,
        created_at=at,
    )
    store.telemetry_readings[rid] = row
    return row


# ---------------------------------------------------------------- protocols


def test_every_repository_satisfies_its_protocol() -> None:
    store = InMemoryStore()
    assert isinstance(InMemoryAdminRepository(store), AdminRepository)
    assert isinstance(InMemoryActivityRepository(store), ActivityRepository)
    assert isinstance(InMemoryCleanupRepository(store), CleanupRepository)
    assert isinstance(InMemoryTelemetryRepository(store), TelemetryRepository)
    assert isinstance(InMemoryActivityStatsRepository(store), ActivityStatsRepository)


# ---------------------------------------------------------------- admins


def test_create_and_lookup_admin() -> None:
    repo = InMemoryAdminRepository(InMemoryStore())
    created = repo.create_admin(full_name="Ada L", email="ada@example.com", password_hash="h1")
    assert created.id == 1 and created.is_active and created.password_changed_at is None
    assert created.created_at == created.updated_at
    assert repo.get_admin_by_email("ada@example.com") == created
    assert repo.get_admin_by_id(1) == created
    assert repo.get_admin_by_email("ADA@example.com") is None
    assert repo.get_admin_by_id(99) is None


def test_duplicate_admin_email_maps_to_already_exists() -> None:
    repo = InMemoryAdminRepository(InMemoryStore())
    repo.create_admin(full_name="Ada", email="ada@example.com", password_hash="h1")
    with pytest.raises(AlreadyExistsError) as excinfo:
        repo.create_admin(full_name="Other", email="ada@example.com", password_hash="h2")
    assert excinfo.value.message == "An admin with this email already exists"
    assert excinfo.value.details == {"field": "email"}
    # The IDENTITY value is consumed by the failed insert, like PostgreSQL.
    assert repo.create_admin(full_name="B", email="b@example.com", password_hash="h").id == 3


@pytest.mark.parametrize(
    ("full_name", "email", "password_hash", "constraint"),
    [
        ("Ada", "Ada@example.com", "h", "admin_users_email_check"),
        ("", "ada@example.com", "h", "admin_users_full_name_check"),
        ("x" * 101, "ada@example.com", "h", "admin_users_full_name_check"),
        ("Ada", "ada@example.com", "", "admin_users_password_hash_check"),
        ("", "A@x", "", "admin_users_email_check"),
    ],
)
def test_admin_check_constraints(
    full_name: str, email: str, password_hash: str, constraint: str
) -> None:
    repo = InMemoryAdminRepository(InMemoryStore())
    with pytest.raises(ValidationFailedError) as excinfo:
        repo.create_admin(full_name=full_name, email=email, password_hash=password_hash)
    assert excinfo.value.details == {"constraint": constraint}


def test_deactivate_and_update_password() -> None:
    repo = InMemoryAdminRepository(InMemoryStore())
    admin = repo.create_admin(full_name="Ada", email="ada@example.com", password_hash="h1")
    later = T0 + timedelta(days=3)
    off = repo.deactivate_admin(admin_id=admin.id, now=later)
    assert not off.is_active and off.updated_at == later
    changed = repo.update_admin_password(admin_id=admin.id, password_hash="h2", now=later)
    assert changed.password_hash == "h2"
    assert changed.password_changed_at == later and changed.updated_at == later
    with pytest.raises(NotFoundError, match="Admin account not found"):
        repo.deactivate_admin(admin_id=42, now=later)
    with pytest.raises(NotFoundError, match="Admin account not found"):
        repo.update_admin_password(admin_id=42, password_hash="x", now=later)


def test_sign_in_attempt_lock_update_and_prune() -> None:
    store = InMemoryStore()
    repo = InMemoryAdminRepository(store)
    first = repo.lock_sign_in_attempt(email="a@example.com", now=T0)
    assert (first.failed_count, first.locked_until, first.updated_at) == (0, None, T0)
    updated = repo.update_sign_in_attempt(
        email="a@example.com", failed_count=5, locked_until=T0 + timedelta(minutes=15), now=T0
    )
    assert updated.failed_count == 5
    # ON CONFLICT keeps the existing row untouched (updated_at not bumped).
    again = repo.lock_sign_in_attempt(email="a@example.com", now=T0 + timedelta(hours=1))
    assert again == updated
    with pytest.raises(LookupError):
        repo.update_sign_in_attempt(
            email="none@example.com", failed_count=1, locked_until=None, now=T0
        )
    with pytest.raises(ValueError, match="sign_in_attempts_email_check"):
        repo.lock_sign_in_attempt(email="Upper@example.com", now=T0)

    repo.lock_sign_in_attempt(email="b@example.com", now=T0)  # stale, unlocked -> pruned
    repo.lock_sign_in_attempt(email="c@example.com", now=T0)
    repo.update_sign_in_attempt(  # stale but still locked -> kept
        email="c@example.com", failed_count=5, locked_until=T0 + timedelta(days=5), now=T0
    )
    repo.lock_sign_in_attempt(email="d@example.com", now=T0 + timedelta(days=1))  # fresh -> kept
    now = T0 + timedelta(days=1, seconds=1)
    # a@: updated_at T0 (> 1 day old), locked_until T0+15m < now -> pruned
    assert repo.prune_stale_sign_in_attempts(now) == 2
    assert set(store.sign_in_attempts) == {"c@example.com", "d@example.com"}


def test_revoked_tokens() -> None:
    store = InMemoryStore()
    repo = InMemoryAdminRepository(store)
    jti, other = uuid4(), uuid4()
    repo.revoke_token(jti=jti, expires_at=T0)
    repo.revoke_token(jti=jti, expires_at=T0 + timedelta(days=9))  # DO NOTHING on conflict
    repo.revoke_token(jti=other, expires_at=T0 + timedelta(hours=1))
    assert store.revoked_tokens[jti].expires_at == T0
    assert repo.is_token_revoked(jti=jti) and not repo.is_token_revoked(jti=uuid4())
    assert repo.prune_expired_revoked_tokens(now=T0) == 1  # expires_at <= now
    assert not repo.is_token_revoked(jti=jti) and repo.is_token_revoked(jti=other)


def test_rollback_restores_admin_tables() -> None:
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    repo = InMemoryAdminRepository(store)
    repo.create_admin(full_name="Ada", email="ada@example.com", password_hash="h")
    uow.rollback()
    assert repo.get_admin_by_email("ada@example.com") is None


# ---------------------------------------------------------------- activity log


def _append(
    repo: InMemoryActivityRepository,
    *,
    at: datetime,
    action: str = "company.created",
    admin_id: int | None = None,
    company_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> str:
    prev = repo.get_latest_hash()
    payload = details if details is not None else {}
    entry_hash = compute_entry_hash(
        prev_hash=prev,
        occurred_at=at,
        admin_id=admin_id,
        action=action,
        record_type="company",
        record_id="1",
        company_id=company_id,
        details=payload,
    )
    repo.acquire_activity_log_lock()
    repo.insert_entry(
        occurred_at=at,
        admin_id=admin_id,
        action=action,
        record_type="company",
        record_id="1",
        company_id=company_id,
        details=payload,
        prev_hash=prev,
        entry_hash=entry_hash,
    )
    return entry_hash


def test_hash_chain_starts_at_genesis_and_links() -> None:
    repo = InMemoryActivityRepository(InMemoryStore())
    assert repo.get_latest_hash() == GENESIS_HASH == "0" * 64
    h1 = _append(repo, at=T0)
    h2 = _append(repo, at=T0 + timedelta(seconds=1), details={"b": 1, "aa": [1, {"zz": 2, "y": 3}]})
    assert repo.get_latest_hash() == h2
    rows = list(repo.iter_entries_ordered())
    assert [r.prev_hash for r in rows] == [GENESIS_HASH, h1]
    assert [r.hash for r in rows] == [h1, h2]
    # Every stored entry recomputes to its own hash (what verify_log_chain checks).
    for r in rows:
        assert r.hash == compute_entry_hash(
            prev_hash=r.prev_hash,
            occurred_at=r.occurred_at,
            admin_id=r.admin_id,
            action=r.action,
            record_type=r.record_type,
            record_id=r.record_id,
            company_id=r.company_id,
            details=r.details,
        )
    # jsonb key order: shorter keys first, then bytewise.
    assert list(rows[1].details) == ["b", "aa"]
    assert list(rows[1].details["aa"][1]) == ["y", "zz"]


def test_insert_entry_rejects_reused_prev_hash_and_bad_rows() -> None:
    store = InMemoryStore()
    repo = InMemoryActivityRepository(store)
    _append(repo, at=T0)
    base: dict[str, Any] = {
        "occurred_at": T0,
        "admin_id": None,
        "action": "x",
        "record_type": "r",
        "record_id": "1",
        "company_id": None,
        "details": {},
        "prev_hash": GENESIS_HASH,
        "entry_hash": "a" * 64,
    }
    with pytest.raises(ValueError, match="activity_log_prev_hash_key"):
        repo.insert_entry(**base)
    with pytest.raises(ValueError, match="activity_log_action_check"):
        repo.insert_entry(**{**base, "action": "", "prev_hash": "b" * 64})
    with pytest.raises(ValueError, match="activity_log_hash_check"):
        repo.insert_entry(**{**base, "prev_hash": "b" * 64, "entry_hash": "XYZ"})
    with pytest.raises(ValueError, match="activity_log_admin_fk"):
        repo.insert_entry(**{**base, "prev_hash": "b" * 64, "admin_id": 7})
    with pytest.raises(ValueError, match="activity_log_company_fk"):
        repo.insert_entry(**{**base, "prev_hash": "b" * 64, "company_id": 7})
    assert len(store.activity_log) == 1


def test_returned_details_are_copies() -> None:
    store = InMemoryStore()
    repo = InMemoryActivityRepository(store)
    details: dict[str, Any] = {"k": [1]}
    _append(repo, at=T0, details=details)
    details["k"].append(2)
    record = next(repo.iter_entries_ordered())
    record.details["k"].append(3)
    assert store.activity_log[1].details == {"k": [1]}


def test_iter_entries_ordered_batches_cover_every_row() -> None:
    repo = InMemoryActivityRepository(InMemoryStore())
    for i in range(7):
        _append(repo, at=T0 + timedelta(seconds=i))
    for size in (1, 3, 7, 500):
        assert [r.id for r in repo.iter_entries_ordered(batch_size=size)] == list(range(1, 8))
    assert list(InMemoryActivityRepository(InMemoryStore()).iter_entries_ordered()) == []


def test_list_activity_log_filters_order_and_pagination() -> None:
    store = InMemoryStore()
    ada = _admin(store, "Ada")
    acme = _company(store, "Acme")
    repo = InMemoryActivityRepository(store)
    _append(repo, at=T0, action="company.created", admin_id=ada.id, company_id=acme.id)
    _append(repo, at=T0 + timedelta(hours=2), action="truck.created", company_id=acme.id)
    _append(repo, at=T0 + timedelta(hours=1), action="company.created")
    _append(repo, at=T0 + timedelta(hours=2), action="company.updated", admin_id=ada.id)

    items, total = repo.list_activity_log()
    assert total == 4
    # occurred_at DESC, then id DESC as the tie-breaker.
    assert [i.id for i in items] == [4, 2, 3, 1]
    assert items[3].admin_name == "Ada" and items[3].company_name == "Acme"
    assert items[2].admin_name is None and items[2].company_name is None

    assert repo.list_activity_log(admin_id=ada.id)[1] == 2
    assert [i.id for i in repo.list_activity_log(action="  company.created ")[0]] == [3, 1]
    assert repo.list_activity_log(action="   ")[1] == 4  # blank action means no filter
    assert repo.list_activity_log(company_id=acme.id)[1] == 2

    to_ts = T0 + timedelta(hours=2)
    assert repo.list_activity_log(from_ts=T0 + timedelta(hours=1))[1] == 3  # >= from
    assert repo.list_activity_log(to_ts=to_ts)[1] == 4  # <= to
    assert repo.list_activity_log(to_ts=to_ts, to_exclusive=True)[1] == 2  # < to

    page2, total2 = repo.list_activity_log(page=2, page_size=3)
    assert total2 == 4 and [i.id for i in page2] == [1]
    assert repo.list_activity_log(page=3, page_size=3) == ([], 4)


def test_get_filter_options() -> None:
    store = InMemoryStore()
    _admin(store, "bob")
    _admin(store, "Alice")
    _admin(store, "alice")
    _company(store, "zeta")
    _company(store, "Beta")
    repo = InMemoryActivityRepository(store)
    _append(repo, at=T0, action="truck.created")
    _append(repo, at=T0, action="company.created")
    _append(repo, at=T0, action="truck.created")
    options = repo.get_filter_options()
    assert [(a.id, a.full_name) for a in options.admins] == [(2, "Alice"), (3, "alice"), (1, "bob")]
    assert [c.name for c in options.companies] == ["Beta", "zeta"]
    assert options.actions == ["company.created", "truck.created"]


def test_activity_rollback_discards_uncommitted_entries() -> None:
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    repo = InMemoryActivityRepository(store)
    h1 = _append(repo, at=T0)
    uow.commit()
    _append(repo, at=T0 + timedelta(seconds=1))
    uow.rollback()
    assert repo.get_latest_hash() == h1
    assert [r.id for r in repo.iter_entries_ordered()] == [1]


# ---------------------------------------------------------------- cleanup


def test_cleanup_lock_always_acquired() -> None:
    repo = InMemoryCleanupRepository(InMemoryStore())
    assert repo.try_acquire_cleanup_lock() is True
    assert repo.try_acquire_cleanup_lock() is True


# ---------------------------------------------------------------- telemetry


def _create(device_id: int, at: datetime, **kw: Any) -> TelemetryReadingCreate:
    data: dict[str, Any] = {
        "device_id": device_id,
        "recorded_at": at,
        "latitude": Decimal("30.0444"),
        "longitude": Decimal("31.2357"),
        "temperature_c": Decimal("4.5"),
        "device_status": "ok",
    }
    data.update(kw)
    return TelemetryReadingCreate(**data)


def test_insert_and_latest_reading() -> None:
    store = InMemoryStore()
    device = _device(store)
    repo = InMemoryTelemetryRepository(store)
    first = repo.insert_telemetry_reading(
        _create(device.id, T0, temperature_c=Decimal("4.565"), latitude=Decimal("30.1234565"))
    )
    # numeric(5,2) / numeric(8,6) rounding, half away from zero.
    assert first.temperature_c == Decimal("4.57") and str(first.temperature_c) == "4.57"
    assert str(first.latitude) == "30.123457"
    assert (
        str(
            repo.insert_telemetry_reading(
                _create(device.id, T0, temperature_c=Decimal("-1.005"))
            ).temperature_c
        )
        == "-1.01"
    )
    repo.insert_telemetry_reading(_create(device.id, T0 + timedelta(minutes=1), warning_note="hot"))
    latest = repo.get_latest_reading_for_device(device_id=device.id, since=T0)
    assert latest is not None and latest.warning_note == "hot"
    # Same recorded_at: the higher id wins.
    tie = repo.get_latest_reading_for_device(device_id=device.id, since=T0 - timedelta(days=1))
    assert tie is not None and tie.recorded_at == T0 + timedelta(minutes=1)
    assert (
        repo.get_latest_reading_for_device(device_id=device.id, since=T0 + timedelta(minutes=1))
        is not None
    )  # since is inclusive
    assert (
        repo.get_latest_reading_for_device(device_id=device.id, since=T0 + timedelta(minutes=2))
        is None
    )
    assert repo.get_latest_reading_for_device(device_id=999, since=T0) is None


def test_latest_reading_tie_breaks_on_id() -> None:
    store = InMemoryStore()
    device = _device(store)
    repo = InMemoryTelemetryRepository(store)
    repo.insert_telemetry_reading(_create(device.id, T0, device_status="first"))
    repo.insert_telemetry_reading(_create(device.id, T0, device_status="second"))
    latest = repo.get_latest_reading_for_device(device_id=device.id, since=T0)
    assert latest is not None and latest.device_status == "second"


def test_insert_reading_unknown_device_is_fk_violation() -> None:
    repo = InMemoryTelemetryRepository(InMemoryStore())
    with pytest.raises(ValidationFailedError) as excinfo:
        repo.insert_telemetry_reading(_create(5, T0))
    assert excinfo.value.message == "Referenced record does not exist or violates company isolation"
    assert excinfo.value.details == {"constraint": "telemetry_readings_device_id_fkey"}


def test_insert_reading_check_constraint() -> None:
    store = InMemoryStore()
    device = _device(store)
    repo = InMemoryTelemetryRepository(store)
    bad = _create(device.id, T0).model_copy(update={"device_status": ""})
    with pytest.raises(ValidationFailedError) as excinfo:
        repo.insert_telemetry_reading(bad)
    assert excinfo.value.details == {"constraint": "telemetry_readings_device_status_check"}


def test_has_reading_at_and_since() -> None:
    store = InMemoryStore()
    device = _device(store)
    repo = InMemoryTelemetryRepository(store)
    repo.insert_telemetry_reading(_create(device.id, T0))
    assert repo.has_reading_at(device_id=device.id, recorded_at=T0)
    assert not repo.has_reading_at(device_id=device.id, recorded_at=T0 + timedelta(seconds=1))
    assert repo.has_reading_since(device_id=device.id, since=T0)
    assert not repo.has_reading_since(device_id=device.id, since=T0 + timedelta(microseconds=1))


def test_record_visit_and_get_previous() -> None:
    store = InMemoryStore()
    admin = _admin(store)
    company = _company(store)
    shipment = _shipment(store, company.id, None)
    repo = InMemoryTelemetryRepository(store)
    jti = uuid4()
    kw: dict[str, Any] = {"admin_id": admin.id, "shipment_id": shipment.id, "session_jti": jti}
    assert repo.record_visit_and_get_previous(**kw, called_at=T0) is None
    later = T0 + timedelta(seconds=30)
    assert repo.record_visit_and_get_previous(**kw, called_at=later) == T0
    # An older call never moves last_called_at backwards (GREATEST).
    assert repo.record_visit_and_get_previous(**kw, called_at=T0) == later
    assert repo.record_visit_and_get_previous(**kw, called_at=T0) == later
    # A different session is a new viewing.
    assert (
        repo.record_visit_and_get_previous(**{**kw, "session_jti": uuid4()}, called_at=T0) is None
    )
    with pytest.raises(ValidationFailedError) as excinfo:
        repo.record_visit_and_get_previous(**{**kw, "admin_id": 99}, called_at=T0)
    assert excinfo.value.details == {"constraint": "live_view_visits_admin_id_fkey"}
    with pytest.raises(ValidationFailedError) as excinfo:
        repo.record_visit_and_get_previous(**{**kw, "shipment_id": 99}, called_at=T0)
    assert excinfo.value.details == {"constraint": "live_view_visits_shipment_id_fkey"}


def test_delete_visits_for_session_and_prune() -> None:
    store = InMemoryStore()
    admin = _admin(store)
    other_admin = _admin(store, "Bo")
    company = _company(store)
    s1 = _shipment(store, company.id, None)
    s2 = _shipment(store, company.id, None)
    repo = InMemoryTelemetryRepository(store)
    jti, jti2 = uuid4(), uuid4()
    repo.record_visit_and_get_previous(
        admin_id=admin.id, shipment_id=s1.id, session_jti=jti, called_at=T0
    )
    repo.record_visit_and_get_previous(
        admin_id=admin.id, shipment_id=s2.id, session_jti=jti, called_at=T0
    )
    repo.record_visit_and_get_previous(
        admin_id=admin.id, shipment_id=s1.id, session_jti=jti2, called_at=T0
    )
    repo.record_visit_and_get_previous(
        admin_id=other_admin.id,
        shipment_id=s1.id,
        session_jti=jti,
        called_at=T0 + timedelta(hours=12),
    )
    repo.delete_visits_for_session(admin.id, jti)
    assert len(store.live_view_visits) == 2
    # Strictly older than now - 12h is pruned; exactly 12h old is kept.
    assert repo.prune_stale_visits(T0 + timedelta(hours=24)) == 1
    assert repo.prune_stale_visits(T0 + timedelta(hours=24)) == 0
    assert len(store.live_view_visits) == 1


def test_active_installed_device_for_truck() -> None:
    store = InMemoryStore()
    company = _company(store)
    other = _company(store, "Other")
    truck = _truck(store, company.id)
    old = _device(store, "D-OLD")
    device = _device(store, "D-NEW")
    _install(store, company_id=company.id, truck_id=truck.id, device_id=old.id, removed_at=T0)
    inst = _install(
        store,
        company_id=company.id,
        truck_id=truck.id,
        device_id=device.id,
        created_at=T0 + timedelta(hours=1),
    )
    repo = InMemoryTelemetryRepository(store)
    found = repo.get_active_installed_device_for_truck(company_id=company.id, truck_id=truck.id)
    assert found is not None
    assert found.device.code == "D-NEW" and found.device.model == "TX-9"
    assert found.device.serial_number == "SN-D-NEW" and found.installed_at == inst.created_at
    assert (
        repo.get_active_installed_device_for_truck(company_id=other.id, truck_id=truck.id) is None
    )


def test_active_telemetry_targets_and_lookup_by_code() -> None:
    store = InMemoryStore()
    company = _company(store)
    t1 = _truck(store, company.id, "T-1")
    t2 = _truck(store, company.id, "T-2")
    t3 = _truck(store, company.id, "T-3")
    d1 = _device(store, "D-1")
    d3 = _device(store, "D-3")
    _install(store, company_id=company.id, truck_id=t1.id, device_id=d1.id)
    _install(store, company_id=company.id, truck_id=t3.id, device_id=d3.id)
    running = _shipment(store, company.id, t1.id)
    no_device = _shipment(store, company.id, t2.id)
    planned = _shipment(store, company.id, t3.id, status="planned")
    no_limits = _shipment(store, company.id, t3.id, temp_min_c=None)
    draft = _shipment(store, None, None, status="draft")
    repo = InMemoryTelemetryRepository(store)

    targets = repo.list_active_telemetry_targets()
    assert [(t.shipment_id, t.device_code) for t in targets] == [(running.id, "D-1")]
    assert targets[0].temp_min_c == Decimal("2.00") and targets[0].company_id == company.id

    assert repo.get_shipment_telemetry_info_by_code(code=running.code) == (
        "in_progress",
        targets[0],
    )
    assert repo.get_shipment_telemetry_info_by_code(code=no_device.code) == ("in_progress", None)
    assert repo.get_shipment_telemetry_info_by_code(code=planned.code) == ("planned", None)
    assert repo.get_shipment_telemetry_info_by_code(code=no_limits.code) == ("in_progress", None)
    assert repo.get_shipment_telemetry_info_by_code(code=draft.code) == ("draft", None)
    assert repo.get_shipment_telemetry_info_by_code(code="S-999") is None


# ---------------------------------------------------------------- activity stats


def test_shipments_bucketed_by_cairo_day() -> None:
    store = InMemoryStore()
    company = _company(store)
    other = _company(store, "Other")
    start = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    end = start + timedelta(days=7)
    # 22:30 UTC on Dec 1 is 00:30 on Dec 2 in Cairo (UTC+2).
    _shipment(store, company.id, None, planned_start=datetime(2026, 12, 1, 22, 30, tzinfo=UTC))
    _shipment(store, company.id, None, planned_start=datetime(2026, 12, 2, 9, 0, tzinfo=UTC))
    _shipment(
        store,
        company.id,
        None,
        planned_start=datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
        status="planned",
    )
    _shipment(store, company.id, None, planned_start=start)  # start is inclusive
    _shipment(store, company.id, None, planned_start=end)  # end is exclusive
    _shipment(store, company.id, None, planned_start=None, status="draft")
    _shipment(store, other.id, None, planned_start=start)
    repo = InMemoryActivityStatsRepository(store)
    rows = repo.count_shipments_by_cairo_day_and_status(
        company_id=company.id, window_start_utc=start, window_end_utc=end
    )
    assert rows == [
        (date(2026, 12, 1), "in_progress", 1),
        (date(2026, 12, 2), "in_progress", 2),
        (date(2026, 12, 2), "planned", 1),
    ]


def test_readings_out_of_limits_and_trucks_with_data() -> None:
    store = InMemoryStore()
    company = _company(store)
    other = _company(store, "Other")
    truck = _truck(store, company.id)
    idle_truck = _truck(store, company.id, "T-IDLE")
    device = _device(store)
    idle_device = _device(store, "D-IDLE")
    _install(store, company_id=company.id, truck_id=truck.id, device_id=device.id, created_at=T0)
    _install(store, company_id=company.id, truck_id=idle_truck.id, device_id=idle_device.id)
    _shipment(
        store,
        company.id,
        truck.id,
        actual_start=T0 + timedelta(hours=1),
        actual_end=T0 + timedelta(hours=5),
    )
    _shipment(store, other.id, truck.id, actual_start=T0)  # other company: never joins
    _reading(store, device.id, T0 + timedelta(minutes=30), "20.00")  # before actual_start
    _reading(store, device.id, T0 + timedelta(hours=1), "1.99")  # at start, too cold
    _reading(store, device.id, T0 + timedelta(hours=2), "5.00")  # within limits
    _reading(store, device.id, T0 + timedelta(hours=3), "8.01")  # too hot
    _reading(store, device.id, T0 + timedelta(hours=5), "9.00")  # at actual_end, too hot
    _reading(store, device.id, T0 + timedelta(hours=6), "9.00")  # after the shipment
    _reading(store, device.id, T0 - timedelta(hours=1), "9.00")  # before installation
    repo = InMemoryActivityStatsRepository(store)
    window = {"window_start_utc": T0 - timedelta(days=1), "window_end_utc": T0 + timedelta(days=1)}
    assert (
        repo.count_readings_out_of_limits(
            company_id=company.id, now=T0 + timedelta(days=1), **window
        )
        == 3
    )
    assert repo.count_readings_out_of_limits(company_id=other.id, now=T0, **window) == 0
    narrow = {
        "window_start_utc": T0 + timedelta(hours=2),
        "window_end_utc": T0 + timedelta(hours=3),
    }
    assert repo.count_readings_out_of_limits(company_id=company.id, now=T0, **narrow) == 0
    assert repo.count_trucks_with_data(company_id=company.id, **window) == 1
    assert repo.count_trucks_with_data(company_id=company.id, **narrow) == 1
    late = {"window_start_utc": T0 + timedelta(days=2), "window_end_utc": T0 + timedelta(days=3)}
    assert repo.count_trucks_with_data(company_id=company.id, **late) == 0


def test_out_of_limits_running_shipment_uses_now_and_cancelled_at() -> None:
    store = InMemoryStore()
    company = _company(store)
    truck = _truck(store, company.id)
    device = _device(store)
    _install(store, company_id=company.id, truck_id=truck.id, device_id=device.id)
    _shipment(store, company.id, truck.id, actual_start=T0)
    _reading(store, device.id, T0 + timedelta(hours=1), "50.00")
    _reading(store, device.id, T0 + timedelta(hours=3), "50.00")
    repo = InMemoryActivityStatsRepository(store)
    window = {"window_start_utc": T0, "window_end_utc": T0 + timedelta(days=1)}
    # No actual_end / cancelled_at: readings up to and including ``now`` count.
    assert (
        repo.count_readings_out_of_limits(
            company_id=company.id, now=T0 + timedelta(hours=1), **window
        )
        == 1
    )
    assert (
        repo.count_readings_out_of_limits(
            company_id=company.id, now=T0 + timedelta(hours=3), **window
        )
        == 2
    )
    store.shipments[1].cancelled_at = T0 + timedelta(hours=2)
    assert (
        repo.count_readings_out_of_limits(
            company_id=company.id, now=T0 + timedelta(hours=9), **window
        )
        == 1
    )


def test_reading_after_installation_removed_is_ignored() -> None:
    store = InMemoryStore()
    company = _company(store)
    truck = _truck(store, company.id)
    device = _device(store)
    _install(
        store,
        company_id=company.id,
        truck_id=truck.id,
        device_id=device.id,
        created_at=T0,
        removed_at=T0 + timedelta(hours=2),
    )
    _reading(store, device.id, T0 + timedelta(hours=2), "5.00")  # removed_at is exclusive
    repo = InMemoryActivityStatsRepository(store)
    window = {"window_start_utc": T0, "window_end_utc": T0 + timedelta(days=1)}
    assert repo.count_trucks_with_data(company_id=company.id, **window) == 0
    _reading(store, device.id, T0 + timedelta(hours=1), "5.00")
    assert repo.count_trucks_with_data(company_id=company.id, **window) == 1


def test_devices_online_offline() -> None:
    store = InMemoryStore()
    company = _company(store)
    trucks = [_truck(store, company.id, f"T-{i}") for i in range(5)]
    devices = [_device(store, f"D-{i}") for i in range(5)]
    for t, d in zip(trucks[:4], devices[:4], strict=True):
        _install(store, company_id=company.id, truck_id=t.id, device_id=d.id, created_at=T0)
    _install(  # removed installation: not counted at all
        store, company_id=company.id, truck_id=trucks[4].id, device_id=devices[4].id, removed_at=T0
    )
    since = T0 + timedelta(hours=1)
    _reading(store, devices[0].id, since + timedelta(seconds=1))  # online
    _reading(store, devices[1].id, since)  # exactly at the boundary -> offline
    _reading(store, devices[2].id, T0 - timedelta(hours=1))  # before install -> ignored -> offline
    _reading(store, devices[4].id, since + timedelta(minutes=1))
    # devices[3] has no readings -> offline
    repo = InMemoryActivityStatsRepository(store)
    assert repo.count_devices_online_offline(company_id=company.id, online_since_utc=since) == (
        1,
        3,
    )
    assert repo.count_devices_online_offline(company_id=999, online_since_utc=since) == (0, 0)
