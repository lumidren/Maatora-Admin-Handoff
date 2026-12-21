"""Service-level unit tests on the in-memory backend (no PostgreSQL, no HTTP).

Every scenario calls the real services through ``ServiceContainer.in_memory(store)``, the same
composition root the API uses, so these are the fast twins of ``tests/integration``.
"""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.errors import (
    AlreadyBookedError,
    AlreadyExistsError,
    ConfirmRequiredError,
    DeviceInstalledError,
    EditConflictError,
    InvalidTransitionError,
    NotInProgressError,
    SessionExpiredError,
    UnauthenticatedError,
    ValidationFailedError,
)
from app.repositories.inmemory.store import InMemoryStore
from app.schemas.activity_schemas import ActivityLogQuery
from app.schemas.company_schemas import CompanyCreate, CompanyUpdate, ContractCreate, ContractUpdate
from app.schemas.driver_schemas import DriverCreate, DriverUpdate
from app.schemas.installation_schemas import DeviceInstallRequest, DeviceRemoveRequest
from app.schemas.live_schemas import TelemetryReadingCreate
from app.schemas.plate import normalize_plate, validate_egyptian_plate
from app.schemas.shipment_schemas import (
    ShipmentCreate,
    ShipmentTransitionRequest,
    ShipmentUpdate,
)
from app.schemas.stock_schemas import (
    DeviceCreate,
    DeviceUpdate,
    MarkFaultRequest,
    PurchaseCreate,
    PurchaseUpdate,
)
from app.schemas.truck_schemas import TruckCreate, TruckUpdate
from app.services.container import ServiceContainer

FIXTURES_DIR = Path(__file__).resolve().parents[3] / "shared" / "fixtures"
PASSWORD = "StrongPass123"
NEW_PASSWORD = "NewStrongPass456"


def _seed_admin(services: ServiceContainer, *, email: str = "omar@maatora.com") -> int:
    return services.auth.create_admin(full_name="Omar Riad", email=email, password=PASSWORD).id


def _seed_company(
    services: ServiceContainer,
    admin_id: int,
    *,
    name: str = "Nile Cold Chain",
    is_active: bool = True,
) -> int:
    company = services.companies.create_company(
        payload=CompanyCreate(
            name=name,
            contract_signed_on=date(2026, 1, 10),
            contract_starts_on=date(2026, 1, 15),
            contact_name="Khaled Hassan",
            contact_phone="01012345678",
            contact_email="khaled@nilecold.eg",
            contact_address="10th of Ramadan City, Egypt",
            is_active=is_active,
        ),
        admin_id=admin_id,
    )
    return company.id


def _seed_device(
    services: ServiceContainer,
    admin_id: int,
    *,
    code: str,
    quantity: int = 1,
    purchased_on: date = date(2026, 11, 1),
) -> tuple[int, int]:
    purchase = services.stock.create_purchase(
        payload=PurchaseCreate(
            purchased_on=purchased_on,
            model="MT-400",
            quantity=quantity,
            bought_by="Omar Riad",
            received_by="Mona Adel",
            total_cost=Decimal("2500.00"),
        ),
        admin_id=admin_id,
    )
    device = services.stock.register_device(
        payload=DeviceCreate(purchase_id=purchase.id, code=code, serial_number=f"SN-{code}"),
        admin_id=admin_id,
    )
    return purchase.id, device.id


def _install(
    services: ServiceContainer,
    admin_id: int,
    *,
    device_id: int,
    truck_id: int,
    installed_on: date,
    company_id: int | None = None,
) -> int:
    installation = services.installations.install_device(
        device_id=device_id,
        payload=DeviceInstallRequest(
            truck_id=truck_id,
            company_id=company_id,
            installer_name="Tech Samy",
            installer_phone="01112345678",
            installed_on=installed_on,
        ),
        admin_id=admin_id,
    )
    return installation.id


def _actions(services: ServiceContainer) -> list[str]:
    return [row.action for row in services.repositories.activity_log.iter_entries_ordered()]


# -- auth ---------------------------------------------------------------------------------


