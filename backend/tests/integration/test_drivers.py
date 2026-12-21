"""Real-PostgreSQL tests for T011: company drivers, E.164 phones, archive/restore, and cleanup."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import cli
from app.repositories.postgres import PostgresActivityRepository
from app.services.container import ServiceContainer
from app.services.driver_service import DriverService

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
            "contract_signed_on": "2026-12-01",
            "contract_starts_on": "2026-12-10",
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


def test_driver_create_e164_isolation_search_order_and_company_counts(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Create EG/international phones, per-company uniqueness, A-Z sort, search, drivers_count."""
    assert client.get("/api/v1/companies/1/drivers").status_code == 401

    _login_admin(client, monkeypatch)
    company_a = _create_company(client, name="Alpha Drivers")
    company_b = _create_company(client, name="Beta Drivers")

    assert client.get("/api/v1/companies/999999/drivers").status_code == 404

    # Egyptian local format defaults to +20; Saudi +966 preserves its country code
    d_egy = client.post(
        f"/api/v1/companies/{company_a}/drivers",
        json={"full_name": "Youssef Adel", "phone": "0100 123 4567"},
        headers=ORIGIN_HEADERS,
    )
    assert d_egy.status_code == 201
    assert d_egy.json()["phone"] == "+201001234567"

    d_ksa = client.post(
        f"/api/v1/companies/{company_a}/drivers",
        json={"full_name": "Ahmed Samir", "phone": "+966 50 123 4567"},
        headers=ORIGIN_HEADERS,
    )
    assert d_ksa.status_code == 201
    assert d_ksa.json()["phone"] == "+966501234567"

    # Same phone in Company A is refused (409 ALREADY_EXISTS); same phone in Company B is allowed
    dup_a = client.post(
        f"/api/v1/companies/{company_a}/drivers",
        json={"full_name": "Duplicate Person", "phone": "+201001234567"},
        headers=ORIGIN_HEADERS,
    )
    assert dup_a.status_code == 409
    assert dup_a.json()["error"]["code"] == "ALREADY_EXISTS"
    assert dup_a.json()["error"]["details"] == {"field": "phone"}

    same_in_b = client.post(
        f"/api/v1/companies/{company_b}/drivers",
        json={"full_name": "Youssef Adel", "phone": "0100 123 4567"},
        headers=ORIGIN_HEADERS,
    )
    assert same_in_b.status_code == 201
    assert same_in_b.json()["company_id"] == company_b

    # Ordered A-Z by lower(full_name) and strictly isolated per company
    list_a = client.get(f"/api/v1/companies/{company_a}/drivers").json()
    assert list_a["total"] == 2
    assert [row["full_name"] for row in list_a["items"]] == ["Ahmed Samir", "Youssef Adel"]

    # Companies directory returns real active drivers_count
    counts = {
        row["id"]: row["drivers_count"] for row in client.get("/api/v1/companies").json()["items"]
    }
    assert counts[company_a] == 2
    assert counts[company_b] == 1

    # Search by name and by phone with/without spaces, 0, or +20
    for q, expected_name in (
        ("Ahmed", "Ahmed Samir"),
        ("100 123", "Youssef Adel"),
        ("0100123", "Youssef Adel"),
        ("+20100", "Youssef Adel"),
        ("+966 50", "Ahmed Samir"),
    ):
        found = client.get(f"/api/v1/companies/{company_a}/drivers", params={"search": q}).json()
        assert [row["full_name"] for row in found["items"]] == [expected_name], q

    # Validation limits: 1-letter name, >60-char name, missing/invalid phone -> 422
    for bad in (
        {"full_name": "A", "phone": "01001234567"},
        {"full_name": "x" * 61, "phone": "01001234567"},
        {"full_name": "Valid Name", "phone": ""},
        {"full_name": "Valid Name", "phone": "not-a-phone"},
    ):
        resp = client.post(
            f"/api/v1/companies/{company_a}/drivers", json=bad, headers=ORIGIN_HEADERS
        )
        assert resp.status_code == 422, bad


