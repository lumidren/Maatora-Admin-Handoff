"""Real-PostgreSQL tests for T007: installations, auto-subscriptions, alerts, and concurrency."""

import io
import threading
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.core.database import get_session_factory
from app.core.errors import DeviceInstalledError, InvalidTransitionError
from app.repositories.postgres import PostgresActivityRepository
from app.schemas.installation_schemas import DeviceInstallRequest
from app.schemas.stock_schemas import cairo_today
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


def _create_purchase_and_device(
    client: TestClient,
    *,
    purchased_on: date,
    code: str,
    serial: str,
    quantity: int = 5,
) -> tuple[int, int]:
    purchase_resp = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": purchased_on.isoformat(),
            "model": "Teltonika FMB920",
            "quantity": str(quantity),
            "bought_by": "Omar",
            "received_by": "Mustafa",
        },
        headers=ORIGIN_HEADERS,
    )
    assert purchase_resp.status_code == 201
    purchase_id = int(purchase_resp.json()["id"])

    device_resp = client.post(
        "/api/v1/devices",
        json={"purchase_id": purchase_id, "code": code, "serial_number": serial},
        headers=ORIGIN_HEADERS,
    )
    assert device_resp.status_code == 201
    return purchase_id, int(device_resp.json()["id"])


def test_install_remove_reinstall_subscriptions_stock_view_and_stale_company_guard(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Install -> stock/subscriptions/counts -> uniqueness -> remove -> stale company_id guard."""
    _login_admin(client, monkeypatch)
    today = cairo_today()
    purchased_on = today - timedelta(days=10)
    install_1_on = today - timedelta(days=6)
    remove_1_on = today - timedelta(days=4)
    install_2_on = today - timedelta(days=2)

    company_a = _create_company(client, name="Alpha Cold")
    company_b = _create_company(client, name="Beta Cold")
    truck_a1 = _create_truck(client, company_id=company_a, plate="ط ١٠٠")
    truck_a2 = _create_truck(client, company_id=company_a, plate="ط ٢٠٠")
    truck_b1 = _create_truck(client, company_id=company_b, plate="س ١٠٠")
    _, dev_1 = _create_purchase_and_device(
        client, purchased_on=purchased_on, code="MT-0042", serial="SN-0042"
    )
    _, dev_2 = _create_purchase_and_device(
        client, purchased_on=purchased_on, code="MT-0043", serial="SN-0043"
    )

    # Wrong company_id returns 404
    wrong_co = client.post(
        f"/api/v1/devices/{dev_1}/install",
        json={
            "truck_id": truck_a1,
            "company_id": company_b,
            "installer_name": "Ali",
            "installer_phone": "01001234567",
            "installed_on": install_1_on.isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert wrong_co.status_code == 404

    # Install MT-0042 into Truck A1
    inst_1_resp = client.post(
        f"/api/v1/devices/{dev_1}/install",
        json={
            "truck_id": truck_a1,
            "company_id": company_a,
            "installer_name": "Ali Technician",
            "installer_phone": "01001234567",
            "installed_on": install_1_on.isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert inst_1_resp.status_code == 201
    inst_1 = inst_1_resp.json()
    assert inst_1["device_code"] == "MT-0042"
    assert inst_1["truck_plate"] == "ط100"
    assert inst_1["installer_phone"] == "+201001234567"
    assert inst_1["device_status"] == "installed"
    assert inst_1["removed_on"] is None

    # Device stock shows Installed + Company A + truck plate; total stock count unchanged (2)
    stock_resp = client.get("/api/v1/devices").json()
    assert stock_resp["total"] == 2
    by_code = {row["code"]: row for row in stock_resp["items"]}
    assert by_code["MT-0042"]["status"] == "installed"
    assert by_code["MT-0042"]["company_id"] == company_a
    assert by_code["MT-0042"]["company_name"] == "Alpha Cold"
    assert by_code["MT-0042"]["truck_id"] == truck_a1
    assert by_code["MT-0042"]["truck_plate"] == "ط100"

    # Companies directory shows real devices_count == 1 for Company A, 0 for Company B
    companies = {row["id"]: row for row in client.get("/api/v1/companies").json()["items"]}
    assert companies[company_a]["devices_count"] == 1
    assert companies[company_b]["devices_count"] == 0

    # Auto-created active monthly subscription appears under Company A
    subs = client.get(f"/api/v1/companies/{company_a}/subscriptions").json()
    assert subs["total"] == 1
    assert subs["items"][0]["device_code"] == "MT-0042"
    assert subs["items"][0]["starts_on"] == install_1_on.isoformat()
    assert subs["items"][0]["ends_on"] is None
    assert subs["items"][0]["currency"] == "EGP"

    # Cannot install MT-0042 into a second truck while installed
    dup_dev = client.post(
        f"/api/v1/devices/{dev_1}/install",
        json={
            "truck_id": truck_a2,
            "installer_name": "Ali",
            "installer_phone": "01001234567",
            "installed_on": install_1_on.isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert dup_dev.status_code == 409
    assert dup_dev.json()["error"]["code"] == "DEVICE_INSTALLED"

    # Cannot install a second device into the same truck
    dup_truck = client.post(
        f"/api/v1/devices/{dev_2}/install",
        json={
            "truck_id": truck_a1,
            "installer_name": "Ali",
            "installer_phone": "01001234567",
            "installed_on": install_1_on.isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert dup_truck.status_code == 409
    assert dup_truck.json()["error"]["code"] == "DEVICE_INSTALLED"

    # Remove MT-0042 -> ends subscription, returns device to in_stock
    rem_resp = client.post(
        f"/api/v1/devices/{dev_1}/remove",
        json={
            "company_id": company_a,
            "removed_by_name": "Sami",
            "removed_by_phone": "01009998877",
            "removed_on": remove_1_on.isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert rem_resp.status_code == 200
    assert rem_resp.json()["end_reason"] == "removed"
    assert rem_resp.json()["removed_on"] == remove_1_on.isoformat()
    assert rem_resp.json()["device_status"] == "in_stock"

    subs_after = client.get(f"/api/v1/companies/{company_a}/subscriptions").json()
    assert subs_after["items"][0]["ends_on"] == remove_1_on.isoformat()

    dev_after = client.get(f"/api/v1/devices/{dev_1}").json()
    assert dev_after["status"] == "in_stock"
    assert dev_after["company_id"] is None
    assert dev_after["truck_id"] is None

    # Install MT-0042 into Company B; stale company_id=A on /remove returns 409 EDIT_CONFLICT
    inst_b = client.post(
        f"/api/v1/devices/{dev_1}/install",
        json={
            "truck_id": truck_b1,
            "company_id": company_b,
            "installer_name": "Tarek",
            "installer_phone": "01112223344",
            "installed_on": install_2_on.isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert inst_b.status_code == 201

    stale_remove = client.post(
        f"/api/v1/devices/{dev_1}/remove",
        json={
            "company_id": company_a,
            "removed_by_name": "Sami",
            "removed_by_phone": "01009998877",
            "removed_on": today.isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert stale_remove.status_code == 409
    assert stale_remove.json()["error"]["code"] == "EDIT_CONFLICT"

    # Remove from Company B and reinstall in Company A -> Company A shows both history rows
    assert (
        client.post(
            f"/api/v1/devices/{dev_1}/remove",
            json={
                "company_id": company_b,
                "removed_by_name": "Tarek",
                "removed_by_phone": "01112223344",
                "removed_on": today.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/devices/{dev_1}/install",
            json={
                "truck_id": truck_a2,
                "company_id": company_a,
                "installer_name": "Nadia",
                "installer_phone": "01223334455",
                "installed_on": today.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 201
    )

    history_a = client.get(f"/api/v1/companies/{company_a}/devices").json()
    assert history_a["total"] == 2
    assert history_a["items"][0]["removed_on"] is None
    assert history_a["items"][0]["truck_plate"] == "ط200"
    assert history_a["items"][1]["removed_on"] == remove_1_on.isoformat()
    assert history_a["items"][1]["truck_plate"] == "ط100"


def test_installation_date_validation_and_purchase_date_guard(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Future dates, pre-purchase, pre-last-removal, pre-install, and purchase PATCH guard."""
    _login_admin(client, monkeypatch)
    today = cairo_today()
    purchased_on = today - timedelta(days=10)
    company_id = _create_company(client, name="Date Guard Corp")
    truck_id = _create_truck(client, company_id=company_id, plate="ق ١١")
    purchase_id, dev_id = _create_purchase_and_device(
        client, purchased_on=purchased_on, code="MT-DATE-1", serial="SN-DATE-1"
    )

    # Future installed_on -> 422
    future_inst = client.post(
        f"/api/v1/devices/{dev_id}/install",
        json={
            "truck_id": truck_id,
            "installer_name": "Ali",
            "installer_phone": "01001234567",
            "installed_on": (today + timedelta(days=1)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert future_inst.status_code == 422

    # installed_on before purchase date -> 422
    pre_purchase = client.post(
        f"/api/v1/devices/{dev_id}/install",
        json={
            "truck_id": truck_id,
            "installer_name": "Ali",
            "installer_phone": "01001234567",
            "installed_on": (purchased_on - timedelta(days=1)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert pre_purchase.status_code == 422

    # Valid install at today - 5
    inst_date = today - timedelta(days=5)
    assert (
        client.post(
            f"/api/v1/devices/{dev_id}/install",
            json={
                "truck_id": truck_id,
                "installer_name": "Ali",
                "installer_phone": "01001234567",
                "installed_on": inst_date.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 201
    )

    # Moving purchase.purchased_on after earliest installed_on -> 422
    bad_purchase_patch = client.patch(
        f"/api/v1/purchases/{purchase_id}",
        data={"version": "1", "purchased_on": (inst_date + timedelta(days=1)).isoformat()},
        headers=ORIGIN_HEADERS,
    )
    assert bad_purchase_patch.status_code == 422

    # removed_on before installed_on -> 422; future removed_on -> 422
    for bad_rem_date in (inst_date - timedelta(days=1), today + timedelta(days=1)):
        bad_rem = client.post(
            f"/api/v1/devices/{dev_id}/remove",
            json={
                "removed_by_name": "Ali",
                "removed_by_phone": "01001234567",
                "removed_on": bad_rem_date.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        )
        assert bad_rem.status_code == 422

    # Remove at today - 3, then try to reinstall at today - 4 (< last_removed_on) -> 422
    rem_date = today - timedelta(days=3)
    assert (
        client.post(
            f"/api/v1/devices/{dev_id}/remove",
            json={
                "removed_by_name": "Ali",
                "removed_by_phone": "01001234567",
                "removed_on": rem_date.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    pre_last_rem = client.post(
        f"/api/v1/devices/{dev_id}/install",
        json={
            "truck_id": truck_id,
            "installer_name": "Ali",
            "installer_phone": "01001234567",
            "installed_on": (rem_date - timedelta(days=1)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    )
    assert pre_last_rem.status_code == 422


def test_report_fault_alerts_acknowledge_and_auto_resolve_on_repair_and_archive(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report fault ends install/sub, opens alert, acks once, and resolves on repair/archive."""
    _login_admin(client, monkeypatch)
    today = cairo_today()
    purchased_on = today - timedelta(days=8)
    inst_date = today - timedelta(days=5)
    fault_date = today - timedelta(days=2)

    company_a = _create_company(client, name="Alert Co A")
    company_b = _create_company(client, name="Alert Co B")
    truck_a = _create_truck(client, company_id=company_a, plate="م ٥٥")
    _, dev_id = _create_purchase_and_device(
        client, purchased_on=purchased_on, code="MT-0043", serial="SN-0043"
    )

    assert (
        client.post(
            f"/api/v1/devices/{dev_id}/install",
            json={
                "truck_id": truck_a,
                "installer_name": "Hassan",
                "installer_phone": "01001234567",
                "installed_on": inst_date.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 201
    )

    # Missing remover fields -> 422; stale company_id -> 409 EDIT_CONFLICT
    missing_remover = client.post(
        f"/api/v1/devices/{dev_id}/mark-fault",
        json={"fault_on": fault_date.isoformat(), "fault_note": "Sensor dead"},
        headers=ORIGIN_HEADERS,
    )
    assert missing_remover.status_code == 422

    stale_co = client.post(
        f"/api/v1/devices/{dev_id}/mark-fault",
        json={
            "company_id": company_b,
            "fault_on": fault_date.isoformat(),
            "fault_note": "Sensor dead",
            "removed_by_name": "Hassan",
            "removed_by_phone": "01001234567",
        },
        headers=ORIGIN_HEADERS,
    )
    assert stale_co.status_code == 409
    assert stale_co.json()["error"]["code"] == "EDIT_CONFLICT"

    # Valid Report fault ends installation + subscription, sets Fault, opens alert in Company A
    fault_resp = client.post(
        f"/api/v1/devices/{dev_id}/mark-fault",
        json={
            "company_id": company_a,
            "fault_on": fault_date.isoformat(),
            "fault_note": "Temperature probe disconnected",
            "removed_by_name": "Hassan",
            "removed_by_phone": "01001234567",
        },
        headers=ORIGIN_HEADERS,
    )
    assert fault_resp.status_code == 200
    assert fault_resp.json()["status"] == "fault"
    assert fault_resp.json()["company_id"] is None

    subs_a = client.get(f"/api/v1/companies/{company_a}/subscriptions").json()
    assert subs_a["items"][0]["ends_on"] == fault_date.isoformat()

    alerts_a = client.get(f"/api/v1/companies/{company_a}/alerts").json()
    alerts_b = client.get(f"/api/v1/companies/{company_b}/alerts").json()
    assert alerts_a["total"] == 1
    assert alerts_b["total"] == 0
    alert = alerts_a["items"][0]
    assert alert["device_code"] == "MT-0043"
    assert alert["truck_plate"] == "م55"
    assert alert["status"] == "open"
    assert alert["acknowledged_at"] is None

    # Wrong company_id on acknowledge -> 404
    wrong_ack = client.post(
        f"/api/v1/alerts/{alert['id']}/acknowledge",
        json={"company_id": company_b},
        headers=ORIGIN_HEADERS,
    )
    assert wrong_ack.status_code == 404

    # Empty-body acknowledge succeeds and records admin full_name; second ack returns 409
    ack_resp = client.post(
        f"/api/v1/alerts/{alert['id']}/acknowledge",
        headers=ORIGIN_HEADERS,
    )
    assert ack_resp.status_code == 200
    assert ack_resp.json()["acknowledged_by_name"] == "Omar Riad"
    assert ack_resp.json()["acknowledged_at"] is not None

    dup_ack = client.post(
        f"/api/v1/alerts/{alert['id']}/acknowledge",
        headers=ORIGIN_HEADERS,
    )
    assert dup_ack.status_code == 409
    assert dup_ack.json()["error"]["code"] == "INVALID_TRANSITION"

    # Mark repaired resolves the open alert -> moves to ?status=resolved
    repaired = client.post(f"/api/v1/devices/{dev_id}/mark-repaired", headers=ORIGIN_HEADERS)
    assert repaired.status_code == 200
    assert repaired.json()["status"] == "in_stock"

    assert (
        client.get(f"/api/v1/companies/{company_a}/alerts", params={"status": "open"}).json()[
            "total"
        ]
        == 0
    )
    resolved = client.get(
        f"/api/v1/companies/{company_a}/alerts", params={"status": "resolved"}
    ).json()
    assert resolved["total"] == 1
    assert resolved["items"][0]["status"] == "resolved"
    assert resolved["items"][0]["resolved_at"] is not None

    # Reinstall -> fault -> archive also resolves the new open alert
    assert (
        client.post(
            f"/api/v1/devices/{dev_id}/install",
            json={
                "truck_id": truck_a,
                "installer_name": "Hassan",
                "installer_phone": "01001234567",
                "installed_on": today.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/devices/{dev_id}/mark-fault",
            json={
                "fault_on": today.isoformat(),
                "fault_note": "Board fried",
                "removed_by_name": "Hassan",
                "removed_by_phone": "01001234567",
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/companies/{company_a}/alerts", params={"status": "open"}).json()[
            "total"
        ]
        == 1
    )
    assert client.delete(f"/api/v1/devices/{dev_id}", headers=ORIGIN_HEADERS).status_code == 200
    assert (
        client.get(f"/api/v1/companies/{company_a}/alerts", params={"status": "open"}).json()[
            "total"
        ]
        == 0
    )
    assert (
        client.get(f"/api/v1/companies/{company_a}/alerts", params={"status": "resolved"}).json()[
            "total"
        ]
        == 2
    )

    # Hash chain remains valid across all logged transitions
    db_session.expire_all()
    entries = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True
    assert chain.row_count == len(entries)


def test_truck_archive_guard_90_day_retention_no_delete_grants_and_concurrent_race(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Installed truck refuses archive, history blocks 90-day purge, no DELETE grant, race safe."""
    admin_id = _login_admin(client, monkeypatch)
    today = cairo_today()
    company_id = _create_company(client, name="Race & Retention Co")
    truck_1 = _create_truck(client, company_id=company_id, plate="ب ١١١")
    truck_2 = _create_truck(client, company_id=company_id, plate="ب ٢٢٢")
    _, dev_1 = _create_purchase_and_device(
        client, purchased_on=today - timedelta(days=5), code="MT-R1", serial="SN-R1"
    )
    _, dev_2 = _create_purchase_and_device(
        client, purchased_on=today - timedelta(days=5), code="MT-R2", serial="SN-R2"
    )

    # Install dev_1 into truck_1 -> archiving truck_1 is refused with 409 DEVICE_INSTALLED
    assert (
        client.post(
            f"/api/v1/devices/{dev_1}/install",
            json={
                "truck_id": truck_1,
                "installer_name": "Ali",
                "installer_phone": "01001234567",
                "installed_on": today.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 201
    )
    blocked = client.delete(
        f"/api/v1/companies/{company_id}/trucks/{truck_1}", headers=ORIGIN_HEADERS
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "DEVICE_INSTALLED"

    # Remove dev_1, archive truck_1, backdate > 90 days -> clean-up MUST preserve truck_1
    assert (
        client.post(
            f"/api/v1/devices/{dev_1}/remove",
            json={
                "removed_by_name": "Ali",
                "removed_by_phone": "01001234567",
                "removed_on": today.isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/v1/companies/{company_id}/trucks/{truck_1}", headers=ORIGIN_HEADERS
        ).status_code
        == 200
    )
    db_session.execute(
        text("UPDATE trucks SET archived_at = :ts WHERE id = :id"),
        {"ts": datetime.now(UTC) - timedelta(days=95), "id": truck_1},
    )
    db_session.commit()
    assert cli.main(["clean-up"]) == 0

    trucks_after = client.get(
        f"/api/v1/companies/{company_id}/trucks", params={"show_archived": "true"}
    ).json()
    assert any(row["id"] == truck_1 for row in trucks_after["items"])

    # maatora_app cannot DELETE from device_installations, subscriptions, or alerts
    for table in ("device_installations", "subscriptions", "alerts"):
        with pytest.raises(DBAPIError):
            db_session.execute(text(f"DELETE FROM {table}"))
        db_session.rollback()

    # Concurrent two-connection race: install_device(dev_2 -> truck_2) vs archive_truck(truck_2)
    barrier = threading.Barrier(2)
    results: dict[str, str] = {}
    session_factory = get_session_factory()

    def _run_install() -> None:
        s = session_factory()
        try:
            barrier.wait(timeout=5)
            ServiceContainer.postgres(s).installations.install_device(
                device_id=dev_2,
                payload=DeviceInstallRequest(
                    truck_id=truck_2,
                    company_id=company_id,
                    installer_name="Race Tech",
                    installer_phone="01001234567",
                    installed_on=today,
                ),
                admin_id=admin_id,
            )
            results["install"] = "ok"
        except (InvalidTransitionError, DeviceInstalledError) as exc:
            results["install"] = exc.code.value
        finally:
            s.close()

    def _run_archive() -> None:
        s = session_factory()
        try:
            barrier.wait(timeout=5)
            ServiceContainer.postgres(s).trucks.archive_truck(
                company_id=company_id,
                truck_id=truck_2,
                admin_id=admin_id,
            )
            results["archive"] = "ok"
        except (InvalidTransitionError, DeviceInstalledError) as exc:
            results["archive"] = exc.code.value
        finally:
            s.close()

    t1 = threading.Thread(target=_run_install)
    t2 = threading.Thread(target=_run_archive)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    # Exactly one succeeded and the other failed cleanly with 409 domain code
    assert sorted(results.values()) in (
        ["DEVICE_INSTALLED", "ok"],
        ["INVALID_TRANSITION", "ok"],
    )