def test_auth_login_lockout_logout_and_password_change_invalidation(
    services: ServiceContainer,
) -> None:
    """5 failures lock for 15 minutes, then reset; set-password, logout and deactivate cut off."""
    _seed_admin(services)
    t0 = datetime.now(UTC) - timedelta(minutes=30)

    for i in range(5):
        with pytest.raises(UnauthenticatedError, match="Invalid email or password"):
            services.auth.login(
                email="omar@maatora.com", password="WrongPass999", now=t0 + timedelta(seconds=i)
            )

    # The right password is refused while locked (same generic message).
    with pytest.raises(UnauthenticatedError, match="Invalid email or password"):
        services.auth.login(
            email="omar@maatora.com", password=PASSWORD, now=t0 + timedelta(minutes=10)
        )

    # After 15 minutes the lock expires, the counter resets and sign-in works (email is trimmed).
    first = services.auth.login(
        email="  OMAR@MAATORA.COM ", password=PASSWORD, now=t0 + timedelta(minutes=16)
    )
    assert first.admin.email == "omar@maatora.com"
    attempt = services.repositories.admins.lock_sign_in_attempt(
        email="omar@maatora.com", now=t0 + timedelta(minutes=16)
    )
    assert attempt.failed_count == 0
    assert attempt.locked_until is None

    verified = services.auth.verify_session(token=first.token, now=t0 + timedelta(minutes=17))
    assert verified.admin.email == "omar@maatora.com"
    assert verified.refreshed_token is not None
    assert (
        services.auth.verify_session(token=first.token, refresh_sliding=False).refreshed_token
        is None
    )

    # set-password stamps password_changed_at: the older session gets SESSION_EXPIRED.
    services.auth.set_password(
        email="omar@maatora.com", password=NEW_PASSWORD, now=t0 + timedelta(minutes=18)
    )
    with pytest.raises(SessionExpiredError):
        services.auth.verify_session(token=first.token, now=t0 + timedelta(minutes=19))
    with pytest.raises(UnauthenticatedError):
        services.auth.login(email="omar@maatora.com", password=PASSWORD)

    # A fresh sign-in, then logout revokes that token.
    second = services.auth.login(email="omar@maatora.com", password=NEW_PASSWORD)
    session = services.auth.verify_session(token=second.token)
    services.auth.logout(verified=session)
    with pytest.raises(UnauthenticatedError, match="signed out"):
        services.auth.verify_session(token=second.token)

    # Deactivation cuts off a live session and blocks new sign-ins.
    third = services.auth.login(email="omar@maatora.com", password=NEW_PASSWORD)
    services.auth.deactivate_admin(email="omar@maatora.com")
    with pytest.raises(UnauthenticatedError, match="inactive"):
        services.auth.verify_session(token=third.token)
    with pytest.raises(UnauthenticatedError):
        services.auth.login(email="omar@maatora.com", password=NEW_PASSWORD)

    actions = _actions(services)
    assert actions.count("auth.sign_in_failed") == 8
    assert actions.count("auth.signed_in") == 3
    assert actions.count("auth.signed_out") == 1
    assert actions[0] == "admin.created"
    assert "admin.password_set" in actions
    assert actions[-2:] == ["admin.deactivated", "auth.sign_in_failed"]
    assert services.activity.verify_log_chain().ok is True


def test_create_admin_rejects_weak_password_blank_name_and_duplicate_email(
    services: ServiceContainer,
) -> None:
    """P002 rules: password >= 10 chars with a letter and a digit, name required, unique email."""
    for bad_password in ("Short1", "onlylettersonly", "123456789012"):
        with pytest.raises(ValueError):
            services.auth.create_admin(
                full_name="Omar Riad", email="omar@maatora.com", password=bad_password
            )
    with pytest.raises(ValueError):
        services.auth.create_admin(full_name="   ", email="omar@maatora.com", password=PASSWORD)

    _seed_admin(services)
    with pytest.raises(AlreadyExistsError):
        services.auth.create_admin(full_name="Other", email="OMAR@MAATORA.COM", password=PASSWORD)
    assert _actions(services) == ["admin.created"]


# -- activity log -------------------------------------------------------------------------


