"""Full-backend adversarial review regression tests across all modules (T001-T014)."""

import io
import re
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import cli
from app.core.settings import get_settings
from app.main import app
from app.repositories.postgres import PostgresActivityRepository
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.stock_schemas import PurchaseCreate
from app.services.container import ServiceContainer

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}


def _login_admin(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO("StrongPass123\n"))
    assert (
        cli.main(
            [
                "create-admin",
                "--email",
                "reviewer@maatora.com",
                "--full-name",
                "Deep Reviewer",
                "--password-stdin",
            ]
        )
        == 0
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@maatora.com", "password": "StrongPass123"},
        headers=ORIGIN_HEADERS,
    )
    assert resp.status_code == 200
    return int(resp.json()["id"])


def test_auth_cookie_max_age_and_middleware_bad_origin_cache_control(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auth cookie outlives max session so 401 SESSION_EXPIRED fires; 403 BAD_ORIGIN is no-store."""
    monkeypatch.setattr("sys.stdin", io.StringIO("StrongPass123\n"))
    assert (
        cli.main(
            [
                "create-admin",
                "--email",
                "cookie@maatora.com",
                "--full-name",
                "Cookie Check",
                "--password-stdin",
            ]
        )
        == 0
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "cookie@maatora.com", "password": "StrongPass123"},
        headers=ORIGIN_HEADERS,
    )
    assert login_resp.status_code == 200
    set_cookie = login_resp.headers.get("set-cookie", "")
    match = re.search(r"Max-Age=(\d+)", set_cookie, flags=re.IGNORECASE)
    assert match is not None, set_cookie
    max_age = int(match.group(1))
    assert max_age > get_settings().jwt_max_session_hours * 3600

    # Middleware-originated 403 BAD_ORIGIN must include Cache-Control: no-store
    bad_origin = client.post(
        "/api/v1/companies",
        json={},
        headers={"Origin": "https://evil.example.com"},
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["error"]["code"] == "BAD_ORIGIN"
    assert bad_origin.headers.get("cache-control") == "no-store"


def test_nul_bytes_large_float_hash_chain_and_negative_zero_cost(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NUL bytes yield 422; 1e16 float round-trips PG jsonb hash chain; -0.0 cost -> 0.00."""
    admin_id = _login_admin(client, monkeypatch)

    # NUL byte in JSON body -> 422
    bad_company = client.post(
        "/api/v1/companies",
        json={
            "name": "Bad\x00Co",
            "contract_signed_on": "2026-11-01",
            "contract_starts_on": "2026-11-05",
            "contact_name": "Karim",
            "contact_phone": "01001234567",
            "contact_email": "ops@bad.com",
            "contact_address": "Cairo",
            "is_active": True,
        },
        headers=ORIGIN_HEADERS,
    )
    assert bad_company.status_code == 422

    # NUL byte in activity-log action and companies search -> 422 (never PG DataError 500)
    assert (
        client.get("/api/v1/activity-log", params={"action": "company.\x00created"}).status_code
        == 422
    )
    assert client.get("/api/v1/companies", params={"search": "nile\x00cold"}).status_code == 422

    # Integral float >= 1e16 in activity_log details round-trips PG jsonb hash chain cleanly
    ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="review.large_float",
            record_type="company",
            record_id="1",
            admin_id=admin_id,
            details={"big_float": 1e16, "normal_float": 2.5},
        ),
    )
    db_session.commit()
    db_session.expire_all()
    verification = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert verification.ok is True, verification

    # Negative zero total_cost canonicalizes to 0.00 (no leading minus sign)
    purchase = PurchaseCreate(
        purchased_on=date(2026, 11, 1),
        model="MT-200",
        quantity=1,
        bought_by="Omar",
        received_by="Mina",
        total_cost=Decimal("-0.0"),
    )
    assert purchase.total_cost == Decimal("0.00")
    assert str(purchase.total_cost) == "0.00"


