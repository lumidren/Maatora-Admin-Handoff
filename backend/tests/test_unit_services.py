"""Pure in-memory unit tests for all Maatora domain services (zero DB, zero HTTP)."""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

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
from app.repositories.inmemory import InMemoryStore
from app.schemas.activity_schemas import ActivityLogQuery
from app.schemas.company_schemas import CompanyCreate, CompanyUpdate, ContractCreate
from app.schemas.driver_schemas import DriverCreate, DriverUpdate
from app.schemas.installation_schemas import DeviceInstallRequest, DeviceRemoveRequest
from app.schemas.live_schemas import TelemetryReadingCreate
from app.schemas.plate import validate_egyptian_plate
from app.schemas.shipment_schemas import (
    ShipmentCreate,
    ShipmentTransitionRequest,
    ShipmentUpdate,
)
from app.schemas.stock_schemas import (
    DeviceCreate,
    MarkFaultRequest,
    PurchaseCreate,
    PurchaseUpdate,
)
from app.schemas.truck_schemas import TruckCreate, TruckUpdate
from app.services.container import ServiceContainer

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "shared" / "fixtures"


def _seed_admin(container: ServiceContainer) -> int:
    admin = container.auth.create_admin(
        full_name="Omar Admin",
        email="omar@maatora.com",
        password="StrongPassword123!",
    )
    return admin.id