def test_activity_log_hash_chain_and_tamper_detection(
    store: InMemoryStore, services: ServiceContainer
) -> None:
    """Writes chain SHA-256 hashes; a modified or deleted row is caught at the right id."""
    admin_id = _seed_admin(services)
    cid = _seed_company(services, admin_id)
    services.companies.update_company(
        company_id=cid,
        payload=CompanyUpdate(version=1, contact_name="Updated Contact"),
        admin_id=admin_id,
    )

    check = services.activity.verify_log_chain()
    assert check.ok is True
    assert check.row_count == 3
    assert check.latest_hash == store.activity_log[3].hash

    listed = services.activity.list_activity_log(
        query=ActivityLogQuery.model_validate({"company_id": cid})
    )
    assert listed.total == 2
    assert [item.action for item in listed.items] == ["company.updated", "company.created"]
    assert listed.items[0].details == {
        "changes": {"contact_name": {"old": "Khaled Hassan", "new": "Updated Contact"}}
    }
    assert listed.items[0].admin_name == "Omar Riad"
    assert listed.items[0].company_name == "Nile Cold Chain"
    assert [c.name for c in listed.filter_options.companies] == ["Nile Cold Chain"]
    assert set(listed.filter_options.actions) == {
        "admin.created",
        "company.created",
        "company.updated",
    }

    # Tampering with a stored row's payload breaks verification at that row.
    original_details = store.activity_log[2].details
    store.activity_log[2].details = {"name": "TAMPERED"}
    tampered = services.activity.verify_log_chain()
    assert tampered.ok is False
    assert tampered.first_invalid_id == 2
    assert tampered.row_count == 1
    assert tampered.reason is not None and "hash mismatch" in tampered.reason

    # Put it back, then delete a row: the next row's prev_hash no longer matches.
    store.activity_log[2].details = original_details
    assert services.activity.verify_log_chain().ok is True
    del store.activity_log[2]
    deleted = services.activity.verify_log_chain()
    assert deleted.ok is False
    assert deleted.first_invalid_id == 3
    assert deleted.reason is not None and "prev_hash mismatch" in deleted.reason


# -- companies ----------------------------------------------------------------------------


def test_companies_contracts_and_optimistic_locking(services: ServiceContainer) -> None:
    """Version check, field-diff logging, no-op edits, unique names and contracts."""
    admin_id = _seed_admin(services)
    cid = _seed_company(services, admin_id)
    assert services.companies.get_company(company_id=cid).contact_phone == "+201012345678"

    with pytest.raises(AlreadyExistsError):
        _seed_company(services, admin_id, name="  nile COLD chain ")

    updated = services.companies.update_company(
        company_id=cid,
        payload=CompanyUpdate(version=1, name="Nile Cold Logistics"),
        admin_id=admin_id,
    )
    assert updated.version == 2
    assert updated.name == "Nile Cold Logistics"

    with pytest.raises(EditConflictError):
        services.companies.update_company(
            company_id=cid,
            payload=CompanyUpdate(version=1, name="Stale Edit"),
            admin_id=admin_id,
        )

    # A no-op edit keeps the version and writes no activity row.
    noop = services.companies.update_company(
        company_id=cid,
        payload=CompanyUpdate(version=2, name="Nile Cold Logistics"),
        admin_id=admin_id,
    )
    assert noop.version == 2
    assert _actions(services).count("company.updated") == 1

    file_id = uuid4()
    contract = services.companies.add_contract(
        company_id=cid,
        payload=ContractCreate(
            number="CNT-001",
            contractor_name="Maatora Corp",
            signed_on=date(2026, 1, 10),
            starts_on=date(2026, 1, 15),
            ends_on=date(2027, 1, 15),
        ),
        file_id=file_id,
        original_name="contract-2026.pdf",
        content_type="application/pdf",
        size_bytes=1024,
        admin_id=admin_id,
    )
    assert contract.pdf_original_name == "contract-2026.pdf"
    assert contract.pdf_file_id == file_id
    assert contract.version == 1
    contracts = services.companies.list_contracts(company_id=cid)
    assert contracts.total == 1
    meta = services.companies.get_contract_pdf_meta(company_id=cid, contract_id=contract.id)
    assert meta.id == file_id
    assert meta.size_bytes == 1024

    with pytest.raises(ValidationFailedError, match="end date"):
        services.companies.update_contract(
            company_id=cid,
            contract_id=contract.id,
            payload=ContractUpdate(version=1, ends_on=date(2026, 1, 1)),
            admin_id=admin_id,
        )
    edited = services.companies.update_contract(
        company_id=cid,
        contract_id=contract.id,
        payload=ContractUpdate(version=1, contractor_name="Maatora Egypt"),
        admin_id=admin_id,
    )
    assert edited.version == 2
    assert edited.contractor_name == "Maatora Egypt"
    with pytest.raises(EditConflictError):
        services.companies.update_contract(
            company_id=cid,
            contract_id=contract.id,
            payload=ContractUpdate(version=1, number="CNT-002"),
            admin_id=admin_id,
        )

    listed = services.companies.list_companies(status="active")
    assert listed.total == 1
    assert listed.items[0].name == "Nile Cold Logistics"
    assert services.activity.verify_log_chain().ok is True


# -- shared validation fixtures -----------------------------------------------------------


