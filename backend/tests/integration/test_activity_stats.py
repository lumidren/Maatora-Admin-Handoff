"""Real-PostgreSQL tests for T014: company last-7-days activity stats (P010)."""

import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import cli
from app.repositories.postgres import PostgresTelemetryRepository
from app.schemas.live_schemas import TelemetryReadingCreate
from app.services.container import ServiceContainer

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}
CAIRO_TZ = ZoneInfo("Africa/Cairo")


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


def _create_devices(client: TestClient, *, count: int) -> list[int]:
    purchase = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": "2026-11-01",
            "bought_by": "Omar",
            "received_by": "Mustafa",
            "model": "TempTrack Pro",
            "quantity": str(count),
        },
        headers=ORIGIN_HEADERS,
    )
    assert purchase.status_code == 201
    pid = int(purchase.json()["id"])
    ids: list[int] = []
    for idx in range(count):
        dev = client.post(
            "/api/v1/devices",
            json={
                "code": f"DEV-STAT-{idx + 1}",
                "serial_number": f"SN-STAT-{idx + 1}",
                "purchase_id": pid,
            },
            headers=ORIGIN_HEADERS,
        )
        assert dev.status_code == 201
        ids.append(int(dev.json()["id"]))
    return ids


def test_empty_company_404_and_cairo_7_day_window(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty company returns zeros & 7 Cairo days; unknown company -> 404; Dec 11 window check."""
    _login_admin(client, monkeypatch)
    co = _create_company(client, name="Quiet Co")

    missing = client.get("/api/v1/companies/99999/activity")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"

    empty = client.get(f"/api/v1/companies/{co}/activity")
    assert empty.status_code == 200
    body = empty.json()
    assert len(body["daily"]) == 7
    assert body["shipments_by_status"] == {
        "draft": 0,
        "planned": 0,
        "in_progress": 0,
        "completed": 0,
        "cancelled": 0,
    }
    assert body["readings_out_of_limits"] == 0
    assert body["trucks_with_data"] == 0
    assert body["devices_online"] == 0
    assert body["devices_offline"] == 0

    # Frozen on 11 Dec 2026 Cairo -> window is 5 Dec 2026 to 11 Dec 2026
    dec11_cairo = datetime(2026, 12, 11, 14, 0, tzinfo=CAIRO_TZ)
    stats = ServiceContainer.postgres(db_session).activity_stats.get_company_activity_stats(
        company_id=co, now=dec11_cairo
    )
    assert stats.window_start.isoformat() == "2026-12-05"
    assert stats.window_end.isoformat() == "2026-12-11"
    assert len(stats.daily) == 7
    assert stats.daily[0].date.isoformat() == "2026-12-05"
    assert stats.daily[-1].date.isoformat() == "2026-12-11"


def test_activity_stats_shipments_out_of_limits_online_offline_and_company_isolation(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify all 4 stats, Draft-without-start exclusion, 4-min online rule, and isolation."""
    _login_admin(client, monkeypatch)
    co_a = _create_company(client, name="Alpha Cold")
    co_b = _create_company(client, name="Beta Cold")

    t_a1 = _create_truck(client, company_id=co_a, plate="أ ١١١")
    t_a2 = _create_truck(client, company_id=co_a, plate="أ ٢٢٢")
    t_b1 = _create_truck(client, company_id=co_b, plate="ب ١١١")

    d_a1 = _create_driver(client, company_id=co_a, full_name="Driver A1", phone="01001112222")
    d_b1 = _create_driver(client, company_id=co_b, full_name="Driver B1", phone="01003334444")

    dev_online, dev_offline, dev_b = _create_devices(client, count=3)

    # Install 2 devices in Company A (t_a1 -> online, t_a2 -> offline) and 1 in Company B
    for co, tid, did in (
        (co_a, t_a1, dev_online),
        (co_a, t_a2, dev_offline),
        (co_b, t_b1, dev_b),
    ):
        inst = client.post(
            f"/api/v1/devices/{did}/install",
            json={
                "company_id": co,
                "truck_id": tid,
                "installer_name": "Tech",
                "installer_phone": "01009998888",
                "installed_on": "2026-12-19",
            },
            headers=ORIGIN_HEADERS,
        )
        assert inst.status_code == 201

    # Backdate installation created_at by 1 hour so readings 5 min ago & 1 min ago are post-install
    db_session.execute(
        text("UPDATE device_installations SET created_at = now() - interval '1 hour'")
    )
    db_session.commit()

    now = datetime.now(UTC)
    two_days_ago = now - timedelta(days=2)

    # Company A:
    # 1) Draft without planned_start -> MUST NOT be counted
    assert (
        client.post(
            "/api/v1/shipments",
            json={"status": "draft", "company_id": co_a},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 201
    )
    # 2) In Progress shipment on t_a1 (limits 2..8 C) planned 2 days ago
    s_a = client.post(
        "/api/v1/shipments",
        json={
            "status": "planned",
            "company_id": co_a,
            "truck_id": t_a1,
            "driver_id": d_a1,
            "origin": "Cairo",
            "destination": "Alexandria",
            "temp_min_c": "2.0",
            "temp_max_c": "8.0",
            "planned_start": two_days_ago.isoformat(),
            "planned_end": (two_days_ago + timedelta(hours=6)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    ).json()
    assert (
        client.post(
            f"/api/v1/shipments/{s_a['id']}/transition",
            json={"to": "in_progress", "version": 1},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    # Backdate actual_start by 30 minutes so readings at -5m and -1m fall inside the shipment
    db_session.execute(
        text("UPDATE shipments SET actual_start = now() - interval '30 minutes' WHERE id = :sid"),
        {"sid": s_a["id"]},
    )
    db_session.commit()

    # Company B: In Progress shipment + out-of-range reading (must NEVER affect Company A)
    s_b = client.post(
        "/api/v1/shipments",
        json={
            "status": "planned",
            "company_id": co_b,
            "truck_id": t_b1,
            "driver_id": d_b1,
            "origin": "Giza",
            "destination": "Aswan",
            "temp_min_c": "2.0",
            "temp_max_c": "8.0",
            "planned_start": now.isoformat(),
            "planned_end": (now + timedelta(hours=6)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    ).json()
    assert (
        client.post(
            f"/api/v1/shipments/{s_b['id']}/transition",
            json={"to": "in_progress", "version": 1},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    db_session.execute(
        text("UPDATE shipments SET actual_start = now() - interval '30 minutes' WHERE id = :sid"),
        {"sid": s_b["id"]},
    )
    db_session.commit()

    # Telemetry readings:
    # - dev_online (Company A, t_a1): 9.0 C (out of limits) 1 min ago + 5.0 C (in limits) 2 min ago
    # - dev_offline (Company A, t_a2): 4.0 C 5m ago -> offline (>4m), still a truck with data
    # - dev_b (Company B, t_b1): 15.0 C (out of limits) 1 min ago
    for did, mins_ago, temp in (
        (dev_online, 2, "5.00"),
        (dev_online, 1, "9.00"),
        (dev_offline, 5, "4.00"),
        (dev_b, 1, "15.00"),
    ):
        PostgresTelemetryRepository(db_session).insert_telemetry_reading(
            TelemetryReadingCreate(
                device_id=did,
                recorded_at=now - timedelta(minutes=mins_ago),
                latitude=Decimal("30.044400"),
                longitude=Decimal("31.235700"),
                temperature_c=Decimal(temp),
                device_status="Cooling",
            ),
        )
    db_session.commit()

    # Fetch Company A's 7-day activity stats via HTTP
    resp_a = client.get(f"/api/v1/companies/{co_a}/activity")
    assert resp_a.status_code == 200
    a = resp_a.json()
    assert a["shipments_by_status"] == {
        "draft": 0,
        "planned": 0,
        "in_progress": 1,
        "completed": 0,
        "cancelled": 0,
    }
    assert a["readings_out_of_limits"] == 1
    assert a["trucks_with_data"] == 2
    assert a["devices_online"] == 1
    assert a["devices_offline"] == 1

    # Verify the specific Cairo day bar grew by 1 for in_progress
    target_day = two_days_ago.astimezone(CAIRO_TZ).date().isoformat()
    day_entry = next(row for row in a["daily"] if row["date"] == target_day)
    assert day_entry["in_progress"] == 1
    assert sum(row["in_progress"] for row in a["daily"]) == 1

    # Verify Company B's stats are isolated
    resp_b = client.get(f"/api/v1/companies/{co_b}/activity")
    assert resp_b.status_code == 200
    b = resp_b.json()
    assert b["shipments_by_status"]["in_progress"] == 1
    assert b["readings_out_of_limits"] == 1
    assert b["trucks_with_data"] == 1
    assert b["devices_online"] == 1
    assert b["devices_offline"] == 0
