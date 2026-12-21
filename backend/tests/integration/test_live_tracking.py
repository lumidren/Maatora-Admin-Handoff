"""Real-PostgreSQL tests for T009: live data tracking, CSRF/no-refresh, cross-company isolation."""

import io
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.repositories.postgres import PostgresActivityRepository, PostgresTelemetryRepository
from app.schemas.live_schemas import TelemetryReadingCreate
from app.services.container import ServiceContainer, run_cleanup_once

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}
LIVE_HEADERS = {"X-Requested-With": "fetch", "Sec-Fetch-Site": "same-origin"}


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


def _create_stock_device(client: TestClient, *, code: str, serial: str) -> int:
    purchase = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": "2026-11-01",
            "bought_by": "Ali Buyer",
            "received_by": "Mona Receiver",
            "model": "TempTrack Pro",
            "quantity": "5",
        },
        headers=ORIGIN_HEADERS,
    )
    assert purchase.status_code == 201
    purchase_id = int(purchase.json()["id"])
    dev = client.post(
        "/api/v1/devices",
        json={
            "code": code,
            "serial_number": serial,
            "purchase_id": purchase_id,
        },
        headers=ORIGIN_HEADERS,
    )
    assert dev.status_code == 201
    return int(dev.json()["id"])


def _create_in_progress_shipment(
    client: TestClient,
    *,
    company_id: int,
    truck_id: int,
    driver_id: int,
) -> dict[str, object]:
    now = datetime.now(UTC)
    created = client.post(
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
            "planned_start": (now - timedelta(hours=1)).isoformat(),
            "planned_end": (now + timedelta(hours=5)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert created.status_code == 201
    s = created.json()
    started = client.post(
        f"/api/v1/shipments/{s['id']}/transition",
        json={"to": "in_progress", "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert started.status_code == 200
    return dict(started.json())


def test_live_status_guards_csrf_no_device_and_append_only_grants(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-In-Progress -> 409 NOT_IN_PROGRESS; CSRF guards -> 403; no-device -> 200 + log."""
    _login_admin(client, monkeypatch)
    co = _create_company(client, name="Nile Cold")
    truck = _create_truck(client, company_id=co, plate="أ ١٠١")
    driver = _create_driver(client, company_id=co, full_name="Sami Adel", phone="01001112222")

    # Draft & Planned return 409 NOT_IN_PROGRESS
    now = datetime.now(UTC)
    planned = client.post(
        "/api/v1/shipments",
        json={
            "status": "planned",
            "company_id": co,
            "truck_id": truck,
            "driver_id": driver,
            "origin": "Cairo",
            "destination": "Suez",
            "temp_min_c": "2.0",
            "temp_max_c": "8.0",
            "planned_start": (now + timedelta(hours=1)).isoformat(),
            "planned_end": (now + timedelta(hours=5)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    ).json()

    not_ip = client.get(
        f"/api/v1/shipments/{planned['id']}/live",
        params={"opened": "true"},
        headers=LIVE_HEADERS,
    )
    assert not_ip.status_code == 409
    assert not_ip.json()["error"]["code"] == "NOT_IN_PROGRESS"

    # Start shipment (no device installed yet)
    started = client.post(
        f"/api/v1/shipments/{planned['id']}/transition",
        json={"to": "in_progress", "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert started.status_code == 200

    # CSRF guards on cookie-authenticated GET /live -> 403 BAD_ORIGIN & zero log writes
    for bad_headers in (
        {"Sec-Fetch-Site": "cross-site", "X-Requested-With": "fetch"},
        {"Sec-Fetch-Site": "same-site", "X-Requested-With": "fetch"},
        {
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "navigate",
            "X-Requested-With": "fetch",
        },
        {"Sec-Fetch-Site": "same-origin"},  # missing X-Requested-With: fetch
    ):
        blocked = client.get(
            f"/api/v1/shipments/{planned['id']}/live",
            params={"opened": "true"},
            headers=bad_headers,
        )
        assert blocked.status_code == 403, bad_headers
        assert blocked.json()["error"]["code"] == "BAD_ORIGIN"

    db_session.expire_all()
    assert not any(
        e.action == "live_data.opened"
        for e in PostgresActivityRepository(db_session).iter_entries_ordered()
    )

    # Valid call with no device installed -> 200 with device=None, reading=None, and logs opened
    no_dev = client.get(
        f"/api/v1/shipments/{planned['id']}/live",
        params={"opened": "true"},
        headers=LIVE_HEADERS,
    )
    assert no_dev.status_code == 200
    body = no_dev.json()
    assert body["device"] is None
    assert body["reading"] is None
    assert body["out_of_range"] is False
    assert body["is_offline"] is False
    assert body["warnings"] == []
    assert no_dev.headers.get("cache-control") == "no-store"

    db_session.expire_all()
    opened_logs = [
        e
        for e in PostgresActivityRepository(db_session).iter_entries_ordered()
        if e.action == "live_data.opened"
    ]
    assert len(opened_logs) == 1
    assert opened_logs[0].details == {"shipment_code": planned["code"], "trigger": "explicit"}

    # maatora_app cannot UPDATE or DELETE telemetry_readings
    with pytest.raises(DBAPIError):
        db_session.execute(text("UPDATE telemetry_readings SET temperature_c = 0"))
    db_session.rollback()
    with pytest.raises(DBAPIError):
        db_session.execute(text("DELETE FROM telemetry_readings"))
    db_session.rollback()


def test_live_readings_out_of_range_offline_polling_audit_and_cross_company_isolation(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Out-of-range, 4-min offline, no-refresh 30s polls, logout cleanup, and company isolation."""
    _login_admin(client, monkeypatch)
    co_a = _create_company(client, name="Company Alpha")
    co_b = _create_company(client, name="Company Beta")
    truck_a = _create_truck(client, company_id=co_a, plate="ب ١١١")
    truck_b = _create_truck(client, company_id=co_b, plate="ت ٢٢٢")
    driver_a = _create_driver(client, company_id=co_a, full_name="Driver A", phone="01001112222")
    driver_b = _create_driver(client, company_id=co_b, full_name="Driver B", phone="01003334444")
    dev_id = _create_stock_device(client, code="DEV-LIVE-1", serial="SN-LIVE-1")

    # Install device in Company A's truck and record a reading
    inst_a = client.post(
        f"/api/v1/devices/{dev_id}/install",
        json={
            "company_id": co_a,
            "truck_id": truck_a,
            "installer_name": "Tech One",
            "installer_phone": "01009998888",
            "installed_on": "2026-12-19",
        },
        headers=ORIGIN_HEADERS,
    )
    assert inst_a.status_code == 201

    PostgresTelemetryRepository(db_session).insert_telemetry_reading(
        TelemetryReadingCreate(
            device_id=dev_id,
            recorded_at=datetime.now(UTC),
            latitude=Decimal("30.044400"),
            longitude=Decimal("31.235700"),
            temperature_c=Decimal("9.00"),
            device_status="Cooling",
            warning_note="Door sensor check",
        ),
    )
    db_session.commit()

    s_a = _create_in_progress_shipment(
        client, company_id=co_a, truck_id=truck_a, driver_id=driver_a
    )

    # First call WITHOUT ?opened=true still logs live_data.opened via gap_safety_net
    # and does NOT send Set-Cookie (no sliding refresh on poll!)
    first_poll = client.get(
        f"/api/v1/shipments/{s_a['id']}/live",
        headers=LIVE_HEADERS,
    )
    assert first_poll.status_code == 200
    assert "set-cookie" not in first_poll.headers
    data = first_poll.json()
    assert data["device"]["code"] == "DEV-LIVE-1"
    assert Decimal(data["reading"]["temperature_c"]) == Decimal("9.00")
    assert data["out_of_range"] is True
    assert data["is_offline"] is False
    assert "Door sensor check" in data["warnings"]

    # Out-of-range live reading adds NOTHING to the company's Alerts tab (P011 AC #3, P014)
    alerts = client.get(f"/api/v1/companies/{co_a}/alerts").json()
    assert alerts["total"] == 0

    # Immediate second 30s poll (opened=false) writes ZERO new activity_log rows & no Set-Cookie
    second_poll = client.get(
        f"/api/v1/shipments/{s_a['id']}/live",
        headers=LIVE_HEADERS,
    )
    assert second_poll.status_code == 200
    assert "set-cookie" not in second_poll.headers

    db_session.expire_all()
    opened_logs = [
        e
        for e in PostgresActivityRepository(db_session).iter_entries_ordered()
        if e.action == "live_data.opened"
    ]
    assert len(opened_logs) == 1
    assert opened_logs[0].details["trigger"] == "gap_safety_net"

    # Simulate >90s gap in live_view_visits -> next poll logs gap_safety_net again
    db_session.execute(
        text("UPDATE live_view_visits SET last_called_at = now() - interval '95 seconds'")
    )
    db_session.commit()
    after_gap = client.get(
        f"/api/v1/shipments/{s_a['id']}/live",
        headers=LIVE_HEADERS,
    )
    assert after_gap.status_code == 200
    db_session.expire_all()
    opened_logs = [
        e
        for e in PostgresActivityRepository(db_session).iter_entries_ordered()
        if e.action == "live_data.opened"
    ]
    assert len(opened_logs) == 2

    # Explicit ?opened=true refreshes sliding cookie (Set-Cookie present) and logs explicit
    explicit_open = client.get(
        f"/api/v1/shipments/{s_a['id']}/live",
        params={"opened": "true"},
        headers=LIVE_HEADERS,
    )
    assert explicit_open.status_code == 200
    assert "set-cookie" in explicit_open.headers

    # Move device from Company A -> Company B; Company B must NOT see Company A's old reading
    # Complete S-A first or just remove device from truck_a
    removed = client.post(
        f"/api/v1/devices/{dev_id}/remove",
        json={
            "removed_by_name": "Tech One",
            "removed_by_phone": "01009998888",
            "removed_on": "2026-12-19",
        },
        headers=ORIGIN_HEADERS,
    )
    assert removed.status_code == 200

    # Ensure Company B's installation created_at is strictly after Company A's reading
    time.sleep(0.05)
    inst_b = client.post(
        f"/api/v1/devices/{dev_id}/install",
        json={
            "company_id": co_b,
            "truck_id": truck_b,
            "installer_name": "Tech Two",
            "installer_phone": "01007776666",
            "installed_on": "2026-12-19",
        },
        headers=ORIGIN_HEADERS,
    )
    assert inst_b.status_code == 201
    # Push Company A's reading strictly before inst_b's created_at (already true via sleep,
    # also test with an explicit 5-minute-old reading for offline check after post-install reading)
    s_b = _create_in_progress_shipment(
        client, company_id=co_b, truck_id=truck_b, driver_id=driver_b
    )

    live_b_empty = client.get(
        f"/api/v1/shipments/{s_b['id']}/live",
        params={"opened": "true"},
        headers=LIVE_HEADERS,
    )
    assert live_b_empty.status_code == 200
    b_body = live_b_empty.json()
    assert b_body["device"]["code"] == "DEV-LIVE-1"
    assert b_body["reading"] is None
    assert b_body["is_offline"] is True

    # Cleanup pruning removes stale (>12h) visits and logout deletes session's visits
    db_session.execute(
        text("UPDATE live_view_visits SET last_called_at = now() - interval '13 hours'")
    )
    db_session.commit()
    summary = run_cleanup_once()
    assert summary.pruned_counts.get("live_view_visits", 0) >= 1

    # Re-create a visit and verify logout deletes it
    assert (
        client.get(
            f"/api/v1/shipments/{s_b['id']}/live",
            params={"opened": "true"},
            headers=LIVE_HEADERS,
        ).status_code
        == 200
    )
    assert db_session.execute(text("SELECT count(*) FROM live_view_visits")).scalar_one() == 1
    assert client.post("/api/v1/auth/logout", headers=ORIGIN_HEADERS).status_code == 204
    db_session.expire_all()
    assert db_session.execute(text("SELECT count(*) FROM live_view_visits")).scalar_one() == 0

    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True
