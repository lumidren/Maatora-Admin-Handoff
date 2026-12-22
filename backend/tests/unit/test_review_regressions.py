"""Review-finding regressions, re-run on the in-memory backend (no PostgreSQL).

Ported from the teammate's DI branch (commit 59bf2cf) onto the real Phase 2 API: manual
validation is 422 not 500, concurrent writers never fork the hash chain, a moved device never
leaks the previous company's telemetry, stale versions are refused even on no-op PATCHes,
multipart edge cases leave no orphan files, and an expired lockout resets the counter.
"""

import io
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import cli
from app.core.errors import UnauthenticatedError
from app.core.settings import get_settings
from app.repositories.inmemory.store import InMemoryStore
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.company_schemas import CompanyCreate
from app.schemas.driver_schemas import DriverCreate
from app.schemas.installation_schemas import DeviceInstallRequest, DeviceRemoveRequest
from app.schemas.live_schemas import TelemetryReadingCreate
from app.schemas.shipment_schemas import ShipmentCreate, ShipmentTransitionRequest
from app.schemas.stock_schemas import DeviceCreate, PurchaseCreate
from app.schemas.truck_schemas import TruckCreate
from app.services.container import ServiceContainer, open_services

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
EMAIL = "admin@maatora.com"
PASSWORD = "StrongPass123"


