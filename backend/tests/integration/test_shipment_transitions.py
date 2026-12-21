"""Real-PostgreSQL tests for T013: start, complete, cancel, swap, and busy archive guards."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import cli
from app.repositories.postgres import PostgresActivityRepository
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


def _create_company(client: TestClient, *, name: str) -> int:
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
            "is_active": True,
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


def _create_planned_shipment(
    client: TestClient,
    *,
    company_id: int,
    truck_id: int,
    driver_id: int,
) -> dict[str, object]:
    now = datetime.now(UTC)
    resp = client.post(
        "/api/v1/shipments",
        json={
            "status": "planned",
            "company_id": company_id,
            "truck_id": truck_id,
            "driver_id": driver_id,
            "origin": "Cairo",
            "destination": "Alexandria",
            "temp_min_c": "2.0",
            "temp_max_c": "8.0",
            "planned_start": (now + timedelta(hours=1)).isoformat(),
            "planned_end": (now + timedelta(hours=6)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert resp.status_code == 201
    return dict(resp.json())


def test_start_complete_cancel_and_invalid_transitions(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Start -> Complete releases truck/driver; Cancel requires reason & logs; final states lock."""
    admin_id = _login_admin(client, monkeypatch)
    co = _create_company(client, name="Cold Chain Co")
    t1 = _create_truck(client, company_id=co, plate="أ ب ١١١")
    d1 = _create_driver(client, company_id=co, full_name="Youssef Ali", phone="01001112222")

    s1 = _create_planned_shipment(client, company_id=co, truck_id=t1, driver_id=d1)
    assert s1["actual_start"] is None
    assert s1["actual_end"] is None

    # Start: Planned -> In Progress records actual_start
    started = client.post(
        f"/api/v1/shipments/{s1['id']}/transition",
        json={"to": "in_progress", "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert started.status_code == 200
    s1_ip = started.json()
    assert s1_ip["status"] == "in_progress"
    assert s1_ip["actual_start"] is not None
    assert s1_ip["actual_end"] is None

    # Disallowed In Progress -> Planned or Draft -> 409 INVALID_TRANSITION
    for bad_target in ("draft", "planned"):
        bad = client.post(
            f"/api/v1/shipments/{s1['id']}/transition",
            json={"to": bad_target, "version": s1_ip["version"]},
            headers=ORIGIN_HEADERS,
        )
        assert bad.status_code == 409
        assert bad.json()["error"]["code"] == "INVALID_TRANSITION"

    # Complete: In Progress -> Completed records actual_end and becomes read-only
    completed = client.post(
        f"/api/v1/shipments/{s1['id']}/transition",
        json={"to": "completed", "version": s1_ip["version"]},
        headers=ORIGIN_HEADERS,
    )
    assert completed.status_code == 200
    s1_done = completed.json()
    assert s1_done["status"] == "completed"
    assert s1_done["actual_start"] is not None
    assert s1_done["actual_end"] is not None

    # Completed is final: cannot transition or edit
    reopen = client.post(
        f"/api/v1/shipments/{s1['id']}/transition",
        json={"to": "in_progress", "version": s1_done["version"]},
        headers=ORIGIN_HEADERS,
    )
    assert reopen.status_code == 409
    assert reopen.json()["error"]["code"] == "INVALID_TRANSITION"

    edit_done = client.patch(
        f"/api/v1/shipments/{s1['id']}",
        json={"version": s1_done["version"], "truck_id": t1},
        headers=ORIGIN_HEADERS,
    )
    assert edit_done.status_code == 409
    assert edit_done.json()["error"]["code"] == "INVALID_TRANSITION"

    # Truck & driver are now free and can be booked on a new Planned shipment
    s2 = _create_planned_shipment(client, company_id=co, truck_id=t1, driver_id=d1)
    assert s2["code"] == "S-102"

    # Cancel without reason or with 1-char reason -> 422 VALIDATION_FAILED
    no_reason = client.post(
        f"/api/v1/shipments/{s2['id']}/transition",
        json={"to": "cancelled", "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert no_reason.status_code == 422

    short_reason = client.post(
        f"/api/v1/shipments/{s2['id']}/transition",
        json={"to": "cancelled", "version": 1, "reason": "x"},
        headers=ORIGIN_HEADERS,
    )
    assert short_reason.status_code == 422

    # Cancel with valid reason records who, when, why and frees truck/driver
    cancelled = client.post(
        f"/api/v1/shipments/{s2['id']}/transition",
        json={"to": "cancelled", "version": 1, "reason": "Customer postponed delivery"},
        headers=ORIGIN_HEADERS,
    )
    assert cancelled.status_code == 200
    s2_c = cancelled.json()
    assert s2_c["status"] == "cancelled"
    assert s2_c["cancel_reason"] == "Customer postponed delivery"
    assert s2_c["cancelled_by"] == admin_id
    assert s2_c["cancelled_by_name"] == "Omar Riad"
    assert s2_c["cancelled_at"] is not None

    # Cancelled is final & read-only
    assert (
        client.post(
            f"/api/v1/shipments/{s2['id']}/transition",
            json={"to": "draft", "version": s2_c["version"]},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/api/v1/shipments/{s2['id']}",
            json={"version": s2_c["version"], "origin": "Giza"},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 409
    )

    # Draft -> Cancelled also works (even without a company)
    draft = client.post("/api/v1/shipments", json={"status": "draft"}, headers=ORIGIN_HEADERS)
    assert draft.status_code == 201
    draft_cancel = client.post(
        f"/api/v1/shipments/{draft.json()['id']}/transition",
        json={"to": "cancelled", "version": 1, "reason": "Duplicate draft"},
        headers=ORIGIN_HEADERS,
    )
    assert draft_cancel.status_code == 200
    assert draft_cancel.json()["status"] == "cancelled"

    # Verify activity log entries and hash chain
    db_session.expire_all()
    entries = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    cancel_logs = [e for e in entries if e.action == "shipment.cancelled"]
    assert len(cancel_logs) == 2
    assert cancel_logs[0].details["reason"] == "Customer postponed delivery"
    assert cancel_logs[0].company_id == co
    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True


def test_busy_truck_driver_archive_confirm_archived_start_guard_and_in_progress_swaps(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Busy archive asks confirm & stays Archived; In Progress allows only valid swaps."""
    _login_admin(client, monkeypatch)
    co = _create_company(client, name="Delta Fleet")
    t1 = _create_truck(client, company_id=co, plate="س ١٠١")
    t2 = _create_truck(client, company_id=co, plate="س ٢٠٢")
    t3 = _create_truck(client, company_id=co, plate="س ٣٠٣")
    d1 = _create_driver(client, company_id=co, full_name="Hassan Nabil", phone="01001112222")
    d2 = _create_driver(client, company_id=co, full_name="Tarek Fawzy", phone="01003334444")
    d3 = _create_driver(client, company_id=co, full_name="Wael Sameh", phone="01005556666")

    s1 = _create_planned_shipment(client, company_id=co, truck_id=t1, driver_id=d1)
    # Second open shipment holding t3 & d3 (to test swap double-booking)
    s_other = _create_planned_shipment(client, company_id=co, truck_id=t3, driver_id=d3)

    # 1. Archiving truck on a Planned shipment returns 409 CONFIRM_REQUIRED naming S-101
    ask_truck = client.delete(
        f"/api/v1/companies/{co}/trucks/{t1}",
        headers=ORIGIN_HEADERS,
    )
    assert ask_truck.status_code == 409
    assert ask_truck.json()["error"]["code"] == "CONFIRM_REQUIRED"
    assert s1["code"] in ask_truck.json()["error"]["message"]
    assert "Planned" in ask_truck.json()["error"]["message"]
    assert ask_truck.json()["error"]["details"] == {
        "shipment_id": s1["id"],
        "shipment_code": s1["code"],
        "shipment_status": "planned",
    }

    # With ?confirm=true, truck is archived and stays on S-101 marked Archived
    confirmed_truck = client.delete(
        f"/api/v1/companies/{co}/trucks/{t1}",
        params={"confirm": "true"},
        headers=ORIGIN_HEADERS,
    )
    assert confirmed_truck.status_code == 200
    fetched_s1 = client.get(f"/api/v1/shipments/{s1['id']}").json()
    assert fetched_s1["truck_id"] == t1
    assert fetched_s1["truck_archived"] is True

    # Starting S-101 while truck is archived is refused (409 INVALID_TRANSITION naming truck)
    blocked_start = client.post(
        f"/api/v1/shipments/{s1['id']}/transition",
        json={"to": "in_progress", "version": fetched_s1["version"]},
        headers=ORIGIN_HEADERS,
    )
    assert blocked_start.status_code == 409
    assert blocked_start.json()["error"]["code"] == "INVALID_TRANSITION"
    assert fetched_s1["truck_plate"] in blocked_start.json()["error"]["message"]

    # Swap to active free truck t2 -> now Start succeeds
    swapped_t = client.patch(
        f"/api/v1/shipments/{s1['id']}",
        json={"version": fetched_s1["version"], "truck_id": t2},
        headers=ORIGIN_HEADERS,
    )
    assert swapped_t.status_code == 200
    assert swapped_t.json()["truck_id"] == t2
    assert swapped_t.json()["truck_archived"] is False

    started = client.post(
        f"/api/v1/shipments/{s1['id']}/transition",
        json={"to": "in_progress", "version": swapped_t.json()["version"]},
        headers=ORIGIN_HEADERS,
    )
    assert started.status_code == 200
    s1_ip = started.json()

    # 2. Archiving driver on an In Progress shipment returns 409 CONFIRM_REQUIRED naming S-101
    ask_driver = client.delete(
        f"/api/v1/companies/{co}/drivers/{d1}",
        headers=ORIGIN_HEADERS,
    )
    assert ask_driver.status_code == 409
    assert ask_driver.json()["error"]["code"] == "CONFIRM_REQUIRED"
    assert s1["code"] in ask_driver.json()["error"]["message"]
    assert "In Progress" in ask_driver.json()["error"]["message"]
    assert ask_driver.json()["error"]["details"] == {
        "shipment_id": s1["id"],
        "shipment_code": s1["code"],
        "shipment_status": "in_progress",
    }

    confirmed_driver = client.delete(
        f"/api/v1/companies/{co}/drivers/{d1}",
        params={"confirm": "true"},
        headers=ORIGIN_HEADERS,
    )
    assert confirmed_driver.status_code == 200
    fetched_ip = client.get(f"/api/v1/shipments/{s1['id']}").json()
    assert fetched_ip["driver_id"] == d1
    assert fetched_ip["driver_archived"] is True

    # 3. On In Progress, editing non-swap fields is refused (409 INVALID_TRANSITION)
    bad_edit = client.patch(
        f"/api/v1/shipments/{s1['id']}",
        json={"version": s1_ip["version"], "origin": "Tanta"},
        headers=ORIGIN_HEADERS,
    )
    assert bad_edit.status_code == 409
    assert bad_edit.json()["error"]["code"] == "INVALID_TRANSITION"

    # Swapping to a truck already on s_other returns 409 ALREADY_BOOKED naming s_other
    booked_swap = client.patch(
        f"/api/v1/shipments/{s1['id']}",
        json={"version": s1_ip["version"], "truck_id": t3},
        headers=ORIGIN_HEADERS,
    )
    assert booked_swap.status_code == 409
    assert booked_swap.json()["error"]["code"] == "ALREADY_BOOKED"
    assert s_other["code"] in booked_swap.json()["error"]["message"]

    # Swapping driver on In Progress to free active d2 succeeds and logs shipment.updated diff
    swapped_d = client.patch(
        f"/api/v1/shipments/{s1['id']}",
        json={"version": s1_ip["version"], "driver_id": d2},
        headers=ORIGIN_HEADERS,
    )
    assert swapped_d.status_code == 200
    assert swapped_d.json()["driver_id"] == d2
    assert swapped_d.json()["driver_archived"] is False

    # Cancelling an In Progress shipment with reason works
    cancel_ip = client.post(
        f"/api/v1/shipments/{s1['id']}/transition",
        json={
            "to": "cancelled",
            "version": swapped_d.json()["version"],
            "reason": "Reefer compressor failure mid-route",
        },
        headers=ORIGIN_HEADERS,
    )
    assert cancel_ip.status_code == 200
    assert cancel_ip.json()["status"] == "cancelled"
    assert cancel_ip.json()["actual_start"] is not None

    # Verify activity log diff & hash chain integrity
    db_session.expire_all()
    entries = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    swap_logs = [e for e in entries if e.action == "shipment.updated"]
    assert any(
        "driver_id" in e.details.get("changes", {})
        and e.details["changes"]["driver_id"] == {"old": d1, "new": d2}
        for e in swap_logs
    )
    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True