def test_shared_plate_and_purchase_fixtures() -> None:
    """The JSON fixtures shared with the frontend agree with the backend validators."""
    plates = json.loads((FIXTURES_DIR / "plates.json").read_text(encoding="utf-8"))
    assert len(plates["valid"]) >= 8
    assert len(plates["invalid"]) >= 12
    for case in plates["valid"]:
        assert normalize_plate(case["input"]) == case["expected"], case["note"]
        assert validate_egyptian_plate(case["input"]) == case["expected"], case["note"]
    for case in plates["invalid"]:
        assert isinstance(normalize_plate(case["input"]), str), case["note"]
        with pytest.raises(ValueError):
            validate_egyptian_plate(case["input"])

    purchases = json.loads((FIXTURES_DIR / "purchases.json").read_text(encoding="utf-8"))
    assert len(purchases["valid"]) >= 4
    assert len(purchases["invalid"]) >= 8

    def _coerce(raw: dict[str, str]) -> dict[str, Any]:
        return {
            "purchased_on": raw["purchased_on"],
            "model": raw["model"],
            "quantity": raw["quantity"],
            "bought_by": raw["bought_by"],
            "received_by": raw["received_by"],
            "supplier": raw["supplier"] or None,
            "total_cost": raw["total_cost"] or None,
        }

    for case in purchases["valid"]:
        parsed = PurchaseCreate.model_validate(_coerce(case["input"]))
        assert parsed.quantity >= 1, case["note"]
    for case in purchases["invalid"]:
        with pytest.raises(ValidationError):
            PurchaseCreate.model_validate(_coerce(case["input"]))


# -- trucks and drivers -------------------------------------------------------------------


def test_trucks_drivers_archive_restore_and_90day_cleanup(services: ServiceContainer) -> None:
    """Plates and phones normalise, archive/restore keep uniqueness, cleanup purges at 90 days."""
    admin_id = _seed_admin(services)
    cid = _seed_company(services, admin_id)

    truck = services.trucks.create_truck(
        company_id=cid,
        payload=TruckCreate(plate="أ ب ج ١٢٣٤", model="Mercedes Actros"),
        admin_id=admin_id,
    )
    assert truck.plate == "ابج1234"
    with pytest.raises(AlreadyExistsError):
        services.trucks.create_truck(
            company_id=cid, payload=TruckCreate(plate="ابج 1234"), admin_id=admin_id
        )

    driver = services.drivers.create_driver(
        company_id=cid,
        payload=DriverCreate(full_name="Ahmed Ali", phone="01098765432"),
        admin_id=admin_id,
    )
    assert driver.phone == "+201098765432"
    with pytest.raises(AlreadyExistsError):
        services.drivers.create_driver(
            company_id=cid,
            payload=DriverCreate(full_name="Other Driver", phone="+20 109 876 5432"),
            admin_id=admin_id,
        )

    # Update (version 1 -> 2), stale edit, archive (-> 3), archived edit guard, restore (-> 4).
    edited = services.trucks.update_truck(
        company_id=cid,
        truck_id=truck.id,
        payload=TruckUpdate(version=1, note="Reefer unit"),
        admin_id=admin_id,
    )
    assert edited.version == 2
    with pytest.raises(EditConflictError):
        services.trucks.update_truck(
            company_id=cid,
            truck_id=truck.id,
            payload=TruckUpdate(version=1, note="Stale"),
            admin_id=admin_id,
        )
    archived = services.trucks.archive_truck(company_id=cid, truck_id=truck.id, admin_id=admin_id)
    assert archived.archived_at is not None
    assert archived.version == 3
    with pytest.raises(InvalidTransitionError):
        services.trucks.update_truck(
            company_id=cid,
            truck_id=truck.id,
            payload=TruckUpdate(version=3, model="Volvo"),
            admin_id=admin_id,
        )
    with pytest.raises(InvalidTransitionError):
        services.trucks.archive_truck(company_id=cid, truck_id=truck.id, admin_id=admin_id)
    assert services.trucks.list_trucks(company_id=cid).total == 0
    assert services.trucks.list_trucks(company_id=cid, show_archived=True).total == 1

    # While archived, its plate is free; restoring then collides with the new truck.
    other = services.trucks.create_truck(
        company_id=cid, payload=TruckCreate(plate="ابج1234"), admin_id=admin_id
    )
    with pytest.raises(AlreadyExistsError):
        services.trucks.restore_truck(company_id=cid, truck_id=truck.id, admin_id=admin_id)
    services.trucks.archive_truck(company_id=cid, truck_id=other.id, admin_id=admin_id)
    restored = services.trucks.restore_truck(company_id=cid, truck_id=truck.id, admin_id=admin_id)
    assert restored.archived_at is None
    assert restored.version == 4

    edited_driver = services.drivers.update_driver(
        company_id=cid,
        driver_id=driver.id,
        payload=DriverUpdate(version=1, full_name="Ahmed M. Ali"),
        admin_id=admin_id,
    )
    assert edited_driver.version == 2
    archived_driver = services.drivers.archive_driver(
        company_id=cid, driver_id=driver.id, admin_id=admin_id
    )
    assert archived_driver.archived_at is not None

    # 89 days later nothing is purged; 91 days later the archived driver and truck are gone.
    soon = services.cleanup.run_cleanup_and_commit(now=datetime.now(UTC) + timedelta(days=89))
    assert soon.acquired_lock is True
    assert soon.removed_counts == {"trucks": 0, "drivers": 0}
    later = services.cleanup.run_cleanup_and_commit(now=datetime.now(UTC) + timedelta(days=91))
    assert later.removed_counts == {"trucks": 1, "drivers": 1}
    assert (
        services.repositories.drivers.get_driver_for_company(company_id=cid, driver_id=driver.id)
        is None
    )
    assert (
        services.repositories.trucks.get_truck_for_company(company_id=cid, truck_id=other.id)
        is None
    )
    assert services.trucks.list_trucks(company_id=cid).items[0].id == truck.id

    actions = _actions(services)
    assert "truck.removed_for_good" in actions
    assert "driver.removed_for_good" in actions
    assert services.activity.verify_log_chain().ok is True


