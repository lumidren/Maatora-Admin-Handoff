"""Regression tests for T005, T007, T011, and T012 adversarial audit findings."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import cli
from app.schemas.stock_schemas import cairo_today

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}


def _login_admin(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_mark_fault_stale_company_id_after_device_removed_returns_409(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T007 Finding #1: stale company tab Report fault after remove returns 409 EDIT_CONFLICT."""
    _login_admin(client, monkeypatch)
    today = cairo_today()
    company_id = _create_company(client, name="Stale Fault Co")
    truck_id = client.post(
        f"/api/v1/companies/{company_id}/trucks",
        json={"plate": "ط ٩٠٩", "note": "   "},
        headers=ORIGIN_HEADERS,
    ).json()
    # T005 Finding #8: whitespace-only note coerces to None (NULL)
    assert truck_id["note"] is None

    purchase_id = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": (today - timedelta(days=5)).isoformat(),
            "model": "Teltonika FMB920",
            "quantity": "2",
            "bought_by": "Omar",
            "received_by": "Mustafa",
        },
        headers=ORIGIN_HEADERS,
    ).json()["id"]
    dev_id = client.post(
        "/api/v1/devices",
        json={"purchase_id": purchase_id, "code": "MT-STALE-1", "serial_number": "SN-STALE-1"},
        headers=ORIGIN_HEADERS,
    ).json()["id"]

    # Install then remove back to in_stock
    assert (
        client.post(
            f"/api/v1/devices/{dev_id}/install",
            json={
                "truck_id": truck_id["id"],
                "company_id": company_id,
                "installer_name": "Ali",
                "installer_phone": "01001234567",
                "installed_on": today.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/devices/{dev_id}/remove",
            json={
                "company_id": company_id,
                "removed_by_name": "Ali",
                "removed_by_phone": "01001234567",
                "removed_on": today.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )

    # Stale company Devices tab submits Report fault with company_id -> must be 409 EDIT_CONFLICT
    stale_fault = client.post(
        f"/api/v1/devices/{dev_id}/mark-fault",
        json={
            "company_id": company_id,
            "fault_on": today.isoformat(),
            "fault_note": "Stale report",
            "removed_by_name": "Ali",
            "removed_by_phone": "01001234567",
        },
        headers=ORIGIN_HEADERS,
    )
    assert stale_fault.status_code == 409
    assert stale_fault.json()["error"]["code"] == "EDIT_CONFLICT"
    # Device remains cleanly in_stock
    assert client.get(f"/api/v1/devices/{dev_id}").json()["status"] == "in_stock"


def test_shipment_decimal_canonicalization_per_field_422_inactive_edit_and_phone_search(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T011/T012 Findings #1, #4, #5, #8, #9: Decimal scale, per-field 422, inactive edit, phone."""
    _login_admin(client, monkeypatch)
    company_id = _create_company(client, name="Edge Case Fleet")
    truck_1 = client.post(
        f"/api/v1/companies/{company_id}/trucks",
        json={"plate": "س ١٢٣"},
        headers=ORIGIN_HEADERS,
    ).json()["id"]
    driver_1 = client.post(
        f"/api/v1/companies/{company_id}/drivers",
        json={"full_name": "Mona Zaki", "phone": "0100 123 4567"},
        headers=ORIGIN_HEADERS,
    ).json()["id"]
    driver_2 = client.post(
        f"/api/v1/companies/{company_id}/drivers",
        json={"full_name": "Nour Ali", "phone": "0100 987 6543"},
        headers=ORIGIN_HEADERS,
    ).json()["id"]

    # T011 Finding #8: +20 (0)100 and 0020 100 phone searches find +201001234567
    for query in ("+20 (0)100 123", "0020 100 123"):
        found = client.get(
            f"/api/v1/companies/{company_id}/drivers", params={"search": query}
        ).json()
        assert [row["full_name"] for row in found["items"]] == ["Mona Zaki"], query

    # T012 Finding #4: POST status=planned with missing fields returns per-field 422 locs
    missing_planned = client.post(
        "/api/v1/shipments",
        json={"status": "planned", "company_id": company_id},
        headers=ORIGIN_HEADERS,
    )
    assert missing_planned.status_code == 422
    locs = {tuple(item["loc"]) for item in missing_planned.json()["error"]["details"]}
    assert ("body", "truck_id") in locs
    assert ("body", "origin") in locs
    assert ("body", "planned_start") in locs

    # T012 Finding #1: extreme-scale zero / -0.0 / 2.50 canonicalize cleanly without 500
    now = datetime.now(UTC)
    created = client.post(
        "/api/v1/shipments",
        json={
            "status": "planned",
            "company_id": company_id,
            "truck_id": truck_1,
            "driver_id": driver_1,
            "origin": "Cairo",
            "destination": "Alexandria",
            "temp_min_c": "0e-1000000",
            "temp_max_c": "2.50",
            "planned_start": (now + timedelta(hours=1)).isoformat(),
            "planned_end": (now + timedelta(hours=6)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert created.status_code == 201
    shipment = created.json()
    assert shipment["temp_min_c"] == "0.0"
    assert shipment["temp_max_c"] == "2.5"

    # T012 Finding #9: ALREADY_BOOKED displays title-cased "(Planned)"
    booked = client.post(
        "/api/v1/shipments",
        json={
            "status": "planned",
            "company_id": company_id,
            "truck_id": truck_1,
            "driver_id": driver_2,
            "origin": "Giza",
            "destination": "Suez",
            "temp_min_c": "-0.0",
            "temp_max_c": "1e1",
            "planned_start": (now + timedelta(hours=2)).isoformat(),
            "planned_end": (now + timedelta(hours=7)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert booked.status_code == 409
    assert booked.json()["error"]["code"] == "ALREADY_BOOKED"
    assert "(Planned)" in booked.json()["error"]["message"]

    # T012 Finding #5: deactivating company does not block editing an already-Planned shipment
    deact = client.patch(
        f"/api/v1/companies/{company_id}",
        json={"version": 1, "is_active": False},
        headers=ORIGIN_HEADERS,
    )
    assert deact.status_code == 200

    edited = client.patch(
        f"/api/v1/shipments/{shipment['id']}",
        json={"version": 1, "destination": "Port Said"},
        headers=ORIGIN_HEADERS,
    )
    assert edited.status_code == 200
    assert edited.json()["destination"] == "Port Said"