def _sign_in(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{PASSWORD}\n"))
    args = ["create-admin", "--email", EMAIL, "--full-name", "Omar Riad", "--password-stdin"]
    assert cli.main(args) == 0
    resp = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert resp.status_code == 200
    return int(resp.json()["id"])


def _create_company(client: TestClient, name: str) -> int:
    resp = client.post(
        "/api/v1/companies",
        json={
            "name": name,
            "contract_signed_on": "2026-11-01",
            "contract_starts_on": "2026-11-05",
            "contact_name": "Karim Hassan",
            "contact_phone": "01001234567",
            "contact_email": "ops@example.eg",
            "contact_address": "Cairo",
            "is_active": True,
        },
    )
    assert resp.status_code == 201
    return int(resp.json()["id"])


def _purchase_form(**overrides: str) -> dict[str, str]:
    return {
        "purchased_on": "2026-11-01",
        "model": "MT-200",
        "quantity": "2",
        "bought_by": "Omar Riad",
        "received_by": "Mona Adel",
        **overrides,
    }


def _assert_422(resp: Any) -> list[dict[str, Any]]:
    assert resp.status_code == 422, resp.text
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    details: list[dict[str, Any]] = error["details"] or []
    return details


def _assert_409(resp: Any, code: str) -> None:
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == code


def _fresh(store: InMemoryStore) -> ServiceContainer:
    """A container whose unit of work starts from what the API has already committed."""
    return ServiceContainer.in_memory(store)


def _upload_files() -> set[Path]:
    upload_dir = get_settings().upload_dir
    return set(upload_dir.iterdir()) if upload_dir.exists() else set()


# -- manual validation is 422, never 500 --------------------------------------------------


def test_manual_pydantic_validation_errors_return_422_not_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hand-validated query strings and multipart forms answer 422 VALIDATION_FAILED."""
    _sign_in(client, monkeypatch)

    # Activity-log date range: reversed, extreme and unparsable bounds.
    reversed_range = client.get(
        "/api/v1/activity-log", params={"from": "2026-12-20", "to": "2026-12-10"}
    )
    _assert_422(reversed_range)
    for param, value in (("to", "9999-12-31"), ("from", "0001-01-01"), ("from", "not-a-date")):
        details = _assert_422(client.get("/api/v1/activity-log", params={param: value}))
        assert details[0]["loc"] == ["query", param]

    # Multipart purchase with quantity 0 and a non-numeric cost.
    details = _assert_422(client.post("/api/v1/purchases", data=_purchase_form(quantity="0")))
    assert details[0]["loc"] == ["body", "quantity"]
    _assert_422(client.post("/api/v1/purchases", data=_purchase_form(total_cost="abc")))

    # Multipart contract with ends_on before starts_on, and with no PDF at all.
    cid = _create_company(client, "Validation Co")
    contract_form = {
        "number": "C-BAD",
        "contractor_name": "Ali",
        "signed_on": "2026-11-01",
        "starts_on": "2026-11-10",
        "ends_on": "2026-11-05",
    }
    _assert_422(
        client.post(
            f"/api/v1/companies/{cid}/contracts",
            data=contract_form,
            files={"pdf": ("c.pdf", PDF_BYTES, "application/pdf")},
        )
    )
    missing_pdf = _assert_422(
        client.post(f"/api/v1/companies/{cid}/contracts", data={**contract_form, "ends_on": ""})
    )
    assert missing_pdf[0]["loc"] == ["body", "pdf"]

    # A broken multipart body is 422 too (never 400 or 500).
    malformed = client.post(
        "/api/v1/purchases",
        content=b"--broken-multipart",
        headers={"Content-Type": "multipart/form-data"},
    )
    _assert_422(malformed)
    assert _fresh_chain_ok(client)


def _fresh_chain_ok(client: TestClient) -> bool:
    """No failed request above wrote anything: the log only holds sign-in rows + company."""
    log = client.get("/api/v1/activity-log").json()
    return [item["action"] for item in log["items"]] == [
        "company.created",
        "auth.signed_in",
        "admin.created",
    ]


# -- concurrency never forks the hash chain -----------------------------------------------


def test_concurrent_activity_logging_never_forks_hash_chain(
    client: TestClient, store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Parallel service writers and parallel HTTP requests still give one linear chain."""
    _sign_in(client, monkeypatch)
    cid = _create_company(client, "Concurrent Co")

    def _log_entry(idx: int) -> None:
        # The production per-request scope: one container per unit of work under store.lock.
        with open_services() as services:
            services.activity.record_activity(
                ActivityEntryCreate(
                    action="test.concurrent",
                    record_type="item",
                    record_id=str(idx),
                    details={"idx": idx},
                )
            )
            services.repositories.uow.commit()

    def _create_driver(idx: int) -> int:
        resp = client.post(
            f"/api/v1/companies/{cid}/drivers",
            json={"full_name": f"Driver {idx:02d}", "phone": f"0100000{idx:04d}"},
        )
        return int(resp.status_code)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_log_entry, range(40)))
        statuses = list(pool.map(_create_driver, range(20)))
    assert statuses == [201] * 20

    check = _fresh(store).activity.verify_log_chain()
    assert check.ok is True, check
    # admin.created + auth.signed_in + company.created + 40 entries + 20 driver.created
    assert check.row_count == 63
    rows = sorted(store.activity_log.values(), key=lambda row: row.id)
    assert len({row.prev_hash for row in rows}) == len(rows)
    assert sorted(int(r.record_id) for r in rows if r.action == "test.concurrent") == list(
        range(40)
    )
    assert client.get(f"/api/v1/companies/{cid}/drivers").json()["total"] == 20


# -- a moved device never leaks telemetry -------------------------------------------------


