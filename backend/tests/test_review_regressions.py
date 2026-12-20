"""Regression tests for every finding caught in the independent adversarial review."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.core.errors import EditConflictError, UnauthenticatedError
from app.repositories.inmemory import InMemoryStore
from app.schemas.company_schemas import CompanyCreate, ContractCreate, ContractUpdate
from app.schemas.driver_schemas import DriverCreate, DriverUpdate
from app.schemas.installation_schemas import DeviceInstallRequest, DeviceRemoveRequest
from app.schemas.live_schemas import TelemetryReadingCreate
from app.schemas.shipment_schemas import (
    ShipmentCreate,
    ShipmentTransitionRequest,
    ShipmentUpdate,
)
from app.schemas.stock_schemas import (
    DeviceCreate,
    DeviceUpdate,
    PurchaseCreate,
    PurchaseUpdate,
)
from app.schemas.truck_schemas import TruckCreate, TruckUpdate
from app.services.container import ServiceContainer

ORIGIN = {"Origin": "http://localhost:5173"}


def _sign_in(client: TestClient, container: ServiceContainer) -> int:
    admin = container.auth.create_admin(
        full_name="Audit Admin",
        email="audit@maatora.com",
        password="AuditPassword123!",
    )
    resp = client.post(
        "/api/v1/auth/login",
        headers=ORIGIN,
        json={"email": "audit@maatora.com", "password": "AuditPassword123!"},
    )
    assert resp.status_code == 200
    return admin.id


def test_manual_pydantic_validation_errors_return_422_not_500(
    client: TestClient, container: ServiceContainer
) -> None:
    _sign_in(client, container)

    # Invalid activity-log date range -> 422
    r_log = client.get("/api/v1/activity-log?from=2026-12-20&to=2026-12-10")
    assert r_log.status_code == 422
    assert r_log.json()["error"]["code"] == "VALIDATION_FAILED"

    # Invalid purchase quantity -> 422
    r_purch = client.post(
        "/api/v1/purchases",
        headers=ORIGIN,
        data={
            "purchased_on": "2026-02-01",
            "model": "MT-100",
            "quantity": "0",
            "bought_by": "Omar",
            "received_by": "Mustafa",
        },
    )
    assert r_purch.status_code == 422
    assert r_purch.json()["error"]["code"] == "VALIDATION_FAILED"


def test_concurrent_activity_logging_never_forks_hash_chain(
    container: ServiceContainer,
) -> None:
    def _worker(idx: int) -> None:
        container.activity.log(
            action="test.concurrent",
            record_type="item",
            record_id=idx,
            details={"idx": idx},
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_worker, range(40)))

    check = container.activity.verify_log_chain()
    assert check.ok is True
    assert check.row_count == 40


def test_moved_device_does_not_leak_previous_company_telemetry(
    container: ServiceContainer,
) -> None:
    admin_id = container.auth.create_admin(
        full_name="Admin", email="a@maatora.com", password="Password123!"
    ).id
    c_a = container.companies.create_company(
        payload=CompanyCreate(
            name="Company A",
            contract_signed_on=date(2026, 1, 1),
            contract_starts_on=date(2026, 1, 1),
            contact_name="A",
            contact_phone="01011111111",
            contact_email="a@co.eg",
            contact_address="Cairo",
        ),
        admin_id=admin_id,
    ).id
    c_b = container.companies.create_company(
        payload=CompanyCreate(
            name="Company B",
            contract_signed_on=date(2026, 1, 1),
            contract_starts_on=date(2026, 1, 1),
            contact_name="B",
            contact_phone="01022222222",
            contact_email="b@co.eg",
            contact_address="Alex",
        ),
        admin_id=admin_id,
    ).id
    t_a = container.trucks.create_truck(
        company_id=c_a, payload=TruckCreate(plate="ا ب 111"), admin_id=admin_id
    )
    t_b = container.trucks.create_truck(
        company_id=c_b, payload=TruckCreate(plate="ج د 222"), admin_id=admin_id
    )
    d_b = container.drivers.create_driver(
        company_id=c_b,
        payload=DriverCreate(full_name="Driver B", phone="01033333333"),
        admin_id=admin_id,
    )
    purchase = container.stock.create_purchase(
        payload=PurchaseCreate(
            purchased_on=date(2026, 1, 1),
            model="MT-1",
            quantity=1,
            bought_by="Omar",
            received_by="Mustafa",
        ),
        receipt_file_id=None,
        admin_id=admin_id,
    )
    dev = container.stock.create_device(
        payload=DeviceCreate(purchase_id=purchase.id, code="DEV-MOVE", serial_number="SN-MOVE"),
        admin_id=admin_id,
    )

    # Install on Company A, emit reading, then remove
    container.installations.install_device(
        device_id=dev.id,
        payload=DeviceInstallRequest(
            truck_id=t_a.id,
            installer_name="Tech",
            installer_phone="01044444444",
            installed_on=date(2026, 1, 2),
        ),
        admin_id=admin_id,
    )
    old_reading_ts = datetime.now(UTC) - timedelta(seconds=30)
    container.live.ingest_reading(
        TelemetryReadingCreate(
            device_id=dev.id,
            recorded_at=old_reading_ts,
            latitude=Decimal("30.0"),
            longitude=Decimal("31.0"),
            temperature_c=Decimal("15.0"),
            device_status="ok",
        )
    )
    container.installations.remove_device(
        device_id=dev.id,
        payload=DeviceRemoveRequest(
            removed_by_name="Tech",
            removed_by_phone="01044444444",
            removed_on=date(2026, 1, 3),
        ),
        admin_id=admin_id,
    )

    # Re-install on Company B (created_at is AFTER old_reading_ts)
    container.installations.install_device(
        device_id=dev.id,
        payload=DeviceInstallRequest(
            truck_id=t_b.id,
            installer_name="Tech",
            installer_phone="01044444444",
            installed_on=date(2026, 1, 4),
        ),
        admin_id=admin_id,
    )
    now = datetime.now(UTC)
    ship_b = container.shipments.create_shipment(
        payload=ShipmentCreate(
            status="planned",
            company_id=c_b,
            truck_id=t_b.id,
            driver_id=d_b.id,
            origin="Alex",
            destination="Cairo",
            temp_min_c=Decimal("2.0"),
            temp_max_c=Decimal("8.0"),
            planned_start=now,
            planned_end=now + timedelta(hours=3),
        ),
        admin_id=admin_id,
    )
    ship_b = container.shipments.transition_shipment(
        shipment_id=ship_b.id,
        payload=ShipmentTransitionRequest(to="in_progress", version=ship_b.version),
        admin_id=admin_id,
    )

    live_b = container.live.get_shipment_live(shipment_id=ship_b.id, now=now)
    assert live_b.reading is None
    assert live_b.is_offline is True

    stats_b = container.activity_stats.get_company_7day_stats(company_id=c_b, now=now)
    assert stats_b.devices_online == 0
    assert stats_b.devices_offline == 1
    assert stats_b.trucks_with_data == 0
    assert stats_b.readings_out_of_limits == 0


def test_stale_version_rejected_on_noop_patch_across_all_entities(
    container: ServiceContainer,
) -> None:
    admin_id = container.auth.create_admin(
        full_name="Admin", email="v@maatora.com", password="Password123!"
    ).id
    cid = container.companies.create_company(
        payload=CompanyCreate(
            name="Ver Co",
            contract_signed_on=date(2026, 1, 1),
            contract_starts_on=date(2026, 1, 1),
            contact_name="C",
            contact_phone="01055555555",
            contact_email="c@ver.eg",
            contact_address="Cairo",
        ),
        admin_id=admin_id,
    ).id
    from uuid import uuid4

    fid = uuid4()
    container.companies.register_stored_file(
        file_id=fid,
        original_name="c.pdf",
        content_type="application/pdf",
        size_bytes=10,
        admin_id=admin_id,
    )
    contract = container.companies.create_contract(
        company_id=cid,
        payload=ContractCreate(
            number="C-1",
            contractor_name="M",
            signed_on=date(2026, 1, 1),
            starts_on=date(2026, 1, 1),
        ),
        pdf_file_id=fid,
        admin_id=admin_id,
    )
    truck = container.trucks.create_truck(
        company_id=cid, payload=TruckCreate(plate="س ص 12"), admin_id=admin_id
    )
    driver = container.drivers.create_driver(
        company_id=cid,
        payload=DriverCreate(full_name="Driver V", phone="01066666666"),
        admin_id=admin_id,
    )
    purchase = container.stock.create_purchase(
        payload=PurchaseCreate(
            purchased_on=date(2026, 1, 1),
            model="MT-V",
            quantity=2,
            bought_by="O",
            received_by="M",
        ),
        receipt_file_id=None,
        admin_id=admin_id,
    )
    device = container.stock.create_device(
        payload=DeviceCreate(purchase_id=purchase.id, code="D-V", serial_number="S-V"),
        admin_id=admin_id,
    )
    shipment = container.shipments.create_shipment(
        payload=ShipmentCreate(status="draft", company_id=cid), admin_id=admin_id
    )

    with pytest.raises(EditConflictError):
        container.companies.update_contract(
            company_id=cid,
            contract_id=contract.id,
            payload=ContractUpdate(version=99),
            admin_id=admin_id,
        )
    with pytest.raises(EditConflictError):
        container.trucks.update_truck(
            company_id=cid,
            truck_id=truck.id,
            payload=TruckUpdate(version=99),
            admin_id=admin_id,
        )
    with pytest.raises(EditConflictError):
        container.drivers.update_driver(
            company_id=cid,
            driver_id=driver.id,
            payload=DriverUpdate(version=99),
            admin_id=admin_id,
        )
    with pytest.raises(EditConflictError):
        container.stock.update_purchase(
            purchase_id=purchase.id,
            payload=PurchaseUpdate(version=99),
            admin_id=admin_id,
        )
    with pytest.raises(EditConflictError):
        container.stock.update_device(
            device_id=device.id,
            payload=DeviceUpdate(version=99),
            admin_id=admin_id,
        )
    with pytest.raises(EditConflictError):
        container.shipments.update_shipment(
            shipment_id=shipment.id,
            payload=ShipmentUpdate(version=99),
            admin_id=admin_id,
        )


def test_multipart_extra_fields_empty_optionals_orphan_cleanup_nul_and_logout(
    client: TestClient, store: InMemoryStore, container: ServiceContainer
) -> None:
    _sign_in(client, container)

    # Empty optional strings in multipart purchase succeed
    r_ok = client.post(
        "/api/v1/purchases",
        headers=ORIGIN,
        data={
            "purchased_on": "2026-02-01",
            "model": "MT-EMPTY",
            "quantity": "1",
            "bought_by": "Omar",
            "received_by": "Mustafa",
            "supplier": "",
            "total_cost": "",
        },
    )
    assert r_ok.status_code == 201
    assert r_ok.json()["supplier"] is None
    assert r_ok.json()["total_cost"] is None

    # Unexpected extra multipart field returns 422
    r_extra = client.post(
        "/api/v1/purchases",
        headers=ORIGIN,
        data={
            "purchased_on": "2026-02-01",
            "model": "MT-EXTRA",
            "quantity": "1",
            "bought_by": "Omar",
            "received_by": "Mustafa",
            "unexpected_field": "boom",
        },
    )
    assert r_extra.status_code == 422

    # Contract upload to nonexistent company cleans up stored_files (zero orphans)
    r_404 = client.post(
        "/api/v1/companies/99999/contracts",
        headers=ORIGIN,
        data={
            "number": "ORPHAN-1",
            "contractor_name": "M",
            "signed_on": "2026-01-01",
            "starts_on": "2026-01-01",
            "ends_on": "",
        },
        files={"pdf": ("c.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
    )
    assert r_404.status_code == 404
    assert len(store.stored_files) == 0

    # NUL byte in search query returns 422
    r_nul = client.get("/api/v1/companies?search=abc%00def")
    assert r_nul.status_code == 422

    # Logout emits only deletion Set-Cookie (no fresh JWT minted)
    r_out = client.post("/api/v1/auth/logout", headers=ORIGIN)
    assert r_out.status_code == 204
    set_cookies = r_out.headers.get_list("set-cookie")
    assert len(set_cookies) == 1
    assert 'maatora_access_token=""' in set_cookies[0] or "Max-Age=0" in set_cookies[0]


def test_unknown_email_lockout_resets_counter_after_expiry(
    container: ServiceContainer,
) -> None:
    t0 = datetime.now(UTC) - timedelta(minutes=20)
    for i in range(5):
        with pytest.raises(UnauthenticatedError):
            container.auth.login(
                email="ghost@maatora.com",
                password="WrongPassword1!",
                now=t0 + timedelta(seconds=i),
            )
    attempt_locked = container.repos.admins.get_sign_in_attempt("ghost@maatora.com")
    assert attempt_locked is not None and attempt_locked.locked_until is not None

    # After 16 minutes lockout expired -> 1 failure should set failed_count=1, NOT re-lock
    with pytest.raises(UnauthenticatedError):
        container.auth.login(
            email="ghost@maatora.com",
            password="WrongPassword1!",
            now=t0 + timedelta(minutes=16),
        )
    attempt_after = container.repos.admins.get_sign_in_attempt("ghost@maatora.com")
    assert attempt_after is not None
    assert attempt_after.failed_count == 1
    assert attempt_after.locked_until is None