def _seed_company(
    container: ServiceContainer,
    admin_id: int,
    *,
    name: str = "Nile Cold Chain",
    is_active: bool = True,
) -> int:
    company = container.companies.create_company(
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


def test_auth_login_lockout_logout_and_password_change_invalidation(
    container: ServiceContainer,
) -> None:
    _seed_admin(container)
    t0 = datetime.now(UTC) - timedelta(minutes=16)

    # 5 failed logins trigger 15-minute lockout
    for i in range(5):
        with pytest.raises(UnauthenticatedError):
            container.auth.login(
                email="omar@maatora.com",
                password="WrongPassword99!",
                now=t0 + timedelta(seconds=i),
            )

    # Even the right password is rejected while locked
    with pytest.raises(UnauthenticatedError):
        container.auth.login(
            email="omar@maatora.com",
            password="StrongPassword123!",
            now=t0 + timedelta(minutes=5),
        )

    # After 15 minutes lockout expires and login succeeds
    login_res = container.auth.login(
        email="omar@maatora.com",
        password="StrongPassword123!",
        now=t0 + timedelta(minutes=16),
    )
    verified = container.auth.verify_session(
        token=login_res.token,
        now=t0 + timedelta(minutes=17),
    )
    assert verified.admin.email == "omar@maatora.com"
    assert verified.refreshed_token is not None

    # Password change invalidates old sessions with SESSION_EXPIRED
    container.auth.set_password(email="omar@maatora.com", new_password="NewPassword456!")
    with pytest.raises(SessionExpiredError):
        container.auth.verify_session(token=login_res.token, now=t0 + timedelta(minutes=18))

    # Fresh login + logout revokes token
    login2 = container.auth.login(email="omar@maatora.com", password="NewPassword456!")
    v2 = container.auth.verify_session(token=login2.token)
    container.auth.logout(admin_id=v2.admin.id, jti=v2.jti, auth_time=v2.auth_time)
    with pytest.raises(UnauthenticatedError):
        container.auth.verify_session(token=login2.token)

    # Deactivating admin invalidates active sessions
    login3 = container.auth.login(email="omar@maatora.com", password="NewPassword456!")
    container.auth.deactivate_admin(email="omar@maatora.com")
    with pytest.raises(UnauthenticatedError):
        container.auth.verify_session(token=login3.token)


def test_activity_log_hash_chain_and_tamper_detection(
    store: InMemoryStore, container: ServiceContainer
) -> None:
    admin_id = _seed_admin(container)
    cid = _seed_company(container, admin_id)
    container.companies.update_company(
        company_id=cid,
        payload=CompanyUpdate(version=1, contact_name="Updated Contact"),
        admin_id=admin_id,
    )

    check = container.activity.verify_log_chain()
    assert check.ok is True
    assert check.row_count == 3

    listed = container.activity.list_activity_log(ActivityLogQuery(company_id=cid))
    assert listed.total == 2
    assert listed.items[0].details == {
        "changes": {"contact_name": {"old": "Khaled Hassan", "new": "Updated Contact"}}
    }

    # Tampering with a stored row breaks verification
    store.activity_logs[1] = store.activity_logs[1].model_copy(
        update={"details": {"name": "TAMPERED"}}
    )
    tampered_check = container.activity.verify_log_chain()
    assert tampered_check.ok is False
    assert tampered_check.first_invalid_id == store.activity_logs[1].id


def test_companies_contracts_and_optimistic_locking(container: ServiceContainer) -> None:
    admin_id = _seed_admin(container)
    cid = _seed_company(container, admin_id)

    updated = container.companies.update_company(
        company_id=cid,
        payload=CompanyUpdate(version=1, name="Nile Cold Logistics"),
        admin_id=admin_id,
    )
    assert updated.version == 2

    with pytest.raises(EditConflictError):
        container.companies.update_company(
            company_id=cid,
            payload=CompanyUpdate(version=1, name="Stale Edit"),
            admin_id=admin_id,
        )

    file_id = uuid4()
    container.companies.register_stored_file(
        file_id=file_id,
        original_name="contract-2026.pdf",
        content_type="application/pdf",
        size_bytes=1024,
        admin_id=admin_id,
    )
    contract = container.companies.create_contract(
        company_id=cid,
        payload=ContractCreate(
            number="CNT-001",
            contractor_name="Maatora Corp",
            signed_on=date(2026, 1, 10),
            starts_on=date(2026, 1, 15),
            ends_on=date(2027, 1, 15),
        ),
        pdf_file_id=file_id,
        admin_id=admin_id,
    )
    assert contract.pdf_original_name == "contract-2026.pdf"
    assert len(container.companies.list_contracts(cid)) == 1


def test_shared_plate_and_purchase_fixtures() -> None:
    plates = json.loads((FIXTURES_DIR / "plates.json").read_text(encoding="utf-8"))
    for case in plates["valid"]:
        assert validate_egyptian_plate(case["input"]) == case["expected"]
    for bad in plates["invalid"]:
        with pytest.raises(ValueError):
            validate_egyptian_plate(bad["input"])

    purchases = json.loads((FIXTURES_DIR / "purchases.json").read_text(encoding="utf-8"))
    for case in purchases["valid"]:
        data = {
            k: (None if k in {"supplier", "total_cost"} and v == "" else v)
            for k, v in case["input"].items()
        }
        parsed = PurchaseCreate.model_validate(data)
        assert parsed.model == case["input"]["model"].strip()
    for bad in purchases["invalid"]:
        data = {
            k: (None if k in {"supplier", "total_cost"} and v == "" else v)
            for k, v in bad["input"].items()
        }
        with pytest.raises(ValueError):
            PurchaseCreate.model_validate(data)


def test_trucks_drivers_archive_restore_and_90day_cleanup(
    store: InMemoryStore, container: ServiceContainer
) -> None:
    admin_id = _seed_admin(container)
    cid = _seed_company(container, admin_id)

    truck = container.trucks.create_truck(
        company_id=cid,
        payload=TruckCreate(plate="أ ب ج ١٢٣٤", model="Mercedes Actros"),
        admin_id=admin_id,
    )
    assert truck.plate == "ابج1234"

    with pytest.raises(AlreadyExistsError):
        container.trucks.create_truck(
            company_id=cid, payload=TruckCreate(plate="ابج 1234"), admin_id=admin_id
        )

    driver = container.drivers.create_driver(
        company_id=cid,
        payload=DriverCreate(full_name="Ahmed Ali", phone="01098765432"),
        admin_id=admin_id,
    )
    assert driver.phone == "+201098765432"

    # Update + archive + restore
    t2 = container.trucks.update_truck(
        company_id=cid,
        truck_id=truck.id,
        payload=TruckUpdate(version=1, note="Reefer unit"),
        admin_id=admin_id,
    )
    archived = container.trucks.archive_truck(
        company_id=cid, truck_id=truck.id, version=t2.version, confirm=False, admin_id=admin_id
    )
    assert archived.archived_at is not None

    restored = container.trucks.restore_truck(
        company_id=cid, truck_id=truck.id, version=archived.version, admin_id=admin_id
    )
    assert restored.archived_at is None

    # 90-day cleanup purges old archived drivers/trucks with no history
    d2 = container.drivers.update_driver(
        company_id=cid,
        driver_id=driver.id,
        payload=DriverUpdate(version=1, full_name="Ahmed M. Ali"),
        admin_id=admin_id,
    )
    archived_d = container.drivers.archive_driver(
        company_id=cid, driver_id=driver.id, version=d2.version, confirm=False, admin_id=admin_id
    )
    old_ts = datetime.now(UTC) - timedelta(days=95)
    store.drivers[archived_d.id] = store.drivers[archived_d.id].model_copy(
        update={"archived_at": old_ts}
    )
    summary = container.cleanup.run_cleanup()
    assert summary.removed_counts["drivers"] == 1
    assert container.repos.drivers.get_by_id(company_id=cid, driver_id=driver.id) is None


def test_stock_installations_subscriptions_fault_alerts_and_repair(
    container: ServiceContainer,
) -> None:
    admin_id = _seed_admin(container)
    cid = _seed_company(container, admin_id)
    truck = container.trucks.create_truck(
        company_id=cid, payload=TruckCreate(plate="س ص ع 555"), admin_id=admin_id
    )

    purchase = container.stock.create_purchase(
        payload=PurchaseCreate(
            purchased_on=date(2026, 2, 1),
            model="MT-400",
            quantity=1,
            bought_by="Omar",
            received_by="Mustafa",
            total_cost=Decimal("2500.00"),
        ),
        receipt_file_id=None,
        admin_id=admin_id,
    )
    device = container.stock.create_device(
        payload=DeviceCreate(purchase_id=purchase.id, code="DEV-001", serial_number="SN-001"),
        admin_id=admin_id,
    )
    # Batch cap enforced
    with pytest.raises(ValidationFailedError):
        container.stock.create_device(
            payload=DeviceCreate(purchase_id=purchase.id, code="DEV-002", serial_number="SN-002"),
            admin_id=admin_id,
        )

    # Install device -> auto-creates subscription, blocks truck archive
    inst = container.installations.install_device(
        device_id=device.id,
        payload=DeviceInstallRequest(
            truck_id=truck.id,
            company_id=cid,
            installer_name="Tech Samy",
            installer_phone="01112345678",
            installed_on=date(2026, 2, 5),
        ),
        admin_id=admin_id,
    )
    assert inst.removed_at is None
    subs = container.companies.list_subscriptions(cid)
    assert len(subs) == 1 and subs[0].ends_on is None

    with pytest.raises(DeviceInstalledError):
        container.trucks.archive_truck(
            company_id=cid, truck_id=truck.id, version=1, confirm=False, admin_id=admin_id
        )

    # Purchase date cannot be moved after earliest installation
    with pytest.raises(ValidationFailedError):
        container.stock.update_purchase(
            purchase_id=purchase.id,
            payload=PurchaseUpdate(version=1, purchased_on=date(2026, 2, 10)),
            admin_id=admin_id,
        )

    # Report fault on installed device -> ends installation, closes subscription, creates alert
    faulted = container.stock.mark_fault(
        device_id=device.id,
        payload=MarkFaultRequest(
            fault_on=date(2026, 2, 10),
            fault_note="Temperature probe dead",
            company_id=cid,
            removed_by_name="Tech Samy",
            removed_by_phone="01112345678",
        ),
        admin_id=admin_id,
    )
    assert faulted.status == "fault"
    assert container.companies.list_subscriptions(cid)[0].ends_on == date(2026, 2, 10)

    alerts = container.alerts.list_company_alerts(company_id=cid, status="open")
    assert alerts.total == 1
    acked = container.alerts.acknowledge_alert(
        alert_id=alerts.items[0].id, admin_id=admin_id, company_id=cid
    )
    assert acked.acknowledged_by == admin_id

    # Mark repaired -> returns to in_stock and auto-resolves open alerts
    repaired = container.stock.mark_repaired(device_id=device.id, admin_id=admin_id)
    assert repaired.status == "in_stock"
    assert container.alerts.list_company_alerts(company_id=cid, status="open").total == 0
    assert container.alerts.list_company_alerts(company_id=cid, status="resolved").total == 1

    # Remove flow works on re-installed device
    container.installations.install_device(
        device_id=device.id,
        payload=DeviceInstallRequest(
            truck_id=truck.id,
            installer_name="Tech Samy",
            installer_phone="01112345678",
            installed_on=date(2026, 2, 15),
        ),
        admin_id=admin_id,
    )
    removed = container.installations.remove_device(
        device_id=device.id,
        payload=DeviceRemoveRequest(
            removed_by_name="Tech Samy",
            removed_by_phone="01112345678",
            removed_on=date(2026, 2, 16),
        ),
        admin_id=admin_id,
    )
    assert removed.end_reason == "removed"
    assert container.stock.get_device(device.id).status == "in_stock"


def test_shipments_double_booking_swaps_live_tracking_and_7day_stats(
    container: ServiceContainer,
) -> None:
    admin_id = _seed_admin(container)
    cid = _seed_company(container, admin_id)
    inactive_cid = _seed_company(container, admin_id, name="Paused Co", is_active=False)

    # Draft on inactive company succeeds with warning
    draft_warn = container.shipments.create_shipment(
        payload=ShipmentCreate(status="draft", company_id=inactive_cid),
        admin_id=admin_id,
    )
    assert draft_warn.warning is not None

    t1 = container.trucks.create_truck(
        company_id=cid, payload=TruckCreate(plate="ن و ه 100"), admin_id=admin_id
    )
    t2 = container.trucks.create_truck(
        company_id=cid, payload=TruckCreate(plate="ن و ه 200"), admin_id=admin_id
    )
    d1 = container.drivers.create_driver(
        company_id=cid,
        payload=DriverCreate(full_name="Driver One", phone="01011112222"),
        admin_id=admin_id,
    )
    purchase = container.stock.create_purchase(
        payload=PurchaseCreate(
            purchased_on=date(2026, 2, 1),
            model="MT-500",
            quantity=2,
            bought_by="Omar",
            received_by="Mustafa",
        ),
        receipt_file_id=None,
        admin_id=admin_id,
    )
    dev = container.stock.create_device(
        payload=DeviceCreate(purchase_id=purchase.id, code="DEV-LIVE", serial_number="SN-LIVE"),
        admin_id=admin_id,
    )
    container.installations.install_device(
        device_id=dev.id,
        payload=DeviceInstallRequest(
            truck_id=t1.id,
            installer_name="Tech",
            installer_phone="01122223333",
            installed_on=date(2026, 2, 2),
        ),
        admin_id=admin_id,
    )

    now = datetime.now(UTC)
    s1 = container.shipments.create_shipment(
        payload=ShipmentCreate(
            status="planned",
            company_id=cid,
            truck_id=t1.id,
            driver_id=d1.id,
            origin="Cairo",
            destination="Alexandria",
            temp_min_c=Decimal("2.0"),
            temp_max_c=Decimal("8.0"),
            planned_start=now + timedelta(hours=1),
            planned_end=now + timedelta(hours=5),
        ),
        admin_id=admin_id,
    )

    # Double-booking same truck fails with ALREADY_BOOKED
    with pytest.raises(AlreadyBookedError):
        container.shipments.create_shipment(
            payload=ShipmentCreate(
                status="planned",
                company_id=cid,
                truck_id=t1.id,
                driver_id=d1.id,
                origin="Giza",
                destination="Suez",
                temp_min_c=Decimal("2.0"),
                temp_max_c=Decimal("8.0"),
                planned_start=now + timedelta(hours=2),
                planned_end=now + timedelta(hours=6),
            ),
            admin_id=admin_id,
        )

    # Archiving busy driver without confirm raises CONFIRM_REQUIRED
    with pytest.raises(ConfirmRequiredError):
        container.drivers.archive_driver(
            company_id=cid, driver_id=d1.id, version=1, confirm=False, admin_id=admin_id
        )

    # Live data rejected while Planned
    with pytest.raises(NotInProgressError):
        container.live.get_shipment_live(shipment_id=s1.id, now=now)

    # Transition Planned -> In Progress
    s1 = container.shipments.transition_shipment(
        shipment_id=s1.id,
        payload=ShipmentTransitionRequest(to="in_progress", version=s1.version),
        admin_id=admin_id,
    )
    assert s1.status == "in_progress"

    # Ingest out-of-range telemetry reading (recorded after installation & shipment start)
    reading_ts = datetime.now(UTC) + timedelta(seconds=1)
    check_now = reading_ts + timedelta(seconds=10)
    container.live.ingest_reading(
        TelemetryReadingCreate(
            device_id=dev.id,
            recorded_at=reading_ts,
            latitude=Decimal("30.0444"),
            longitude=Decimal("31.2357"),
            temperature_c=Decimal("12.5"),
            device_status="ok",
        )
    )
    live = container.live.get_shipment_live(shipment_id=s1.id, now=check_now)
    assert live.out_of_range is True
    assert live.is_offline is False
    assert live.device is not None and live.device.code == "DEV-LIVE"

    # 7-day company stats reflect shipment + out-of-limits reading + online device
    stats = container.activity_stats.get_company_7day_stats(company_id=cid, now=check_now)
    assert stats.shipments_by_status.in_progress == 1
    assert stats.readings_out_of_limits == 1
    assert stats.devices_online == 1
    assert stats.trucks_with_data == 1
    assert len(stats.daily) == 7

    # In Progress allows truck swap, rejects origin edit
    with pytest.raises(InvalidTransitionError):
        container.shipments.update_shipment(
            shipment_id=s1.id,
            payload=ShipmentUpdate(version=s1.version, origin="Aswan"),
            admin_id=admin_id,
        )
    s1 = container.shipments.update_shipment(
        shipment_id=s1.id,
        payload=ShipmentUpdate(version=s1.version, truck_id=t2.id),
        admin_id=admin_id,
    )
    assert s1.truck_id == t2.id

    # Complete shipment
    s1 = container.shipments.transition_shipment(
        shipment_id=s1.id,
        payload=ShipmentTransitionRequest(to="completed", version=s1.version),
        admin_id=admin_id,
    )
    assert s1.status == "completed" and s1.actual_end is not None
