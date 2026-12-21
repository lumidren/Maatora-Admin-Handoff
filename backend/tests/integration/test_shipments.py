"""Real-PostgreSQL tests for T012: shipments create, edit, list, Draft <-> Planned, concurrency."""

import io
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.core.database import get_session_factory
from app.core.errors import AlreadyBookedError
from app.repositories.postgres import PostgresActivityRepository
from app.schemas.shipment_schemas import ShipmentCreate
from app.services.container import ServiceContainer

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}


def _login_admin(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO("StrongPass123\n"))
    assert (
        cli.main(
            [
                "create-admin",
                "--email",
                "admin@maatora.com",
                "--full-name",
                "Omar Riad",
                "--password-stdin",
            ]
        )
        == 0
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@maatora.com", "password": "StrongPass123"},
        headers=ORIGIN_HEADERS,
    )
    assert resp.status_code == 200
    return int(resp.json()["id"])


def _create_company(client: TestClient, *, name: str, is_active: bool = True) -> int:
    resp = client.post(
        "/api/v1/companies",
        json={
            "name": name,
            "contract_signed_on": "2026-11-01",
            "contract_starts_on": "2026-11-05",
            "contact_name": "Karim Hassan",
            "contact_phone": "01001234567",
            "contact_email": "ops@nilecold.eg",
            "contact_address": "14 Corniche El Nil, Cairo, Egypt",
            "is_active": is_active,
        },
        headers=ORIGIN_HEADERS,
    )
    assert resp.status_code == 201
    return int(resp.json()["id"])


def _create_truck(client: TestClient, *, company_id: int, plate: str) -> int:
    resp = client.post(
        f"/api/v1/companies/{company_id}/trucks",
        json={"plate": plate, "model": "Volvo FH"},
        headers=ORIGIN_HEADERS,
    )
    assert resp.status_code == 201
    return int(resp.json()["id"])


def _create_driver(client: TestClient, *, company_id: int, full_name: str, phone: str) -> int:
    resp = client.post(
        f"/api/v1/companies/{company_id}/drivers",
        json={"full_name": full_name, "phone": phone},
        headers=ORIGIN_HEADERS,
    )
    assert resp.status_code == 201
    return int(resp.json()["id"])