def test_moved_device_does_not_leak_previous_company_telemetry(
    store: InMemoryStore,
) -> None:
    """Readings taken while installed for Company A never show up for Company B."""
    services = _fresh(store)
    admin_id = services.auth.create_admin(
        full_name="Omar Riad", email="move@maatora.com", password=PASSWORD
    ).id

    def _company(name: str, phone: str) -> int:
        return services.companies.create_company(
            payload=CompanyCreate(
                name=name,
                contract_signed_on=date(2026, 11, 1),
                contract_starts_on=date(2026, 11, 1),
                contact_name="Contact",
                contact_phone=phone,
                contact_email="ops@example.eg",
                contact_address="Cairo",
            ),
            admin_id=admin_id,
        ).id

    def _install(truck_id: int) -> None:
        services.installations.install_device(
            device_id=dev_id,
            payload=DeviceInstallRequest(
                truck_id=truck_id,
                installer_name="Tech",
                installer_phone="01044444444",
                installed_on=date(2026, 11, 4),
            ),
            admin_id=admin_id,
        )

    co_a = _company("Company A", "01011111111")
    co_b = _company("Company B", "01022222222")
    truck_a = services.trucks.create_truck(
        company_id=co_a, payload=TruckCreate(plate="ا ب 111"), admin_id=admin_id
    ).id
    truck_b = services.trucks.create_truck(
        company_id=co_b, payload=TruckCreate(plate="ج د 222"), admin_id=admin_id
    ).id
    driver_b = services.drivers.create_driver(
        company_id=co_b,
        payload=DriverCreate(full_name="Driver B", phone="01033333333"),
        admin_id=admin_id,
    ).id
    purchase_id = services.stock.create_purchase(
        payload=PurchaseCreate(
            purchased_on=date(2026, 11, 1),
            model="MT-1",
            quantity=1,
            bought_by="Omar",
            received_by="Mona",
        ),
        admin_id=admin_id,
    ).id
    dev_id = services.stock.register_device(
        payload=DeviceCreate(purchase_id=purchase_id, code="DEV-MOVE", serial_number="SN-MOVE"),
        admin_id=admin_id,
    ).id

    # Installed for Company A: one hot reading, then the device is removed.
    _install(truck_a)
    services.live.record_telemetry_reading(
        payload=TelemetryReadingCreate(
            device_id=dev_id,
            recorded_at=datetime.now(UTC),
            latitude=Decimal("30.0"),
            longitude=Decimal("31.0"),
            temperature_c=Decimal("15.0"),
            device_status="ok",
        )
    )
    time.sleep(0.01)  # The removal is strictly after the reading, even on a coarse clock.
    services.installations.remove_device(
        device_id=dev_id,
        payload=DeviceRemoveRequest(
            removed_by_name="Tech", removed_by_phone="01044444444", removed_on=date(2026, 11, 4)
        ),
        admin_id=admin_id,
    )
    time.sleep(0.01)  # Company B's installation starts strictly after Company A's reading.

    # Reinstalled for Company B, whose shipment then starts.
    _install(truck_b)
    now = datetime.now(UTC)
    ship_b = services.shipments.create_shipment(
        payload=ShipmentCreate(
            status="planned",
            company_id=co_b,
            truck_id=truck_b,
            driver_id=driver_b,
            origin="Alexandria",
            destination="Cairo",
            temp_min_c=Decimal("2.0"),
            temp_max_c=Decimal("8.0"),
            planned_start=now - timedelta(hours=1),
            planned_end=now + timedelta(hours=3),
        ),
        admin_id=admin_id,
    )
    services.shipments.transition_shipment(
        shipment_id=ship_b.id,
        payload=ShipmentTransitionRequest(to="in_progress", version=ship_b.version),
        admin_id=admin_id,
    )

    live_b = services.live.get_shipment_live_data(
        shipment_id=ship_b.id, admin_id=admin_id, session_jti=uuid4(), now=now
    )
    assert live_b.device is not None and live_b.device.code == "DEV-MOVE"
    assert live_b.reading is None
    assert live_b.is_offline is True
    assert live_b.out_of_range is False

    stats_b = services.activity_stats.get_company_activity_stats(company_id=co_b, now=now)
    assert stats_b.devices_online == 0
    assert stats_b.devices_offline == 1
    assert stats_b.trucks_with_data == 0
    assert stats_b.readings_out_of_limits == 0

    # The reading still counts for Company A, where it was taken.
    stats_a = services.activity_stats.get_company_activity_stats(company_id=co_a, now=now)
    assert stats_a.trucks_with_data == 1
    assert stats_a.devices_online == 0
    assert stats_a.devices_offline == 0


# -- stale versions are refused even when nothing changes ---------------------------------


