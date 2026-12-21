"""Real-PostgreSQL tests for T006: purchases, receipt PDFs, device stock, fault/repair, archive."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.core.database import get_session_factory
from app.core.errors import InvalidTransitionError
from app.core.settings import get_settings
from app.repositories.postgres import PostgresActivityRepository, PostgresAdminRepository
from app.schemas.stock_schemas import DeviceCreate, PurchaseCreate, cairo_today
from app.services.container import ServiceContainer

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
SHARED_PURCHASES_FIXTURE = (
    Path(__file__).resolve().parents[3] / "shared" / "fixtures" / "purchases.json"
)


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


def test_purchases_validation_receipt_pdf_replacement_and_no_delete_grant(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Purchases save with/without cost+PDF, reject bad inputs, replace receipt keeping history."""
    _login_admin(client, monkeypatch)
    today = cairo_today()
    upload_dir: Path = get_settings().upload_dir

    # 1. Purchase with no cost, no supplier, no receipt -> 201 and /receipt -> 404.
    p1_resp = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": (today - timedelta(days=5)).isoformat(),
            "model": "MT-Pro-100",
            "quantity": "2",
            "bought_by": "Ahmed Ali",
            "received_by": "Mona Samir",
            "supplier": "",
            "total_cost": "",
        },
        headers=ORIGIN_HEADERS,
    )
    assert p1_resp.status_code == 201
    p1 = p1_resp.json()
    assert p1["total_cost"] is None
    assert p1["supplier"] is None
    assert p1["receipt_file_id"] is None
    assert client.get(f"/api/v1/purchases/{p1['id']}/receipt").status_code == 404

    # 2. Purchase with EGP cost and valid PDF receipt -> 201 and hardened inline PDF download.
    p2_resp = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": today.isoformat(),
            "model": "MT-Pro-200",
            "quantity": "3",
            "bought_by": "Ahmed Ali",
            "received_by": "Mona Samir",
            "supplier": "Cairo Sensors LLC",
            "total_cost": "12500.50",
        },
        files={"receipt": ("inv #1 (Dec).pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert p2_resp.status_code == 201
    p2 = p2_resp.json()
    p2_id = p2["id"]
    first_receipt_id = p2["receipt_file_id"]
    assert first_receipt_id is not None
    assert p2["total_cost"] == "12500.50"

    rcpt = client.get(f"/api/v1/purchases/{p2_id}/receipt")
    assert rcpt.status_code == 200
    assert rcpt.headers["content-type"] == "application/pdf"
    assert rcpt.headers["content-disposition"] == 'inline; filename="inv_1_Dec.pdf"'
    assert "object-src 'self'" in rcpt.headers["content-security-policy"]
    assert rcpt.headers["cross-origin-resource-policy"] == "same-origin"
    assert rcpt.headers["referrer-policy"] == "no-referrer"
    assert rcpt.headers["cache-control"] == "no-store"
    assert rcpt.content == VALID_PDF_BYTES

    # 3. Invalid purchases: future date, quantity < 1, multi-model, > 10 MB PDF, non-PDF.
    bad_cases = [
        (
            {
                "purchased_on": (today + timedelta(days=1)).isoformat(),
                "model": "MT-1",
                "quantity": "1",
                "bought_by": "A",
                "received_by": "B",
            },
            None,
            422,
            "VALIDATION_FAILED",
        ),
        (
            {
                "purchased_on": today.isoformat(),
                "model": "MT-1",
                "quantity": "0",
                "bought_by": "A",
                "received_by": "B",
            },
            None,
            422,
            "VALIDATION_FAILED",
        ),
        (
            {
                "purchased_on": today.isoformat(),
                "model": "MT-1, MT-2",
                "quantity": "2",
                "bought_by": "A",
                "received_by": "B",
            },
            None,
            422,
            "VALIDATION_FAILED",
        ),
        (
            {
                "purchased_on": today.isoformat(),
                "model": "MT-1",
                "quantity": "1",
                "bought_by": "A",
                "received_by": "B",
            },
            {"receipt": ("bad.pdf", b"NOT_PDF", "application/pdf")},
            422,
            "NOT_A_PDF",
        ),
        (
            {
                "purchased_on": today.isoformat(),
                "model": "MT-1",
                "quantity": "1",
                "bought_by": "A",
                "received_by": "B",
            },
            {"receipt": ("huge.pdf", b"%PDF-" + (b"x" * (10_485_760 + 5)), "application/pdf")},
            413,
            "FILE_TOO_LARGE",
        ),
    ]
    files_before = set(upload_dir.iterdir())
    for data, files, expected_status, expected_code in bad_cases:
        r = client.post("/api/v1/purchases", data=data, files=files, headers=ORIGIN_HEADERS)
        assert r.status_code == expected_status
        assert r.json()["error"]["code"] == expected_code
    assert set(upload_dir.iterdir()) == files_before

    # 4. Replace receipt PDF (> 1 MB proves PATCH /api/v1/purchases/{id} is in UPLOAD_ROUTES)
    # and keep prior stored_files row as history.
    large_valid_pdf = b"%PDF-1.4\n" + (b"A" * 1_200_000) + b"\n%%EOF\n"
    patch_resp = client.patch(
        f"/api/v1/purchases/{p2_id}",
        data={"version": "1", "supplier": "Cairo Sensors Updated"},
        files={"receipt": ("replacement.pdf", large_valid_pdf, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["version"] == 2
    assert patch_resp.json()["receipt_file_id"] != first_receipt_id
    stored_count = db_session.execute(text("SELECT count(*) FROM stored_files")).scalar_one()
    assert stored_count == 2

    # 5. maatora_app has no DELETE grant on purchases or devices.
    for table in ("purchases", "devices"):
        with pytest.raises(DBAPIError):
            db_session.execute(text(f"DELETE FROM {table}"))
        db_session.rollback()


def test_device_registration_concurrency_model_check_and_quantity_floor(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Registering enforces quantity under concurrency, single model, and quantity floor."""
    admin_id = _login_admin(client, monkeypatch)
    today = cairo_today()

    p = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": (today - timedelta(days=3)).isoformat(),
            "model": "MT-X1",
            "quantity": "2",
            "bought_by": "Omar",
            "received_by": "Ali",
        },
        headers=ORIGIN_HEADERS,
    ).json()
    pid = p["id"]

    # Mismatched model is refused with 422 VALIDATION_FAILED.
    bad_model = client.post(
        "/api/v1/devices",
        json={"purchase_id": pid, "code": "MT-0001", "serial_number": "SN-0001", "model": "OTHER"},
        headers=ORIGIN_HEADERS,
    )
    assert bad_model.status_code == 422
    assert bad_model.json()["error"]["code"] == "VALIDATION_FAILED"

    # Register 1st device now.
    d1 = client.post(
        "/api/v1/devices",
        json={"purchase_id": pid, "code": "MT-0001", "serial_number": "SN-0001", "model": "MT-X1"},
        headers=ORIGIN_HEADERS,
    )
    assert d1.status_code == 201
    assert d1.json()["model"] == "MT-X1"

    # Concurrent registration for 1 remaining slot: 1 succeeds, 1 gets INVALID_TRANSITION.
    def _register_concurrent(idx: int) -> str:
        session = get_session_factory()()
        try:
            ServiceContainer.postgres(session).stock.register_device(
                payload=DeviceCreate(
                    purchase_id=pid,
                    code=f"MT-CONC-{idx}",
                    serial_number=f"SN-CONC-{idx}",
                ),
                admin_id=admin_id,
            )
            return "ok"
        except InvalidTransitionError:
            session.rollback()
            return "full"
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(_register_concurrent, (1, 2)))
    assert outcomes == ["full", "ok"]

    # Lowering purchase quantity below registered_count (2) is refused with 409 INVALID_TRANSITION.
    lower = client.patch(
        f"/api/v1/purchases/{pid}",
        data={"version": "1", "quantity": "1"},
        headers=ORIGIN_HEADERS,
    )
    assert lower.status_code == 409
    assert lower.json()["error"]["code"] == "INVALID_TRANSITION"

    # Verify purchase list reports registered_count == 2.
    plist = client.get("/api/v1/purchases").json()
    assert plist["items"][0]["registered_count"] == 2
    assert PostgresAdminRepository(db_session).get_admin_by_id(admin_id) is not None


def test_device_lifecycle_fault_repair_archive_restore_installed_guard_and_diffs(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fault/repair, archive/restore, uniqueness vs archived, installed guard, and version diffs."""
    _login_admin(client, monkeypatch)
    today = cairo_today()

    p = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": (today - timedelta(days=10)).isoformat(),
            "model": "MT-Z9",
            "quantity": "3",
            "bought_by": "Omar",
            "received_by": "Ali",
        },
        headers=ORIGIN_HEADERS,
    ).json()
    pid = p["id"]

    d1 = client.post(
        "/api/v1/devices",
        json={"purchase_id": pid, "code": "MT-100", "serial_number": "SN-100"},
        headers=ORIGIN_HEADERS,
    ).json()
    d1_id = d1["id"]

    # Mark fault -> moves to Fault devices, increments version (1 -> 2).
    fault_date = (today - timedelta(days=2)).isoformat()
    f_resp = client.post(
        f"/api/v1/devices/{d1_id}/mark-fault",
        json={"fault_on": fault_date, "fault_note": "Sensor drifted"},
        headers=ORIGIN_HEADERS,
    )
    assert f_resp.status_code == 200
    assert f_resp.json()["status"] == "fault"
    assert f_resp.json()["version"] == 2

    # Stale version (1) after status transition returns 409 EDIT_CONFLICT.
    stale_edit = client.patch(
        f"/api/v1/devices/{d1_id}",
        json={"code": "MT-100-NEW", "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert stale_edit.status_code == 409
    assert stale_edit.json()["error"]["code"] == "EDIT_CONFLICT"

    # Moving purchase date after device's fault_on is refused with 422 VALIDATION_FAILED.
    bad_pdate = client.patch(
        f"/api/v1/purchases/{pid}",
        data={"version": "1", "purchased_on": today.isoformat()},
        headers=ORIGIN_HEADERS,
    )
    assert bad_pdate.status_code == 422
    assert bad_pdate.json()["error"]["code"] == "VALIDATION_FAILED"

    # Fault tab shows d1; Mark repaired returns it to in_stock and clears fault_on/fault_note.
    fault_list = client.get("/api/v1/devices?status=fault").json()
    assert [item["id"] for item in fault_list["items"]] == [d1_id]

    rep = client.post(f"/api/v1/devices/{d1_id}/mark-repaired", headers=ORIGIN_HEADERS)
    assert rep.status_code == 200
    assert rep.json()["status"] == "in_stock"
    assert rep.json()["fault_on"] is None
    assert rep.json()["fault_note"] is None

    # Mark fault again then archive -> clears fault_on/fault_note and hides from default list.
    assert (
        client.post(
            f"/api/v1/devices/{d1_id}/mark-fault",
            json={"fault_on": fault_date, "fault_note": "Dead battery"},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    arch = client.delete(f"/api/v1/devices/{d1_id}", headers=ORIGIN_HEADERS)
    assert arch.status_code == 200
    assert arch.json()["status"] == "archived"
    assert arch.json()["fault_on"] is None
    assert arch.json()["fault_note"] is None
    assert client.get("/api/v1/devices").json()["total"] == 0
    assert client.get("/api/v1/devices?show_archived=true").json()["total"] == 1

    # Duplicate code or serial even against archived device -> 409 ALREADY_EXISTS.
    dup_code = client.post(
        "/api/v1/devices",
        json={"purchase_id": pid, "code": "MT-100", "serial_number": "SN-999"},
        headers=ORIGIN_HEADERS,
    )
    assert dup_code.status_code == 409
    assert dup_code.json()["error"]["code"] == "ALREADY_EXISTS"
    assert dup_code.json()["error"]["details"] == {"field": "code"}

    dup_sn = client.post(
        "/api/v1/devices",
        json={"purchase_id": pid, "code": "MT-999", "serial_number": "SN-100"},
        headers=ORIGIN_HEADERS,
    )
    assert dup_sn.status_code == 409
    assert dup_sn.json()["error"]["details"] == {"field": "serial_number"}

    # Restore puts device back in_stock; edit with current version logs only changed field.
    restored = client.post(f"/api/v1/devices/{d1_id}/restore", headers=ORIGIN_HEADERS).json()
    assert restored["status"] == "in_stock"
    ver = restored["version"]

    edited = client.patch(
        f"/api/v1/devices/{d1_id}",
        json={"code": "MT-100-R", "serial_number": "SN-100", "version": ver},
        headers=ORIGIN_HEADERS,
    )
    assert edited.status_code == 200
    dev_updates = [
        r
        for r in PostgresActivityRepository(db_session).iter_entries_ordered()
        if r.action == "device.updated"
    ]
    assert len(dev_updates) == 1
    assert dev_updates[0].details["changes"] == {"code": {"old": "MT-100", "new": "MT-100-R"}}

    # Archiving an installed device returns 409 DEVICE_INSTALLED.
    db_session.execute(
        text("UPDATE devices SET status = 'installed' WHERE id = :id"), {"id": d1_id}
    )
    db_session.commit()
    arch_inst = client.delete(f"/api/v1/devices/{d1_id}", headers=ORIGIN_HEADERS)
    assert arch_inst.status_code == 409
    assert arch_inst.json()["error"]["code"] == "DEVICE_INSTALLED"

    assert ServiceContainer.postgres(db_session).activity.verify_log_chain().ok is True


def test_shared_purchase_fixtures() -> None:
    """Shared purchase validation fixtures match PurchaseCreate (T006, tdrs/T007)."""
    data = json.loads(SHARED_PURCHASES_FIXTURE.read_text(encoding="utf-8"))
    assert len(data["valid"]) >= 4
    assert len(data["invalid"]) >= 8

    def _coerce(raw: dict[str, str]) -> dict[str, object]:
        return {
            "purchased_on": raw["purchased_on"],
            "model": raw["model"],
            "quantity": raw["quantity"],
            "bought_by": raw["bought_by"],
            "received_by": raw["received_by"],
            "supplier": raw["supplier"] or None,
            "total_cost": raw["total_cost"] or None,
        }

    for case in data["valid"]:
        parsed = PurchaseCreate.model_validate(_coerce(case["input"]))
        assert parsed.quantity >= 1, case["note"]

    for case in data["invalid"]:
        with pytest.raises(ValidationError, match="."):
            PurchaseCreate.model_validate(_coerce(case["input"]))
