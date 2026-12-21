"""Real-PostgreSQL tests for T005: company trucks, Egyptian plates, archive/restore, and cleanup."""

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import cli
from app.repositories.postgres import PostgresActivityRepository
from app.schemas.plate import normalize_plate, validate_egyptian_plate
from app.services.container import ServiceContainer
from app.services.truck_service import TruckService

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}
SHARED_PLATES_FIXTURE = Path(__file__).resolve().parents[3] / "shared" / "fixtures" / "plates.json"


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


def test_shared_plate_fixture_cases() -> None:
    """Shared JSON plate fixtures pass normalisation and strict allowlist validation (tdrs/T007)."""
    payload = json.loads(SHARED_PLATES_FIXTURE.read_text(encoding="utf-8"))
    assert len(payload["valid"]) >= 8
    assert len(payload["invalid"]) >= 12

    for case in payload["valid"]:
        assert normalize_plate(case["input"]) == case["expected"], case["note"]
        assert validate_egyptian_plate(case["input"]) == case["expected"], case["note"]

    for case in payload["invalid"]:
        # normalize_plate never throws (safe for partial search)
        assert isinstance(normalize_plate(case["input"]), str), case["note"]
        with pytest.raises(ValueError):
            validate_egyptian_plate(case["input"])


def test_truck_create_isolation_search_uniqueness_and_company_counts(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Create, company isolation, plate search, cross-company uniqueness, and trucks_count."""
    # Unauthenticated request is rejected
    unauth = client.get("/api/v1/companies/1/trucks")
    assert unauth.status_code == 401
    assert unauth.json()["error"]["code"] == "UNAUTHENTICATED"

    _login_admin(client, monkeypatch)
    company_a = _create_company(client, name="Alpha Cold")
    company_b = _create_company(client, name="Beta Cold")

    # Unknown company returns 404
    missing = client.get("/api/v1/companies/999999/trucks")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"

    # Valid Arabic-Indic plate with spaces normalises on save
    created_resp = client.post(
        f"/api/v1/companies/{company_a}/trucks",
        json={
            "plate": "ط ٣٤٥",
            "model": "Volvo FH16 50%_Special",
            "note": "Refrigerated box",
        },
        headers=ORIGIN_HEADERS,
    )
    assert created_resp.status_code == 201
    truck_a = created_resp.json()
    assert truck_a["company_id"] == company_a
    assert truck_a["plate"] == "ط345"
    assert truck_a["model"] == "Volvo FH16 50%_Special"
    assert truck_a["note"] == "Refrigerated box"
    assert truck_a["archived_at"] is None
    assert truck_a["version"] == 1

    # Add second truck in Company A to verify ordering and counts
    second_resp = client.post(
        f"/api/v1/companies/{company_a}/trucks",
        json={"plate": "أ ب ١٢", "model": "Mercedes Actros", "note": None},
        headers=ORIGIN_HEADERS,
    )
    assert second_resp.status_code == 201
    assert second_resp.json()["plate"] == "اب12"

    # Company isolation: Company A sees 2 trucks, Company B sees 0
    list_a = client.get(f"/api/v1/companies/{company_a}/trucks")
    assert list_a.status_code == 200
    assert list_a.json()["total"] == 2
    assert [row["plate"] for row in list_a.json()["items"]] == ["اب12", "ط345"]

    list_b = client.get(f"/api/v1/companies/{company_b}/trucks")
    assert list_b.status_code == 200
    assert list_b.json()["total"] == 0

    # Companies directory returns real active trucks_count (P003 rule 2)
    companies_resp = client.get("/api/v1/companies")
    assert companies_resp.status_code == 200
    counts_by_id = {row["id"]: row["trucks_count"] for row in companies_resp.json()["items"]}
    assert counts_by_id[company_a] == 2
    assert counts_by_id[company_b] == 0

    # Search matches normalised Arabic-Indic plate, partial plate, model, note, and escapes %/_
    for query in ("ط ٣٤٥", "ط ٣", "ط34", "Volvo", "Refrigerated", "50%_Special"):
        found = client.get(f"/api/v1/companies/{company_a}/trucks", params={"search": query})
        assert found.status_code == 200
        assert [row["plate"] for row in found.json()["items"]] == ["ط345"], query

    wildcard_miss = client.get(f"/api/v1/companies/{company_a}/trucks", params={"search": "50%X"})
    assert wildcard_miss.status_code == 200
    assert wildcard_miss.json()["total"] == 0

    # Cross-company active plate uniqueness (same normalised plate, different formatting)
    dup_b = client.post(
        f"/api/v1/companies/{company_b}/trucks",
        json={"plate": "  ط   3 4 5 "},
        headers=ORIGIN_HEADERS,
    )
    assert dup_b.status_code == 409
    assert dup_b.json()["error"]["code"] == "ALREADY_EXISTS"
    assert dup_b.json()["error"]["details"] == {"field": "plate"}

    # Invalid plates & field length limits return 422
    for bad_payload in (
        {"plate": ""},
        {"plate": "طَ 345"},
        {"plate": "ABC 123"},
        {"plate": "س ص ع ق 123"},
        {"plate": "ط 12345"},
        {"plate": "س 12", "model": "x" * 101},
        {"plate": "س 12", "note": "n" * 501},
    ):
        bad_resp = client.post(
            f"/api/v1/companies/{company_a}/trucks",
            json=bad_payload,
            headers=ORIGIN_HEADERS,
        )
        assert bad_resp.status_code == 422, bad_payload
        assert bad_resp.json()["error"]["code"] == "VALIDATION_FAILED"


def test_truck_patch_optimistic_locking_diffs_and_archived_guard(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PATCH updates fields, logs diffs, checks version lock, scope, and archived guard."""
    _login_admin(client, monkeypatch)
    company_a = _create_company(client, name="Delta Fleet")
    company_b = _create_company(client, name="Epsilon Fleet")

    truck_1 = client.post(
        f"/api/v1/companies/{company_a}/trucks",
        json={"plate": "س ص ١٢٣", "model": "Isuzu NQR", "note": "Initial"},
        headers=ORIGIN_HEADERS,
    ).json()
    truck_2 = client.post(
        f"/api/v1/companies/{company_b}/trucks",
        json={"plate": "ق ٩٩", "model": "MAN TGX"},
        headers=ORIGIN_HEADERS,
    ).json()

    # Cross-company PATCH returns 404
    cross = client.patch(
        f"/api/v1/companies/{company_b}/trucks/{truck_1['id']}",
        json={"version": 1, "model": "Hijack"},
        headers=ORIGIN_HEADERS,
    )
    assert cross.status_code == 404
    assert cross.json()["error"]["code"] == "NOT_FOUND"

    # Explicit null plate is rejected with 422
    null_plate = client.patch(
        f"/api/v1/companies/{company_a}/trucks/{truck_1['id']}",
        json={"version": 1, "plate": None},
        headers=ORIGIN_HEADERS,
    )
    assert null_plate.status_code == 422

    # Updating to another active truck's plate returns 409 ALREADY_EXISTS
    collide = client.patch(
        f"/api/v1/companies/{company_a}/trucks/{truck_1['id']}",
        json={"version": 1, "plate": truck_2["plate"]},
        headers=ORIGIN_HEADERS,
    )
    assert collide.status_code == 409
    assert collide.json()["error"]["code"] == "ALREADY_EXISTS"

    # Valid edit bumps version, clears optional note with null, and logs only changed fields
    updated_resp = client.patch(
        f"/api/v1/companies/{company_a}/trucks/{truck_1['id']}",
        json={"version": 1, "model": "Isuzu NPR", "note": None},
        headers=ORIGIN_HEADERS,
    )
    assert updated_resp.status_code == 200
    updated = updated_resp.json()
    assert updated["version"] == 2
    assert updated["plate"] == "سص123"
    assert updated["model"] == "Isuzu NPR"
    assert updated["note"] is None

    # Stale version returns 409 EDIT_CONFLICT
    stale = client.patch(
        f"/api/v1/companies/{company_a}/trucks/{truck_1['id']}",
        json={"version": 1, "model": "Stale Edit"},
        headers=ORIGIN_HEADERS,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "EDIT_CONFLICT"

    # Activity log captured exact changed-only diff with company_id
    entries = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    update_entries = [entry for entry in entries if entry.action == "truck.updated"]
    assert len(update_entries) == 1
    assert update_entries[0].company_id == company_a
    assert update_entries[0].record_id == str(truck_1["id"])
    assert update_entries[0].details == {
        "changes": {
            "model": {"old": "Isuzu NQR", "new": "Isuzu NPR"},
            "note": {"old": "Initial", "new": None},
        }
    }

    # Archiving prevents subsequent PATCH with 409 INVALID_TRANSITION
    arch = client.delete(
        f"/api/v1/companies/{company_a}/trucks/{truck_1['id']}",
        headers=ORIGIN_HEADERS,
    )
    assert arch.status_code == 200
    assert arch.json()["version"] == 3
    assert arch.json()["archived_at"] is not None

    patch_archived = client.patch(
        f"/api/v1/companies/{company_a}/trucks/{truck_1['id']}",
        json={"version": 3, "model": "Blocked"},
        headers=ORIGIN_HEADERS,
    )
    assert patch_archived.status_code == 409
    assert patch_archived.json()["error"]["code"] == "INVALID_TRANSITION"


def test_truck_archive_restore_plate_collision_and_guard_hooks(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Archive hides truck, show_archived reveals it, guard hooks fire, restore checks plate."""
    _login_admin(client, monkeypatch)
    company_a = _create_company(client, name="Gamma Logistics")
    company_b = _create_company(client, name="Zeta Logistics")

    truck = client.post(
        f"/api/v1/companies/{company_a}/trucks",
        json={"plate": "ن ه ٧٧٧", "model": "Scania R450"},
        headers=ORIGIN_HEADERS,
    ).json()

    # Guard hook: installed device refuses archive with 409 DEVICE_INSTALLED
    monkeypatch.setattr(TruckService, "_has_active_device_installation", lambda _self, _tid: True)
    dev_blocked = client.delete(
        f"/api/v1/companies/{company_a}/trucks/{truck['id']}",
        headers=ORIGIN_HEADERS,
    )
    assert dev_blocked.status_code == 409
    assert dev_blocked.json()["error"]["code"] == "DEVICE_INSTALLED"
    monkeypatch.setattr(TruckService, "_has_active_device_installation", lambda _self, _tid: False)

    # Guard hook: active shipment requires confirm=true (409 CONFIRM_REQUIRED)
    from app.schemas.shipment_schemas import OpenShipmentSummary

    monkeypatch.setattr(
        TruckService,
        "_find_open_shipment_for_truck",
        lambda _self, _tid: OpenShipmentSummary(id=42, code="S-142", status="planned"),
    )
    need_confirm = client.delete(
        f"/api/v1/companies/{company_a}/trucks/{truck['id']}",
        headers=ORIGIN_HEADERS,
    )
    assert need_confirm.status_code == 409
    assert need_confirm.json()["error"]["code"] == "CONFIRM_REQUIRED"
    assert need_confirm.json()["error"]["details"] == {
        "shipment_id": 42,
        "shipment_code": "S-142",
        "shipment_status": "planned",
    }

    # With confirm=true, archive succeeds
    confirmed = client.delete(
        f"/api/v1/companies/{company_a}/trucks/{truck['id']}",
        params={"confirm": "true"},
        headers=ORIGIN_HEADERS,
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["archived_at"] is not None
    monkeypatch.setattr(TruckService, "_find_open_shipment_for_truck", lambda _self, _tid: None)

    # Archiving an already-archived truck returns 409 INVALID_TRANSITION
    double_arch = client.delete(
        f"/api/v1/companies/{company_a}/trucks/{truck['id']}",
        headers=ORIGIN_HEADERS,
    )
    assert double_arch.status_code == 409
    assert double_arch.json()["error"]["code"] == "INVALID_TRANSITION"

    # Hidden from default list and company trucks_count drops to 0; visible with show_archived=true
    assert client.get(f"/api/v1/companies/{company_a}/trucks").json()["total"] == 0
    with_arch = client.get(
        f"/api/v1/companies/{company_a}/trucks", params={"show_archived": "true"}
    )
    assert with_arch.status_code == 200
    assert with_arch.json()["total"] == 1
    assert with_arch.json()["items"][0]["id"] == truck["id"]

    companies_list = client.get("/api/v1/companies").json()["items"]
    counts = {row["id"]: row["trucks_count"] for row in companies_list}
    assert counts[company_a] == 0

    # Restore succeeds when plate is free; restoring an active truck returns 409 INVALID_TRANSITION
    restored = client.post(
        f"/api/v1/companies/{company_a}/trucks/{truck['id']}/restore",
        headers=ORIGIN_HEADERS,
    )
    assert restored.status_code == 200
    assert restored.json()["archived_at"] is None
    assert restored.json()["version"] == 3

    double_restore = client.post(
        f"/api/v1/companies/{company_a}/trucks/{truck['id']}/restore",
        headers=ORIGIN_HEADERS,
    )
    assert double_restore.status_code == 409
    assert double_restore.json()["error"]["code"] == "INVALID_TRANSITION"

    # Archive again, reuse plate in Company B, then Restore fails with 409 ALREADY_EXISTS
    assert (
        client.delete(
            f"/api/v1/companies/{company_a}/trucks/{truck['id']}",
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    reused = client.post(
        f"/api/v1/companies/{company_b}/trucks",
        json={"plate": "نة 777"},
        headers=ORIGIN_HEADERS,
    )
    assert reused.status_code == 201
    assert reused.json()["plate"] == "نه777"

    restore_blocked = client.post(
        f"/api/v1/companies/{company_a}/trucks/{truck['id']}/restore",
        headers=ORIGIN_HEADERS,
    )
    assert restore_blocked.status_code == 409
    assert restore_blocked.json()["error"]["code"] == "ALREADY_EXISTS"
    assert restore_blocked.json()["error"]["details"] == {"field": "plate"}


def test_truck_90_day_cleanup_cli_removes_old_archived_and_preserves_chain(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI clean-up hard-deletes trucks archived > 90 days ago and logs truck.removed_for_good."""
    _login_admin(client, monkeypatch)
    company_id = _create_company(client, name="Cleanup Corp")

    old_truck = client.post(
        f"/api/v1/companies/{company_id}/trucks",
        json={"plate": "م ١٠٠"},
        headers=ORIGIN_HEADERS,
    ).json()
    recent_truck = client.post(
        f"/api/v1/companies/{company_id}/trucks",
        json={"plate": "م ٢٠٠"},
        headers=ORIGIN_HEADERS,
    ).json()

    assert (
        client.delete(
            f"/api/v1/companies/{company_id}/trucks/{old_truck['id']}",
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/v1/companies/{company_id}/trucks/{recent_truck['id']}",
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )

    # Backdate old_truck.archived_at to 91 days ago; keep recent_truck at 10 days ago
    now = datetime.now(UTC)
    db_session.execute(
        text("UPDATE trucks SET archived_at = :ts WHERE id = :id"),
        {"ts": now - timedelta(days=91), "id": old_truck["id"]},
    )
    db_session.execute(
        text("UPDATE trucks SET archived_at = :ts WHERE id = :id"),
        {"ts": now - timedelta(days=10), "id": recent_truck["id"]},
    )
    db_session.commit()

    # Run CLI clean-up as maatora_app
    assert cli.main(["clean-up"]) == 0

    # Only recent_truck remains under show_archived=true
    remaining = client.get(
        f"/api/v1/companies/{company_id}/trucks", params={"show_archived": "true"}
    ).json()
    assert remaining["total"] == 1
    assert remaining["items"][0]["id"] == recent_truck["id"]

    # truck.removed_for_good logged with admin_id = NULL and company_id set; hash chain valid
    db_session.expire_all()
    entries = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    removed_entries = [entry for entry in entries if entry.action == "truck.removed_for_good"]
    assert len(removed_entries) == 1
    assert removed_entries[0].admin_id is None
    assert removed_entries[0].company_id == company_id
    assert removed_entries[0].record_id == str(old_truck["id"])
    assert removed_entries[0].details == {"plate": "م100"}

    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True
    assert chain.row_count == len(entries)