# -- stock, installations, subscriptions, alerts ------------------------------------------


def test_stock_installations_subscriptions_fault_alerts_and_repair(
    services: ServiceContainer,
) -> None:
    """Purchase cap, install -> subscription, fault -> alert, acknowledge, repair, remove."""
    admin_id = _seed_admin(services)
    cid = _seed_company(services, admin_id)
    truck = services.trucks.create_truck(
        company_id=cid, payload=TruckCreate(plate="س ص ع 555"), admin_id=admin_id
    )

    purchase_id, device_id = _seed_device(services, admin_id, code="DEV-001")
    assert services.stock.get_purchase(purchase_id=purchase_id).registered_count == 1

    # The purchase quantity caps registrations; codes are unique.
    with pytest.raises(InvalidTransitionError):
        services.stock.register_device(
            payload=DeviceCreate(purchase_id=purchase_id, code="DEV-002", serial_number="SN-2"),
            admin_id=admin_id,
        )
    with pytest.raises(AlreadyExistsError):
        services.stock.update_device(
            device_id=_seed_device(services, admin_id, code="DEV-OTHER")[1],
            payload=DeviceUpdate(version=1, code="DEV-001"),
            admin_id=admin_id,
        )
    # Only Fault devices can be marked repaired.
    with pytest.raises(InvalidTransitionError):
        services.stock.mark_repaired(device_id=device_id, admin_id=admin_id)

    # Install -> device installed, open subscription, truck cannot be archived.
    _install(
        services,
        admin_id,
        device_id=device_id,
        truck_id=truck.id,
        company_id=cid,
        installed_on=date(2026, 11, 5),
    )
    assert services.stock.get_device(device_id=device_id).status == "installed"
    subs = services.companies.list_subscriptions(company_id=cid)
    assert subs.total == 1
    assert subs.items[0].ends_on is None
    assert subs.items[0].starts_on == date(2026, 11, 5)
    with pytest.raises(DeviceInstalledError):
        services.trucks.archive_truck(company_id=cid, truck_id=truck.id, admin_id=admin_id)
    with pytest.raises(DeviceInstalledError):
        services.stock.archive_device(device_id=device_id, admin_id=admin_id)
    with pytest.raises(DeviceInstalledError):
        _install(
            services,
            admin_id,
            device_id=device_id,
            truck_id=truck.id,
            installed_on=date(2026, 11, 6),
        )

    # The purchase date cannot move after the earliest installation.
    with pytest.raises(ValidationFailedError):
        services.stock.update_purchase(
            purchase_id=purchase_id,
            payload=PurchaseUpdate(version=1, purchased_on=date(2026, 11, 10)),
            admin_id=admin_id,
        )

    # Fault on an installed device: installation ends, subscription closes, alert opens.
    faulted = services.stock.mark_fault(
        device_id=device_id,
        payload=MarkFaultRequest(
            fault_on=date(2026, 11, 10),
            fault_note="Temperature probe dead",
            company_id=cid,
            removed_by_name="Tech Samy",
            removed_by_phone="01112345678",
        ),
        admin_id=admin_id,
    )
    assert faulted.status == "fault"
    assert faulted.fault_on == date(2026, 11, 10)
    assert services.companies.list_subscriptions(company_id=cid).items[0].ends_on == date(
        2026, 11, 10
    )
    history = services.installations.list_company_devices(company_id=cid)
    assert history.items[0].end_reason == "fault"

    alerts = services.alerts.list_company_alerts(company_id=cid, status="open")
    assert alerts.total == 1
    alert = alerts.items[0]
    assert alert.device_code == "DEV-001"
    assert alert.fault_note == "Temperature probe dead"
    acked = services.alerts.acknowledge_alert(alert_id=alert.id, admin_id=admin_id, company_id=cid)
    assert acked.acknowledged_by == admin_id
    assert acked.acknowledged_by_name == "Omar Riad"
    with pytest.raises(InvalidTransitionError):
        services.alerts.acknowledge_alert(alert_id=alert.id, admin_id=admin_id)

    # Repair returns the device to stock and resolves its open alerts.
    repaired = services.stock.mark_repaired(device_id=device_id, admin_id=admin_id)
    assert repaired.status == "in_stock"
    assert repaired.fault_on is None
    assert services.alerts.list_company_alerts(company_id=cid, status="open").total == 0
    resolved = services.alerts.list_company_alerts(company_id=cid, status="resolved")
    assert resolved.total == 1
    assert resolved.items[0].resolved_at is not None

    # Reinstall (not before the last removal date), then remove.
    with pytest.raises(ValidationFailedError):
        _install(
            services,
            admin_id,
            device_id=device_id,
            truck_id=truck.id,
            installed_on=date(2026, 11, 9),
        )
    _install(
        services, admin_id, device_id=device_id, truck_id=truck.id, installed_on=date(2026, 11, 15)
    )
    with pytest.raises(ValidationFailedError):
        services.installations.remove_device(
            device_id=device_id,
            payload=DeviceRemoveRequest(
                removed_by_name="Tech Samy",
                removed_by_phone="01112345678",
                removed_on=date(2026, 11, 14),
            ),
            admin_id=admin_id,
        )
    removed = services.installations.remove_device(
        device_id=device_id,
        payload=DeviceRemoveRequest(
            removed_by_name="Tech Samy",
            removed_by_phone="01112345678",
            removed_on=date(2026, 11, 16),
        ),
        admin_id=admin_id,
    )
    assert removed.end_reason == "removed"
    assert removed.removed_on == date(2026, 11, 16)
    assert services.stock.get_device(device_id=device_id).status == "in_stock"
    subs_after = services.companies.list_subscriptions(company_id=cid)
    assert subs_after.total == 2
    assert all(sub.ends_on is not None for sub in subs_after.items)
    with pytest.raises(InvalidTransitionError):
        services.installations.remove_device(
            device_id=device_id,
            payload=DeviceRemoveRequest(
                removed_by_name="Tech Samy",
                removed_by_phone="01112345678",
                removed_on=date(2026, 11, 16),
            ),
            admin_id=admin_id,
        )

    # Archive an in-stock device, restore it; the truck can now be archived.
    assert services.stock.archive_device(device_id=device_id, admin_id=admin_id).status == (
        "archived"
    )
    assert services.stock.restore_device(device_id=device_id, admin_id=admin_id).status == (
        "in_stock"
    )
    services.trucks.archive_truck(company_id=cid, truck_id=truck.id, admin_id=admin_id)
    assert services.activity.verify_log_chain().ok is True


