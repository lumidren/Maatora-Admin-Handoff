"""End-to-end HTTP API tests via FastAPI TestClient + DI InMemoryStore (zero DB)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.schemas.live_schemas import TelemetryReadingCreate
from app.services.container import ServiceContainer

ORIGIN = {"Origin": "http://localhost:5173"}


def _sign_in(client: TestClient, container: ServiceContainer) -> None:
    container.auth.create_admin(
        full_name="API Admin",
        email="api@maatora.com",
        password="ValidPassword123!",
    )
    resp = client.post(
        "/api/v1/auth/login",
        headers=ORIGIN,
        json={"email": "api@maatora.com", "password": "ValidPassword123!"},
    )
    assert resp.status_code == 200
    assert resp.json()["email"] == "api@maatora.com"


def test_full_end_to_end_http_workflow_in_memory(
    client: TestClient, container: ServiceContainer
) -> None:
    _sign_in(client, container)

    # 1. Auth /me
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["full_name"] == "API Admin"

    # 2. Create company + upload contract PDF + download PDF
    c_resp = client.post(
        "/api/v1/companies",
        headers=ORIGIN,
        json={
            "name": "Delta Fresh",
            "contract_signed_on": "2026-01-10",
            "contract_starts_on": "2026-01-15",
            "contact_name": "Tarek Adel",
            "contact_phone": "01022223333",
            "contact_email": "tarek@deltafresh.eg",
            "contact_address": "Cairo, Egypt",
            "is_active": True,
        },
    )
    assert c_resp.status_code == 201
    cid = c_resp.json()["id"]

    pdf_resp = client.post(
        f"/api/v1/companies/{cid}/contracts",
        headers=ORIGIN,
        data={
            "number": "DF-2026-01",
            "contractor_name": "Maatora LLC",
            "signed_on": "2026-01-10",
            "starts_on": "2026-01-15",
        },
        files={"pdf": ("contract.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
    )
    assert pdf_resp.status_code == 201
    contract_id = pdf_resp.json()["id"]

    dl = client.get(f"/api/v1/companies/{cid}/contracts/{contract_id}/pdf")
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "application/pdf"
    assert dl.content.startswith(b"%PDF-1.4")

    # 3. Truck & Driver
    t_resp = client.post(
        f"/api/v1/companies/{cid}/trucks",
        headers=ORIGIN,
        json={"plate": "ك ل م 789", "model": "Volvo FH"},
    )
    assert t_resp.status_code == 201
    tid = t_resp.json()["id"]

    d_resp = client.post(
        f"/api/v1/companies/{cid}/drivers",
        headers=ORIGIN,
        json={"full_name": "Mahmoud Said", "phone": "01234567890"},
    )
    assert d_resp.status_code == 201
    did = d_resp.json()["id"]

    # 4. Purchase + Device + Install + Subscription check
    p_resp = client.post(
        "/api/v1/purchases",
        headers=ORIGIN,
        data={
            "purchased_on": "2026-02-01",
            "model": "MT-100",
            "quantity": "5",
            "bought_by": "Omar",
            "received_by": "Mustafa",
        },
    )
    assert p_resp.status_code == 201
    pid = p_resp.json()["id"]

    dev_resp = client.post(
        "/api/v1/devices",
        headers=ORIGIN,
        json={"purchase_id": pid, "code": "MT-001", "serial_number": "SN-1001"},
    )
    assert dev_resp.status_code == 201
    dev_id = dev_resp.json()["id"]

    inst_resp = client.post(
        f"/api/v1/devices/{dev_id}/install",
        headers=ORIGIN,
        json={
            "truck_id": tid,
            "company_id": cid,
            "installer_name": "Youssef",
            "installer_phone": "01199998888",
            "installed_on": "2026-02-05",
        },
    )
    assert inst_resp.status_code == 201

    subs_resp = client.get(f"/api/v1/companies/{cid}/subscriptions")
    assert subs_resp.status_code == 200
    assert len(subs_resp.json()) == 1

    # 5. Shipment Planned -> In Progress -> Live endpoint -> 7-day stats
    now = datetime.now(UTC)
    s_resp = client.post(
        "/api/v1/shipments",
        headers=ORIGIN,
        json={
            "status": "planned",
            "company_id": cid,
            "truck_id": tid,
            "driver_id": did,
            "origin": "Cairo",
            "destination": "Port Said",
            "temp_min_c": "2.0",
            "temp_max_c": "6.0",
            "planned_start": (now + timedelta(hours=1)).isoformat(),
            "planned_end": (now + timedelta(hours=4)).isoformat(),
        },
    )
    assert s_resp.status_code == 201
    sid = s_resp.json()["id"]

    tr_resp = client.post(
        f"/api/v1/shipments/{sid}/transition",
        headers=ORIGIN,
        json={"to": "in_progress", "version": 1},
    )
    assert tr_resp.status_code == 200
    assert tr_resp.json()["status"] == "in_progress"

    container.live.ingest_reading(
        TelemetryReadingCreate(
            device_id=dev_id,
            recorded_at=now,
            latitude=Decimal("30.05"),
            longitude=Decimal("31.24"),
            temperature_c=Decimal("4.2"),
            device_status="ok",
        )
    )
    live_resp = client.get(f"/api/v1/shipments/{sid}/live")
    assert live_resp.status_code == 200
    assert live_resp.json()["out_of_range"] is False
    assert live_resp.json()["is_offline"] is False

    stats_resp = client.get(f"/api/v1/companies/{cid}/activity")
    assert stats_resp.status_code == 200
    assert stats_resp.json()["shipments_by_status"]["in_progress"] == 1

    # 6. Activity log & hash-chain verify endpoint
    log_resp = client.get("/api/v1/activity-log")
    assert log_resp.status_code == 200
    assert log_resp.json()["total"] >= 8

    verify_resp = client.get("/api/v1/activity-log/verify")
    assert verify_resp.status_code == 200
    assert verify_resp.json()["ok"] is True

    # 7. Logout invalidates cookie
    out_resp = client.post("/api/v1/auth/logout", headers=ORIGIN)
    assert out_resp.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