def test_driver_patch_archive_restore_confirm_hook_and_90_day_cleanup(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PATCH diffs/version lock, archive confirm hook, restore collision, and 90-day CLI purge."""
    _login_admin(client, monkeypatch)
    company_a = _create_company(client, name="Driver Lifecycle Co")
    company_b = _create_company(client, name="Other Co")

    drv = client.post(
        f"/api/v1/companies/{company_a}/drivers",
        json={"full_name": "Khaled Mansour", "phone": "01005551111"},
        headers=ORIGIN_HEADERS,
    ).json()
    recent_drv = client.post(
        f"/api/v1/companies/{company_a}/drivers",
        json={"full_name": "Tamer Hosny", "phone": "01005552222"},
        headers=ORIGIN_HEADERS,
    ).json()

    # Cross-company PATCH -> 404; explicit null -> 422
    assert (
        client.patch(
            f"/api/v1/companies/{company_b}/drivers/{drv['id']}",
            json={"version": 1, "full_name": "Hijack"},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/companies/{company_a}/drivers/{drv['id']}",
            json={"version": 1, "phone": None},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 422
    )

    # Valid edit bumps version and logs changed-only diff; stale version -> 409 EDIT_CONFLICT
    edited = client.patch(
        f"/api/v1/companies/{company_a}/drivers/{drv['id']}",
        json={"version": 1, "full_name": "Khaled M. Mansour"},
        headers=ORIGIN_HEADERS,
    )
    assert edited.status_code == 200
    assert edited.json()["version"] == 2

    stale = client.patch(
        f"/api/v1/companies/{company_a}/drivers/{drv['id']}",
        json={"version": 1, "full_name": "Stale"},
        headers=ORIGIN_HEADERS,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "EDIT_CONFLICT"

    entries = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    upd = [e for e in entries if e.action == "driver.updated"]
    assert len(upd) == 1
    assert upd[0].company_id == company_a
    assert upd[0].details == {
        "changes": {"full_name": {"old": "Khaled Mansour", "new": "Khaled M. Mansour"}}
    }

    # Guard hook: busy driver requires confirm=true (409 CONFIRM_REQUIRED)
    from app.schemas.shipment_schemas import OpenShipmentSummary

    monkeypatch.setattr(
        DriverService,
        "_find_open_shipment_for_driver",
        lambda _self, _did: OpenShipmentSummary(id=77, code="S-177", status="in_progress"),
    )
    need_confirm = client.delete(
        f"/api/v1/companies/{company_a}/drivers/{drv['id']}", headers=ORIGIN_HEADERS
    )
    assert need_confirm.status_code == 409
    assert need_confirm.json()["error"]["code"] == "CONFIRM_REQUIRED"
    assert need_confirm.json()["error"]["details"] == {
        "shipment_id": 77,
        "shipment_code": "S-177",
        "shipment_status": "in_progress",
    }

    archived = client.delete(
        f"/api/v1/companies/{company_a}/drivers/{drv['id']}",
        params={"confirm": "true"},
        headers=ORIGIN_HEADERS,
    )
    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None
    monkeypatch.setattr(DriverService, "_find_open_shipment_for_driver", lambda _self, _did: None)

    # Archived driver cannot be edited or archived again
    assert (
        client.patch(
            f"/api/v1/companies/{company_a}/drivers/{drv['id']}",
            json={"version": 3, "full_name": "Blocked"},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"/api/v1/companies/{company_a}/drivers/{drv['id']}", headers=ORIGIN_HEADERS
        ).status_code
        == 409
    )

    # Hidden from default list; shown with show_archived=true
    assert client.get(f"/api/v1/companies/{company_a}/drivers").json()["total"] == 1
    assert (
        client.get(
            f"/api/v1/companies/{company_a}/drivers", params={"show_archived": "true"}
        ).json()["total"]
        == 2
    )

    # Reuse archived driver's phone on a new active driver -> Restore fails with 409 ALREADY_EXISTS
    replacement = client.post(
        f"/api/v1/companies/{company_a}/drivers",
        json={"full_name": "New Driver", "phone": "01005551111"},
        headers=ORIGIN_HEADERS,
    )
    assert replacement.status_code == 201
    blocked_restore = client.post(
        f"/api/v1/companies/{company_a}/drivers/{drv['id']}/restore",
        headers=ORIGIN_HEADERS,
    )
    assert blocked_restore.status_code == 409
    assert blocked_restore.json()["error"]["code"] == "ALREADY_EXISTS"

    # Archive recent_drv, backdate drv > 90 days & recent_drv 10 days -> CLI purges drv only
    assert (
        client.delete(
            f"/api/v1/companies/{company_a}/drivers/{recent_drv['id']}",
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    now = datetime.now(UTC)
    db_session.execute(
        text("UPDATE drivers SET archived_at = :ts WHERE id = :id"),
        {"ts": now - timedelta(days=91), "id": drv["id"]},
    )
    db_session.execute(
        text("UPDATE drivers SET archived_at = :ts WHERE id = :id"),
        {"ts": now - timedelta(days=10), "id": recent_drv["id"]},
    )
    db_session.commit()

    assert cli.main(["clean-up"]) == 0

    all_after = client.get(
        f"/api/v1/companies/{company_a}/drivers", params={"show_archived": "true"}
    ).json()
    remaining_ids = {row["id"] for row in all_after["items"]}
    assert drv["id"] not in remaining_ids
    assert recent_drv["id"] in remaining_ids

    db_session.expire_all()
    all_entries = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    purged = [e for e in all_entries if e.action == "driver.removed_for_good"]
    assert len(purged) == 1
    assert purged[0].admin_id is None
    assert purged[0].company_id == company_a
    assert purged[0].record_id == str(drv["id"])

    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True
    assert chain.row_count == len(all_entries)