def test_stale_version_rejected_on_noop_patch_across_all_entities(
    client: TestClient, store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every PATCH checks the version first: an empty PATCH with a stale version is 409."""
    _sign_in(client, monkeypatch)
    cid = _create_company(client, "Version Co")

    contract = client.post(
        f"/api/v1/companies/{cid}/contracts",
        data={
            "number": "C-1",
            "contractor_name": "Maatora",
            "signed_on": "2026-11-01",
            "starts_on": "2026-11-01",
        },
        files={"pdf": ("c.pdf", PDF_BYTES, "application/pdf")},
    ).json()
    truck = client.post(f"/api/v1/companies/{cid}/trucks", json={"plate": "س ص ١٢"}).json()
    driver = client.post(
        f"/api/v1/companies/{cid}/drivers",
        json={"full_name": "Driver V", "phone": "01066666666"},
    ).json()
    purchase = client.post("/api/v1/purchases", data=_purchase_form()).json()
    device = client.post(
        "/api/v1/devices",
        json={"purchase_id": purchase["id"], "code": "D-V", "serial_number": "S-V"},
    ).json()
    shipment = client.post("/api/v1/shipments", json={"status": "draft", "company_id": cid}).json()

    patch_json: list[tuple[str, Callable[[int], dict[str, Any]]]] = [
        (f"/api/v1/companies/{cid}", lambda v: {"version": v}),
        (f"/api/v1/companies/{cid}/trucks/{truck['id']}", lambda v: {"version": v}),
        (f"/api/v1/companies/{cid}/drivers/{driver['id']}", lambda v: {"version": v}),
        (f"/api/v1/devices/{device['id']}", lambda v: {"version": v}),
        (f"/api/v1/shipments/{shipment['id']}", lambda v: {"version": v}),
    ]
    patch_form = [
        f"/api/v1/companies/{cid}/contracts/{contract['id']}",
        f"/api/v1/purchases/{purchase['id']}",
    ]

    rows_before = len(store.activity_log)
    for url, body in patch_json:
        _assert_409(client.patch(url, json=body(99)), "EDIT_CONFLICT")
        current = client.patch(url, json=body(1))
        assert current.status_code == 200, (url, current.text)
        assert current.json()["version"] == 1
    for url in patch_form:
        _assert_409(client.patch(url, data={"version": "99"}), "EDIT_CONFLICT")
        current = client.patch(url, data={"version": "1"})
        assert current.status_code == 200, (url, current.text)
        assert current.json()["version"] == 1

    # A no-op PATCH that repeats the current values bumps nothing and logs nothing.
    same_name = client.patch(f"/api/v1/companies/{cid}", json={"version": 1, "name": "Version Co"})
    assert same_name.json()["version"] == 1
    same_plate = client.patch(
        f"/api/v1/companies/{cid}/trucks/{truck['id']}",
        json={"version": 1, "plate": truck["plate"]},
    )
    assert same_plate.json()["version"] == 1
    assert len(store.activity_log) == rows_before

    # Archived rows: a stale version is still EDIT_CONFLICT, the current one INVALID_TRANSITION.
    archived = client.delete(f"/api/v1/companies/{cid}/trucks/{truck['id']}").json()
    assert archived["version"] == 2
    truck_url = f"/api/v1/companies/{cid}/trucks/{truck['id']}"
    _assert_409(client.patch(truck_url, json={"version": 1, "model": "Volvo"}), "EDIT_CONFLICT")
    _assert_409(
        client.patch(truck_url, json={"version": 2, "model": "Volvo"}), "INVALID_TRANSITION"
    )
    assert _fresh(store).activity.verify_log_chain().ok is True


# -- multipart edge cases, orphan files and logout ----------------------------------------


def test_multipart_extra_fields_empty_optionals_orphan_cleanup_nul_and_logout(
    client: TestClient, store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Empty optionals become null, unknown fields are 422, failures leave no files behind."""
    _sign_in(client, monkeypatch)

    # Empty optional strings and an empty browser file part are accepted as "not given".
    ok = client.post(
        "/api/v1/purchases",
        data=_purchase_form(model="MT-EMPTY", supplier="", total_cost=""),
        files={"receipt": ("", b"", "application/octet-stream")},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["supplier"] is None
    assert ok.json()["total_cost"] is None
    assert ok.json()["receipt_file_id"] is None
    pid = ok.json()["id"]

    # Unexpected multipart field -> 422, nothing saved.
    _assert_422(client.post("/api/v1/purchases", data=_purchase_form(unexpected_field="boom")))
    assert len(store.purchases) == 1

    # Contract upload to a missing company: 404 before the body is read, no file, no row.
    missing = client.post(
        "/api/v1/companies/99999/contracts",
        data={
            "number": "ORPHAN-1",
            "contractor_name": "M",
            "signed_on": "2026-11-01",
            "starts_on": "2026-11-01",
            "ends_on": "",
        },
        files={"pdf": ("c.pdf", PDF_BYTES, "application/pdf")},
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    assert len(store.stored_files) == 0
    assert _upload_files() == set()

    # Stale-version PATCH with a replacement receipt: 409 and the streamed file is deleted.
    first = client.patch(
        f"/api/v1/purchases/{pid}",
        data={"version": "1", "supplier": "ColdTech"},
        files={"receipt": ("r1.pdf", PDF_BYTES, "application/pdf")},
    )
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 2
    files_before = _upload_files()
    assert len(files_before) == 1
    stale = client.patch(
        f"/api/v1/purchases/{pid}",
        data={"version": "1", "supplier": "Stale"},
        files={"receipt": ("orphan.pdf", PDF_BYTES, "application/pdf")},
    )
    _assert_409(stale, "EDIT_CONFLICT")
    assert _upload_files() == files_before
    assert len(store.stored_files) == 1

    # Not-a-PDF uploads are refused with 422 NOT_A_PDF and leave nothing behind.
    not_pdf = client.patch(
        f"/api/v1/purchases/{pid}",
        data={"version": "2"},
        files={"receipt": ("empty.pdf", b"", "application/pdf")},
    )
    assert not_pdf.status_code == 422
    assert not_pdf.json()["error"]["code"] == "NOT_A_PDF"
    assert _upload_files() == files_before

    # NUL bytes in a search query or a JSON body -> 422 (never a 500).
    _assert_422(client.get("/api/v1/companies", params={"search": "abc\x00def"}))
    _assert_422(client.get("/api/v1/activity-log", params={"action": "company.\x00created"}))
    bad_company = client.post(
        "/api/v1/companies",
        json={
            "name": "Bad\x00Co",
            "contract_signed_on": "2026-11-01",
            "contract_starts_on": "2026-11-05",
            "contact_name": "Karim",
            "contact_phone": "01001234567",
            "contact_email": "ops@bad.eg",
            "contact_address": "Cairo",
        },
    )
    assert bad_company.status_code == 422

    # Logout only clears the cookie: exactly one Set-Cookie, and it deletes the token.
    out = client.post("/api/v1/auth/logout")
    assert out.status_code == 204
    set_cookies = out.headers.get_list("set-cookie")
    assert len(set_cookies) == 1
    assert "maatora_access_token=" in set_cookies[0]
    assert "max-age=0" in set_cookies[0].lower()
    assert client.get("/api/v1/auth/me").status_code == 401


# -- an expired lockout resets the counter ------------------------------------------------


def test_unknown_email_lockout_resets_counter_after_expiry(
    store: InMemoryStore, services: ServiceContainer
) -> None:
    """After a lock expires, one more failure counts as the first, not a re-lock."""
    t0 = datetime.now(UTC) - timedelta(minutes=20)
    for i in range(5):
        with pytest.raises(UnauthenticatedError):
            services.auth.login(
                email="ghost@maatora.com", password="WrongPass999", now=t0 + timedelta(seconds=i)
            )
    locked = store.sign_in_attempts["ghost@maatora.com"]
    assert locked.failed_count == 5
    assert locked.locked_until == t0 + timedelta(seconds=4, minutes=15)

    with pytest.raises(UnauthenticatedError):
        services.auth.login(
            email="ghost@maatora.com", password="WrongPass999", now=t0 + timedelta(minutes=16)
        )
    after = store.sign_in_attempts["ghost@maatora.com"]
    assert after.failed_count == 1
    assert after.locked_until is None

    failed = [r for r in store.activity_log.values() if r.action == "auth.sign_in_failed"]
    assert len(failed) == 6
    assert all(r.admin_id is None and r.record_id == "ghost@maatora.com" for r in failed)
    assert services.activity.verify_log_chain().ok is True