# -- shipments, live tracking and 7-day stats ---------------------------------------------


def test_shipments_double_booking_swaps_live_tracking_and_7day_stats(
    services: ServiceContainer,
) -> None:
    """Booking guards, In Progress swaps, live readings and the company's 7-day stats."""
    admin_id = _seed_admin(services)
    cid = _seed_company(services, admin_id)
    inactive_cid = _seed_company(services, admin_id, name="Paused Co", is_active=False)

    # A Draft on an inactive company saves with a warning; Planned is refused.
    draft = services.shipments.create_shipment(
        payload=ShipmentCreate(status="draft", company_id=inactive_cid), admin_id=admin_id
    )
    assert draft.warning is not None
    assert draft.code == "S-101"

    t1 = services.trucks.create_truck(
        company_id=cid, payload=TruckCreate(plate="ن و ه 100"), admin_id=admin_id
    )
    t2 = services.trucks.create_truck(
        company_id=cid, payload=TruckCreate(plate="ن و ه 200"), admin_id=admin_id
    )
    d1 = services.drivers.create_driver(
        company_id=cid,
        payload=DriverCreate(full_name="Driver One", phone="01011112222"),
        admin_id=admin_id,
    )
    d2 = services.drivers.create_driver(
        company_id=cid,
        payload=DriverCreate(full_name="Driver Two", phone="01033334444"),
        admin_id=admin_id,
    )
    _, dev_id = _seed_device(services, admin_id, code="DEV-LIVE", quantity=2)
    _install(services, admin_id, device_id=dev_id, truck_id=t1.id, installed_on=date(2026, 11, 2))

    now = datetime.now(UTC)

    def _planned(truck_id: int, driver_id: int, company_id: int = cid) -> ShipmentCreate:
        return ShipmentCreate(
            status="planned",
            company_id=company_id,
            truck_id=truck_id,
            driver_id=driver_id,
            origin="Cairo",
            destination="Alexandria",
            temp_min_c=Decimal("2.0"),
            temp_max_c=Decimal("8.0"),
            planned_start=now - timedelta(hours=1),
            planned_end=now + timedelta(hours=5),
        )

    # Draft cannot jump to In Progress; an inactive company cannot get a Planned shipment.
    with pytest.raises(InvalidTransitionError):
        services.shipments.transition_shipment(
            shipment_id=draft.id,
            payload=ShipmentTransitionRequest(to="in_progress", version=1),
            admin_id=admin_id,
        )
    inactive_truck = services.trucks.create_truck(
        company_id=inactive_cid, payload=TruckCreate(plate="ق ٣٣٣"), admin_id=admin_id
    )
    inactive_driver = services.drivers.create_driver(
        company_id=inactive_cid,
        payload=DriverCreate(full_name="Paused Driver", phone="01055556666"),
        admin_id=admin_id,
    )
    with pytest.raises(InvalidTransitionError, match="inactive"):
        services.shipments.create_shipment(
            payload=_planned(inactive_truck.id, inactive_driver.id, company_id=inactive_cid),
            admin_id=admin_id,
        )

    # Planned requires every field.
    with pytest.raises(ValidationFailedError):
        services.shipments.create_shipment(
            payload=ShipmentCreate(status="planned", company_id=cid), admin_id=admin_id
        )

    s1 = services.shipments.create_shipment(payload=_planned(t1.id, d1.id), admin_id=admin_id)
    assert s1.status == "planned"
    assert s1.device_code == "DEV-LIVE"

    # Double booking the same truck, or the same driver, is refused with ALREADY_BOOKED.
    with pytest.raises(AlreadyBookedError) as truck_clash:
        services.shipments.create_shipment(payload=_planned(t1.id, d2.id), admin_id=admin_id)
    assert truck_clash.value.details["field"] == "truck_id"
    assert truck_clash.value.details["shipment_code"] == s1.code
    with pytest.raises(AlreadyBookedError) as driver_clash:
        services.shipments.create_shipment(payload=_planned(t2.id, d1.id), admin_id=admin_id)
    assert driver_clash.value.details["field"] == "driver_id"

    # Archiving a busy driver needs confirmation.
    with pytest.raises(ConfirmRequiredError):
        services.drivers.archive_driver(company_id=cid, driver_id=d1.id, admin_id=admin_id)

    # Live data is only for In Progress shipments.
    with pytest.raises(NotInProgressError):
        services.live.get_shipment_live_data(
            shipment_id=s1.id, admin_id=admin_id, session_jti=uuid4()
        )

    s1 = services.shipments.transition_shipment(
        shipment_id=s1.id,
        payload=ShipmentTransitionRequest(to="in_progress", version=s1.version),
        admin_id=admin_id,
    )
    assert s1.status == "in_progress"
    assert s1.actual_start is not None

    # No reading yet: device shown, offline. Then an out-of-range reading arrives.
    jti = uuid4()
    empty = services.live.get_shipment_live_data(
        shipment_id=s1.id, admin_id=admin_id, session_jti=jti, opened=True
    )
    assert empty.reading is None
    assert empty.is_offline is True
    assert empty.device is not None and empty.device.code == "DEV-LIVE"

    reading_ts = datetime.now(UTC)
    check_now = reading_ts + timedelta(seconds=10)
    services.live.record_telemetry_reading(
        payload=TelemetryReadingCreate(
            device_id=dev_id,
            recorded_at=reading_ts,
            latitude=Decimal("30.0444"),
            longitude=Decimal("31.2357"),
            temperature_c=Decimal("12.5"),
            device_status="Cooling",
            warning_note="Door sensor check",
        )
    )
    live = services.live.get_shipment_live_data(
        shipment_id=s1.id, admin_id=admin_id, session_jti=jti, now=check_now
    )
    assert live.out_of_range is True
    assert live.is_offline is False
    assert live.reading is not None and live.reading.temperature_c == Decimal("12.5")
    assert "Door sensor check" in live.warnings
    # The poll within 90 seconds of the explicit open writes no second live_data.opened row.
    assert _actions(services).count("live_data.opened") == 1

    # Offline once the latest reading is older than the offline threshold.
    stale = services.live.get_shipment_live_data(
        shipment_id=s1.id,
        admin_id=admin_id,
        session_jti=jti,
        now=reading_ts + timedelta(hours=1),
    )
    assert stale.is_offline is True

    # 7-day company stats.
    stats = services.activity_stats.get_company_activity_stats(company_id=cid, now=check_now)
    assert stats.shipments_by_status.in_progress == 1
    assert stats.readings_out_of_limits == 1
    assert stats.devices_online == 1
    assert stats.devices_offline == 0
    assert stats.trucks_with_data == 1
    assert len(stats.daily) == 7
    assert stats.window_end - stats.window_start == timedelta(days=6)

    # In Progress: only truck/driver swaps, never clearing them; an archived truck cannot join.
    with pytest.raises(InvalidTransitionError):
        services.shipments.update_shipment(
            shipment_id=s1.id,
            payload=ShipmentUpdate(version=s1.version, origin="Aswan"),
            admin_id=admin_id,
        )
    with pytest.raises(ValidationFailedError):
        services.shipments.update_shipment(
            shipment_id=s1.id,
            payload=ShipmentUpdate(version=s1.version, driver_id=None),
            admin_id=admin_id,
        )
    with pytest.raises(EditConflictError):
        services.shipments.update_shipment(
            shipment_id=s1.id,
            payload=ShipmentUpdate(version=s1.version - 1, truck_id=t2.id),
            admin_id=admin_id,
        )
    s1 = services.shipments.update_shipment(
        shipment_id=s1.id,
        payload=ShipmentUpdate(version=s1.version, truck_id=t2.id, driver_id=d2.id),
        admin_id=admin_id,
    )
    assert s1.truck_id == t2.id
    assert s1.driver_id == d2.id

    # The freed driver archives without confirmation; the busy new truck needs it.
    services.drivers.archive_driver(company_id=cid, driver_id=d1.id, admin_id=admin_id)
    with pytest.raises(ConfirmRequiredError):
        services.trucks.archive_truck(company_id=cid, truck_id=t2.id, admin_id=admin_id)
    services.trucks.archive_truck(company_id=cid, truck_id=t2.id, admin_id=admin_id, confirm=True)

    with pytest.raises(InvalidTransitionError):
        services.shipments.transition_shipment(
            shipment_id=s1.id,
            payload=ShipmentTransitionRequest(to="draft", version=s1.version),
            admin_id=admin_id,
        )
    s1 = services.shipments.transition_shipment(
        shipment_id=s1.id,
        payload=ShipmentTransitionRequest(to="completed", version=s1.version),
        admin_id=admin_id,
    )
    assert s1.status == "completed"
    assert s1.actual_end is not None and s1.actual_start is not None
    assert s1.actual_end >= s1.actual_start
    with pytest.raises(InvalidTransitionError):
        services.shipments.update_shipment(
            shipment_id=s1.id,
            payload=ShipmentUpdate(version=s1.version, origin="Aswan"),
            admin_id=admin_id,
        )

    # Cancelling needs a reason and records who cancelled.
    s2 = services.shipments.create_shipment(payload=_planned(t1.id, d2.id), admin_id=admin_id)
    cancelled = services.shipments.transition_shipment(
        shipment_id=s2.id,
        payload=ShipmentTransitionRequest(to="cancelled", version=1, reason="Client postponed"),
        admin_id=admin_id,
    )
    assert cancelled.cancel_reason == "Client postponed"
    assert cancelled.cancelled_by == admin_id
    assert cancelled.cancelled_by_name == "Omar Riad"

    listed = services.shipments.list_shipments(company_id=cid, status="all")
    assert listed.total == 2
    assert services.activity.verify_log_chain().ok is True