def test_noop_patches_and_stale_archive_version_conflicts(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No-op PATCH skips version/log; stale version on archived truck/driver -> EDIT_CONFLICT."""
    _login_admin(client, monkeypatch)

    co = client.post(
        "/api/v1/companies",
        json={
            "name": "Noop Co",
            "contract_signed_on": "2026-11-01",
            "contract_starts_on": "2026-11-05",
            "contact_name": "Karim",
            "contact_phone": "01001234567",
            "contact_email": "ops@noop.com",
            "contact_address": "Cairo",
            "is_active": True,
        },
        headers=ORIGIN_HEADERS,
    ).json()
    noop_co = client.patch(
        f"/api/v1/companies/{co['id']}",
        json={"version": 1, "name": "Noop Co"},
        headers=ORIGIN_HEADERS,
    )
    assert noop_co.status_code == 200
    assert noop_co.json()["version"] == 1

    truck = client.post(
        f"/api/v1/companies/{co['id']}/trucks",
        json={"plate": "أ ١٢٣"},
        headers=ORIGIN_HEADERS,
    ).json()
    noop_truck = client.patch(
        f"/api/v1/companies/{co['id']}/trucks/{truck['id']}",
        json={"version": 1, "plate": truck["plate"]},
        headers=ORIGIN_HEADERS,
    )
    assert noop_truck.status_code == 200
    assert noop_truck.json()["version"] == 1

    archived_truck = client.delete(
        f"/api/v1/companies/{co['id']}/trucks/{truck['id']}",
        headers=ORIGIN_HEADERS,
    ).json()
    assert archived_truck["version"] == 2
    stale_truck = client.patch(
        f"/api/v1/companies/{co['id']}/trucks/{truck['id']}",
        json={"version": 1, "model": "Volvo"},
        headers=ORIGIN_HEADERS,
    )
    assert stale_truck.status_code == 409
    assert stale_truck.json()["error"]["code"] == "EDIT_CONFLICT"
    current_archived_truck = client.patch(
        f"/api/v1/companies/{co['id']}/trucks/{truck['id']}",
        json={"version": 2, "model": "Volvo"},
        headers=ORIGIN_HEADERS,
    )
    assert current_archived_truck.status_code == 409
    assert current_archived_truck.json()["error"]["code"] == "INVALID_TRANSITION"

    driver = client.post(
        f"/api/v1/companies/{co['id']}/drivers",
        json={"full_name": "Hassan", "phone": "01005556666"},
        headers=ORIGIN_HEADERS,
    ).json()
    noop_driver = client.patch(
        f"/api/v1/companies/{co['id']}/drivers/{driver['id']}",
        json={"version": 1, "full_name": "Hassan"},
        headers=ORIGIN_HEADERS,
    )
    assert noop_driver.status_code == 200
    assert noop_driver.json()["version"] == 1

    archived_driver = client.delete(
        f"/api/v1/companies/{co['id']}/drivers/{driver['id']}",
        headers=ORIGIN_HEADERS,
    ).json()
    assert archived_driver["version"] == 2
    stale_driver = client.patch(
        f"/api/v1/companies/{co['id']}/drivers/{driver['id']}",
        json={"version": 1, "full_name": "Hassan Edited"},
        headers=ORIGIN_HEADERS,
    )
    assert stale_driver.status_code == 409
    assert stale_driver.json()["error"]["code"] == "EDIT_CONFLICT"

    purchase = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": "2026-11-01",
            "model": "MT-200",
            "quantity": "2",
            "bought_by": "Omar",
            "received_by": "Mina",
        },
        headers=ORIGIN_HEADERS,
    ).json()
    noop_purchase = client.patch(
        f"/api/v1/purchases/{purchase['id']}",
        data={"version": "1", "model": "MT-200"},
        headers=ORIGIN_HEADERS,
    )
    assert noop_purchase.status_code == 200
    assert noop_purchase.json()["version"] == 1

    device = client.post(
        "/api/v1/devices",
        json={"purchase_id": purchase["id"], "code": "DEV-NOOP", "serial_number": "SN-NOOP"},
        headers=ORIGIN_HEADERS,
    ).json()
    noop_device = client.patch(
        f"/api/v1/devices/{device['id']}",
        json={"version": 1, "code": "DEV-NOOP"},
        headers=ORIGIN_HEADERS,
    )
    assert noop_device.status_code == 200
    assert noop_device.json()["version"] == 1

    db_session.expire_all()
    actions = {e.action for e in PostgresActivityRepository(db_session).iter_entries_ordered()}
    for noop_action in (
        "company.updated",
        "truck.updated",
        "driver.updated",
        "purchase.updated",
        "device.updated",
    ):
        assert noop_action not in actions


def test_remove_device_stale_company_id_returns_edit_conflict(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Second remove with company_id -> 409 EDIT_CONFLICT; without -> INVALID_TRANSITION."""
    _login_admin(client, monkeypatch)

    co_id = client.post(
        "/api/v1/companies",
        json={
            "name": "Install Co",
            "contract_signed_on": "2026-11-01",
            "contract_starts_on": "2026-11-05",
            "contact_name": "Karim",
            "contact_phone": "01001234567",
            "contact_email": "ops@install.com",
            "contact_address": "Cairo",
            "is_active": True,
        },
        headers=ORIGIN_HEADERS,
    ).json()["id"]
    truck_id = client.post(
        f"/api/v1/companies/{co_id}/trucks",
        json={"plate": "ب ٤٥٦"},
        headers=ORIGIN_HEADERS,
    ).json()["id"]
    purchase_id = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": "2026-11-01",
            "model": "MT-200",
            "quantity": "1",
            "bought_by": "Omar",
            "received_by": "Mina",
        },
        headers=ORIGIN_HEADERS,
    ).json()["id"]
    device_id = client.post(
        "/api/v1/devices",
        json={"purchase_id": purchase_id, "code": "DEV-REM", "serial_number": "SN-REM"},
        headers=ORIGIN_HEADERS,
    ).json()["id"]

    assert (
        client.post(
            f"/api/v1/devices/{device_id}/install",
            json={
                "truck_id": truck_id,
                "company_id": co_id,
                "installer_name": "Tech One",
                "installer_phone": "01002223333",
                "installed_on": "2026-11-02",
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/devices/{device_id}/remove",
            json={
                "company_id": co_id,
                "removed_by_name": "Tech One",
                "removed_by_phone": "01002223333",
                "removed_on": "2026-11-03",
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )

    stale_remove = client.post(
        f"/api/v1/devices/{device_id}/remove",
        json={
            "company_id": co_id,
            "removed_by_name": "Tech Two",
            "removed_by_phone": "01002224444",
            "removed_on": "2026-11-04",
        },
        headers=ORIGIN_HEADERS,
    )
    assert stale_remove.status_code == 409
    assert stale_remove.json()["error"]["code"] == "EDIT_CONFLICT"

    plain_remove = client.post(
        f"/api/v1/devices/{device_id}/remove",
        json={
            "removed_by_name": "Tech Two",
            "removed_by_phone": "01002224444",
            "removed_on": "2026-11-04",
        },
        headers=ORIGIN_HEADERS,
    )
    assert plain_remove.status_code == 409
    assert plain_remove.json()["error"]["code"] == "INVALID_TRANSITION"


def test_bigint_int32_bounds_across_routers_and_openapi_31_compliance(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Oversized IDs/quantities yield 422 everywhere; OpenAPI 3.1.0 uses anyOf, not nullable."""
    _login_admin(client, monkeypatch)
    huge = 10**25

    for path in (
        f"/api/v1/companies/{huge}",
        f"/api/v1/companies/{huge}/contracts",
        f"/api/v1/companies/{huge}/subscriptions",
        f"/api/v1/companies/{huge}/trucks",
        f"/api/v1/companies/{huge}/drivers",
        f"/api/v1/companies/{huge}/devices",
        f"/api/v1/companies/{huge}/alerts",
        f"/api/v1/purchases/{huge}",
        f"/api/v1/devices/{huge}",
        f"/api/v1/activity-log?admin_id={huge}",
        f"/api/v1/activity-log?company_id={huge}",
    ):
        resp = client.get(path)
        assert resp.status_code == 422, (path, resp.status_code, resp.text)

    assert (
        client.post(f"/api/v1/alerts/{huge}/acknowledge", headers=ORIGIN_HEADERS).status_code == 422
    )
    assert (
        client.post(
            "/api/v1/purchases",
            data={
                "purchased_on": "2026-11-01",
                "model": "MT-200",
                "quantity": str(10**12),
                "bought_by": "Omar",
                "received_by": "Mina",
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 422
    )

    spec = app.openapi()
    assert spec["openapi"].startswith("3.1.")

    def _find_nullable(node: Any) -> bool:
        if isinstance(node, dict):
            if "nullable" in node:
                return True
            return any(_find_nullable(v) for v in node.values())
        if isinstance(node, list):
            return any(_find_nullable(item) for item in node)
        return False

    assert not _find_nullable(spec), "Found OpenAPI 3.0 'nullable' keyword in OpenAPI 3.1 schema"
    assert "422" in spec["paths"]["/api/v1/purchases"]["post"]["responses"]
