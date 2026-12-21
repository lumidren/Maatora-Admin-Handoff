"""End-to-end HTTP workflows through the real FastAPI app on ``REPO_BACKEND=inmemory``.

Same routes, payloads, status codes, cookies and error envelopes as the PostgreSQL integration
tests, but every request lands in the process-wide ``InMemoryStore`` (no database at all).
"""

import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import cli
from app.core.settings import get_settings
from app.repositories.inmemory.store import InMemoryStore
from app.schemas.live_schemas import TelemetryReadingCreate
from app.services.container import ServiceContainer

LIVE_HEADERS = {"X-Requested-With": "fetch", "Sec-Fetch-Site": "same-origin"}
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
EMAIL = "admin@maatora.com"
PASSWORD = "StrongPass123"


def _sign_in(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> int:
    """Create the admin through the CLI (as in production), then sign in over HTTP."""
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{PASSWORD}\n"))
    args = ["create-admin", "--email", EMAIL, "--full-name", "Omar Riad", "--password-stdin"]
    assert cli.main(args) == 0
    resp = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    assert "httponly" in resp.headers["set-cookie"].lower()
    body = resp.json()
    assert set(body) == {"id", "full_name", "email"}
    return int(body["id"])


def _error(resp: Any, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    envelope: dict[str, Any] = resp.json()["error"]
    assert envelope["code"] == code
    assert set(envelope) == {"code", "message", "details"}
    return envelope


def _company_payload(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "contract_signed_on": "2026-11-01",
        "contract_starts_on": "2026-11-05",
        "contact_name": "Tarek Adel",
        "contact_phone": "0102 222 3333",
        "contact_email": "Tarek@DeltaFresh.EG",
        "contact_address": "Cairo, Egypt",
        "is_active": True,
    }


def _verify_chain(store: InMemoryStore) -> int:
    """Check the hash chain on the same store the API wrote to; return its row count."""
    with store.lock:
        check = ServiceContainer.in_memory(store).activity.verify_log_chain()
    assert check.ok is True, check
    return check.row_count


def test_full_end_to_end_http_workflow_in_memory(
    client: TestClient, store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sign-in -> company + contract PDF -> fleet -> stock -> install -> shipment -> live
    -> alerts -> activity log -> sign-out, all over HTTP on the in-memory backend."""
    assert client.get("/api/v1/auth/me").status_code == 401
    admin_id = _sign_in(client, monkeypatch)

    me = client.get("/api/v1/auth/me", headers={"Sec-Fetch-Site": "same-origin"})
    assert me.status_code == 200
    assert me.json() == {"id": admin_id, "full_name": "Omar Riad", "email": EMAIL}
    assert "maatora_access_token=" in me.headers.get("set-cookie", "")

    # 1. Company: create (normalised contact), duplicate name, optimistic-lock edit.
    created = client.post("/api/v1/companies", json=_company_payload("Delta Fresh"))
    assert created.status_code == 201
    company = created.json()
    cid = int(company["id"])
    assert company["contact_phone"] == "+201022223333"
    assert company["contact_email"] == "tarek@deltafresh.eg"
    assert company["version"] == 1
    _error(
        client.post("/api/v1/companies", json=_company_payload("  DELTA fresh ")),
        409,
        "ALREADY_EXISTS",
    )
    edited = client.patch(f"/api/v1/companies/{cid}", json={"version": 1, "contact_name": "Tarek"})
    assert edited.status_code == 200
    assert edited.json()["version"] == 2
    _error(
        client.patch(f"/api/v1/companies/{cid}", json={"version": 1, "contact_name": "Stale"}),
        409,
        "EDIT_CONFLICT",
    )
    _error(client.delete(f"/api/v1/companies/{cid}"), 405, "METHOD_NOT_ALLOWED")
    _error(client.get("/api/v1/companies/99999"), 404, "NOT_FOUND")

    # 2. Contract with a mandatory PDF; download it back.
    contract = client.post(
        f"/api/v1/companies/{cid}/contracts",
        data={
            "number": "DF-2026-01",
            "contractor_name": "Maatora LLC",
            "signed_on": "2026-11-01",
            "starts_on": "2026-11-05",
        },
        files={"pdf": ("contract.pdf", PDF_BYTES, "application/pdf")},
    )
    assert contract.status_code == 201, contract.text
    contract_id = contract.json()["id"]
    assert contract.json()["pdf_original_name"] == "contract.pdf"
    assert contract.json()["pdf_size_bytes"] == len(PDF_BYTES)
    assert len(store.stored_files) == 1
    assert len(list(get_settings().upload_dir.iterdir())) == 1

    pdf = client.get(f"/api/v1/companies/{cid}/contracts/{contract_id}/pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content == PDF_BYTES
    assert pdf.headers["content-disposition"].endswith('.pdf"')
    _error(
        client.post(
            f"/api/v1/companies/{cid}/contracts",
            data={
                "number": "DF-NOT-PDF",
                "contractor_name": "Maatora LLC",
                "signed_on": "2026-11-01",
                "starts_on": "2026-11-05",
            },
            files={"pdf": ("notes.txt", b"plain text", "text/plain")},
        ),
        422,
        "NOT_A_PDF",
    )
    contracts = client.get(f"/api/v1/companies/{cid}/contracts").json()
    assert contracts["total"] == 1

    # 3. Trucks and drivers.
    truck = client.post(
        f"/api/v1/companies/{cid}/trucks", json={"plate": "ك ل م ٧٨٩", "model": "Volvo FH"}
    )
    assert truck.status_code == 201
    assert truck.json()["plate"] == "كلم789"
    tid = int(truck.json()["id"])
    _error(
        client.post(f"/api/v1/companies/{cid}/trucks", json={"plate": "كلم 789"}),
        409,
        "ALREADY_EXISTS",
    )
    _error(
        client.post(f"/api/v1/companies/{cid}/trucks", json={"plate": "ABC 123"}),
        422,
        "VALIDATION_FAILED",
    )
    driver = client.post(
        f"/api/v1/companies/{cid}/drivers",
        json={"full_name": "Mahmoud Said", "phone": "01234567890"},
    )
    assert driver.status_code == 201
    assert driver.json()["phone"] == "+201234567890"
    did = int(driver.json()["id"])
    trucks_page = client.get(f"/api/v1/companies/{cid}/trucks").json()
    assert [t["id"] for t in trucks_page["items"]] == [tid]

    # 4. Purchase (multipart + receipt PDF) -> device -> install -> subscription.
    purchase = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": "2026-11-01",
            "model": "MT-100",
            "quantity": "5",
            "bought_by": "Omar Riad",
            "received_by": "Mona Adel",
            "supplier": "ColdTech Egypt",
            "total_cost": "12500",
        },
        files={"receipt": ("receipt.pdf", PDF_BYTES, "application/pdf")},
    )
    assert purchase.status_code == 201, purchase.text
    pid = int(purchase.json()["id"])
    assert purchase.json()["total_cost"] == "12500.00"
    assert purchase.json()["receipt_original_name"] == "receipt.pdf"
    receipt = client.get(f"/api/v1/purchases/{pid}/receipt")
    assert receipt.status_code == 200
    assert receipt.content == PDF_BYTES

    device = client.post(
        "/api/v1/devices", json={"purchase_id": pid, "code": "MT-001", "serial_number": "SN-1001"}
    )
    assert device.status_code == 201
    dev_id = int(device.json()["id"])
    assert device.json()["model"] == "MT-100"
    assert device.json()["status"] == "in_stock"
    _error(
        client.post(
            "/api/v1/devices",
            json={"purchase_id": pid, "code": "MT-001", "serial_number": "SN-1002"},
        ),
        409,
        "ALREADY_EXISTS",
    )

    install = client.post(
        f"/api/v1/devices/{dev_id}/install",
        json={
            "truck_id": tid,
            "company_id": cid,
            "installer_name": "Youssef",
            "installer_phone": "01199998888",
            "installed_on": "2026-11-05",
        },
    )
    assert install.status_code == 201, install.text
    assert install.json()["device_code"] == "MT-001"
    assert install.json()["truck_plate"] == "كلم789"
    subs = client.get(f"/api/v1/companies/{cid}/subscriptions").json()
    assert subs["total"] == 1
    assert subs["items"][0]["ends_on"] is None
    assert client.get(f"/api/v1/companies/{cid}/devices").json()["total"] == 1
    _error(client.delete(f"/api/v1/companies/{cid}/trucks/{tid}"), 409, "DEVICE_INSTALLED")

    # 5. Shipment: Planned -> double booking refused -> In Progress.
    now = datetime.now(UTC)
    shipment_body = {
        "status": "planned",
        "company_id": cid,
        "truck_id": tid,
        "driver_id": did,
        "origin": "Cairo",
        "destination": "Port Said",
        "temp_min_c": "2.0",
        "temp_max_c": "6.0",
        "planned_start": (now - timedelta(hours=1)).isoformat(),
        "planned_end": (now + timedelta(hours=4)).isoformat(),
    }
    planned = client.post("/api/v1/shipments", json=shipment_body)
    assert planned.status_code == 201, planned.text
    sid = int(planned.json()["id"])
    assert planned.json()["code"].startswith("S-")
    assert planned.json()["device_code"] == "MT-001"
    clash = _error(client.post("/api/v1/shipments", json=shipment_body), 409, "ALREADY_BOOKED")
    assert clash["details"]["field"] == "truck_id"
    _error(
        client.get(f"/api/v1/shipments/{sid}/live", headers=LIVE_HEADERS), 409, "NOT_IN_PROGRESS"
    )

    started = client.post(
        f"/api/v1/shipments/{sid}/transition", json={"to": "in_progress", "version": 1}
    )
    assert started.status_code == 200
    assert started.json()["status"] == "in_progress"
    assert started.json()["actual_start"] is not None
    _error(
        client.post(f"/api/v1/shipments/{sid}/transition", json={"to": "completed", "version": 1}),
        409,
        "EDIT_CONFLICT",
    )
    company_shipments = client.get(f"/api/v1/companies/{cid}/shipments").json()
    assert [s["id"] for s in company_shipments["items"]] == [sid]

    # 6. Live data: a device reading arrives (telemetry ingest is not an HTTP route).
    with store.lock:
        ServiceContainer.in_memory(store).live.record_telemetry_reading(
            payload=TelemetryReadingCreate(
                device_id=dev_id,
                recorded_at=datetime.now(UTC),
                latitude=Decimal("30.05"),
                longitude=Decimal("31.24"),
                temperature_c=Decimal("4.2"),
                device_status="Cooling",
            )
        )
    _error(client.get(f"/api/v1/shipments/{sid}/live"), 403, "BAD_ORIGIN")
    live = client.get(
        f"/api/v1/shipments/{sid}/live", params={"opened": "true"}, headers=LIVE_HEADERS
    )
    assert live.status_code == 200
    assert "set-cookie" in live.headers
    body = live.json()
    assert body["device"]["code"] == "MT-001"
    assert Decimal(body["reading"]["temperature_c"]) == Decimal("4.2")
    assert body["out_of_range"] is False
    assert body["is_offline"] is False
    assert body["warnings"] == []
    poll = client.get(f"/api/v1/shipments/{sid}/live", headers=LIVE_HEADERS)
    assert poll.status_code == 200
    assert "set-cookie" not in poll.headers

    stats = client.get(f"/api/v1/companies/{cid}/activity")
    assert stats.status_code == 200
    assert stats.json()["shipments_by_status"]["in_progress"] == 1
    assert stats.json()["devices_online"] == 1
    assert stats.json()["trucks_with_data"] == 1
    assert len(stats.json()["daily"]) == 7

    # 7. Complete the shipment; report a fault; acknowledge; repair resolves the alert.
    completed = client.post(
        f"/api/v1/shipments/{sid}/transition", json={"to": "completed", "version": 2}
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    fault = client.post(
        f"/api/v1/devices/{dev_id}/mark-fault",
        json={
            "fault_on": "2026-11-20",
            "fault_note": "Probe reads -99",
            "company_id": cid,
            "removed_by_name": "Youssef",
            "removed_by_phone": "01199998888",
        },
    )
    assert fault.status_code == 200, fault.text
    assert fault.json()["status"] == "fault"
    open_alerts = client.get(f"/api/v1/companies/{cid}/alerts").json()
    assert open_alerts["total"] == 1
    alert_id = open_alerts["items"][0]["id"]
    acked = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", json={"company_id": cid})
    assert acked.status_code == 200
    assert acked.json()["acknowledged_by"] == admin_id
    _error(client.post(f"/api/v1/alerts/{alert_id}/acknowledge"), 409, "INVALID_TRANSITION")
    repaired = client.post(f"/api/v1/devices/{dev_id}/mark-repaired")
    assert repaired.status_code == 200
    assert repaired.json()["status"] == "in_stock"
    assert client.get(f"/api/v1/companies/{cid}/alerts").json()["total"] == 0
    resolved = client.get(f"/api/v1/companies/{cid}/alerts", params={"status": "resolved"})
    assert resolved.json()["total"] == 1
    subs_after = client.get(f"/api/v1/companies/{cid}/subscriptions").json()
    assert subs_after["items"][0]["ends_on"] == "2026-11-20"

    # 8. Activity log: newest first, filters, read-only, intact hash chain.
    log = client.get("/api/v1/activity-log")
    assert log.status_code == 200
    log_body = log.json()
    assert log_body["total"] == 17
    assert log_body["items"][0]["action"] == "device.marked_repaired"
    assert "admin.created" in log_body["filter_options"]["actions"]
    assert [a["full_name"] for a in log_body["filter_options"]["admins"]] == ["Omar Riad"]
    by_company = client.get("/api/v1/activity-log", params={"company_id": cid}).json()
    assert all(item["company_id"] == cid for item in by_company["items"])
    updates = client.get("/api/v1/activity-log", params={"action": "company.updated"}).json()
    assert updates["total"] == 1
    assert updates["items"][0]["details"] == {
        "changes": {"contact_name": {"old": "Tarek Adel", "new": "Tarek"}}
    }
    _error(client.post("/api/v1/activity-log", json={}), 405, "METHOD_NOT_ALLOWED")
    rows_before_logout = _verify_chain(store)
    assert rows_before_logout == log_body["total"]

    # 9. Sign out: cookie cleared, token revoked, signed_out logged.
    out = client.post("/api/v1/auth/logout")
    assert out.status_code == 204
    assert "max-age=0" in out.headers["set-cookie"].lower()
    assert len(store.revoked_tokens) == 1
    assert len(store.live_view_visits) == 0
    _error(client.get("/api/v1/auth/me"), 401, "UNAUTHENTICATED")
    _error(client.get("/api/v1/companies"), 401, "UNAUTHENTICATED")
    assert _verify_chain(store) == rows_before_logout + 1
    last = max(store.activity_log.values(), key=lambda row: row.id)
    assert last.action == "auth.signed_out"


def test_api_rejects_bad_origin_and_wrong_credentials_in_memory(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unsafe requests need the frontend Origin; wrong passwords get the uniform 401."""
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{PASSWORD}\n"))
    args = ["create-admin", "--email", EMAIL, "--full-name", "Omar Riad", "--password-stdin"]
    assert cli.main(args) == 0

    wrong = _error(
        client.post("/api/v1/auth/login", json={"email": EMAIL, "password": "WrongPass999"}),
        401,
        "UNAUTHENTICATED",
    )
    assert wrong["message"] == "Invalid email or password"
    unknown = _error(
        client.post(
            "/api/v1/auth/login", json={"email": "ghost@maatora.com", "password": PASSWORD}
        ),
        401,
        "UNAUTHENTICATED",
    )
    assert unknown["message"] == wrong["message"]

    _error(
        client.post(
            "/api/v1/auth/login",
            json={"email": EMAIL, "password": PASSWORD},
            headers={"Origin": "https://evil.example"},
        ),
        403,
        "BAD_ORIGIN",
    )
    assert _sign_in_ok(client)


def _sign_in_ok(client: TestClient) -> bool:
    resp = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    return bool(resp.status_code == 200 and client.get("/api/v1/auth/me").status_code == 200)