def test_draft_planned_lifecycle_inactive_warning_company_change_and_lists(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Draft without company (S-101), inactive company warning, company change clears resources."""
    _login_admin(client, monkeypatch)
    company_a = _create_company(client, name="Active Co", is_active=True)
    company_inactive = _create_company(client, name="Paused Co", is_active=False)
    truck_a = _create_truck(client, company_id=company_a, plate="ط ١٠١")
    driver_a = _create_driver(
        client, company_id=company_a, full_name="Ahmed Samir", phone="01001112222"
    )
    truck_p = _create_truck(client, company_id=company_inactive, plate="ق ٩٠٠")
    driver_p = _create_driver(
        client, company_id=company_inactive, full_name="Maged Adel", phone="01003334444"
    )

    now = datetime.now(UTC)
    start_iso = (now + timedelta(hours=2)).isoformat()
    end_iso = (now + timedelta(hours=8)).isoformat()

    # 1. Draft with no company -> gets code S-101, device_id is None
    draft_resp = client.post(
        "/api/v1/shipments",
        json={"status": "draft"},
        headers=ORIGIN_HEADERS,
    )
    assert draft_resp.status_code == 201
    draft = draft_resp.json()
    assert draft["code"] == "S-101"
    assert draft["status"] == "draft"
    assert draft["company_id"] is None
    assert draft["device_id"] is None

    # Cannot transition incomplete draft to Planned -> 422
    bad_plan = client.post(
        f"/api/v1/shipments/{draft['id']}/transition",
        json={"to": "planned", "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert bad_plan.status_code == 422

    # 2. Draft with Inactive company saves with warning, cannot become Planned
    inactive_draft_resp = client.post(
        "/api/v1/shipments",
        json={
            "status": "draft",
            "company_id": company_inactive,
            "truck_id": truck_p,
            "driver_id": driver_p,
            "origin": "Cairo",
            "destination": "Alexandria",
            "temp_min_c": "2.0",
            "temp_max_c": "8.0",
            "planned_start": start_iso,
            "planned_end": end_iso,
        },
        headers=ORIGIN_HEADERS,
    )
    assert inactive_draft_resp.status_code == 201
    inactive_draft = inactive_draft_resp.json()
    assert inactive_draft["code"] == "S-102"
    assert inactive_draft["warning"] is not None

    plan_inactive = client.post(
        f"/api/v1/shipments/{inactive_draft['id']}/transition",
        json={"to": "planned", "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert plan_inactive.status_code == 409
    assert plan_inactive.json()["error"]["code"] == "INVALID_TRANSITION"

    # 3. Changing company on a Draft clears truck_id and driver_id automatically
    switched = client.patch(
        f"/api/v1/shipments/{inactive_draft['id']}",
        json={"version": 1, "company_id": company_a},
        headers=ORIGIN_HEADERS,
    )
    assert switched.status_code == 200
    assert switched.json()["company_id"] == company_a
    assert switched.json()["truck_id"] is None
    assert switched.json()["driver_id"] is None
    assert switched.json()["warning"] is None

    # Assign Company A's truck & driver (with no installed device) and transition Draft -> Planned
    assigned = client.patch(
        f"/api/v1/shipments/{inactive_draft['id']}",
        json={"version": 2, "truck_id": truck_a, "driver_id": driver_a},
        headers=ORIGIN_HEADERS,
    )
    assert assigned.status_code == 200
    planned = client.post(
        f"/api/v1/shipments/{inactive_draft['id']}/transition",
        json={"to": "planned", "version": 3},
        headers=ORIGIN_HEADERS,
    )
    assert planned.status_code == 200
    assert planned.json()["status"] == "planned"
    assert planned.json()["device_id"] is None  # No device installed, still Planned!

    # Companies directory reflects real active_shipments_count == 1
    co_counts = {
        row["id"]: row["active_shipments_count"]
        for row in client.get("/api/v1/companies").json()["items"]
    }
    assert co_counts[company_a] == 1

    # All-shipments list is newest first (S-102 then S-101); company list only shows Company A
    all_list = client.get("/api/v1/shipments").json()
    assert [row["code"] for row in all_list["items"]] == ["S-102", "S-101"]
    co_list = client.get(f"/api/v1/companies/{company_a}/shipments").json()
    assert [row["code"] for row in co_list["items"]] == ["S-102"]

    # Search by code, plate (Arabic-Indic), driver name, and company name
    for q in ("S-102", "ط ١٠١", "Ahmed", "Active Co"):
        res = client.get("/api/v1/shipments", params={"search": q}).json()
        assert [row["code"] for row in res["items"]] == ["S-102"], q

    # Planned -> Draft works; disallowed Planned -> Completed returns 409 INVALID_TRANSITION
    not_allowed = client.post(
        f"/api/v1/shipments/{inactive_draft['id']}/transition",
        json={"to": "completed", "version": 4},
        headers=ORIGIN_HEADERS,
    )
    assert not_allowed.status_code == 409
    back_to_draft = client.post(
        f"/api/v1/shipments/{inactive_draft['id']}/transition",
        json={"to": "draft", "version": 4},
        headers=ORIGIN_HEADERS,
    )
    assert back_to_draft.status_code == 200
    assert back_to_draft.json()["status"] == "draft"

    # Hash chain intact & maatora_app cannot DELETE shipments
    db_session.expire_all()
    entries = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True
    assert chain.row_count == len(entries)

    with pytest.raises(DBAPIError):
        db_session.execute(text("DELETE FROM shipments"))
    db_session.rollback()


def test_shipment_validation_and_concurrent_truck_booking(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject invalid limits/routes/times and enforce one-open-per-truck under concurrency."""
    admin_id = _login_admin(client, monkeypatch)
    company_a = _create_company(client, name="Race Fleet Co")
    truck_1 = _create_truck(client, company_id=company_a, plate="م ٥٠٠")
    driver_1 = _create_driver(
        client, company_id=company_a, full_name="Driver One", phone="01001112222"
    )
    driver_2 = _create_driver(
        client, company_id=company_a, full_name="Driver Two", phone="01003334444"
    )

    now = datetime.now(UTC)
    start_dt = now + timedelta(hours=1)
    end_dt = now + timedelta(hours=5)

    base = {
        "status": "planned",
        "company_id": company_a,
        "truck_id": truck_1,
        "driver_id": driver_1,
        "origin": "Cairo",
        "destination": "Suez",
        "temp_min_c": "2.0",
        "temp_max_c": "8.0",
        "planned_start": start_dt.isoformat(),
        "planned_end": end_dt.isoformat(),
    }

    for bad_override in (
        {"temp_min_c": "-41.0"},
        {"temp_max_c": "2.55"},
        {"temp_min_c": "10.0", "temp_max_c": "5.0"},
        {"planned_end": start_dt.isoformat()},
        {"origin": "A"},
        {"destination": "B"},
        {"status": "draft", "company_id": None, "truck_id": truck_1, "driver_id": None},
    ):
        resp = client.post(
            "/api/v1/shipments", json={**base, **bad_override}, headers=ORIGIN_HEADERS
        )
        assert resp.status_code == 422, bad_override

    # Two concurrent saves booking the same truck: exactly 1 wins, 1 gets 409 ALREADY_BOOKED
    barrier = threading.Barrier(2)
    results: list[str] = []
    lock = threading.Lock()
    session_factory = get_session_factory()

    def _book(driver_id: int) -> None:
        s = session_factory()
        try:
            barrier.wait(timeout=5)
            created = ServiceContainer.postgres(s).shipments.create_shipment(
                payload=ShipmentCreate(
                    status="planned",
                    company_id=company_a,
                    truck_id=truck_1,
                    driver_id=driver_id,
                    origin="Cairo",
                    destination="Suez",
                    temp_min_c=Decimal("2.0"),
                    temp_max_c=Decimal("8.0"),
                    planned_start=start_dt,
                    planned_end=end_dt,
                ),
                admin_id=admin_id,
            )
            with lock:
                results.append(f"ok:{created.code}")
        except AlreadyBookedError as exc:
            with lock:
                assert exc.details["field"] == "truck_id"
                assert "already on shipment" in exc.message
                results.append(exc.code.value)
        finally:
            s.close()

    t1 = threading.Thread(target=_book, args=(driver_1,))
    t2 = threading.Thread(target=_book, args=(driver_2,))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert len(results) == 2
    assert sum(1 for r in results if r.startswith("ok:")) == 1
    assert sum(1 for r in results if r == "ALREADY_BOOKED") == 1
