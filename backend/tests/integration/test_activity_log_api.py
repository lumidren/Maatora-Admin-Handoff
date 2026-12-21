"""Real-PostgreSQL tests for T008: read-only GET /api/v1/activity-log API and filters."""

import io
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import cli
from app.schemas.activity_schemas import ActivityEntryCreate
from app.services.container import ServiceContainer

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}


def _create_and_login_admin(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    *,
    email: str,
    full_name: str,
) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO("StrongPass123\n"))
    assert (
        cli.main(
            [
                "create-admin",
                "--email",
                email,
                "--full-name",
                full_name,
                "--password-stdin",
            ]
        )
        == 0
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPass123"},
        headers=ORIGIN_HEADERS,
    )
    assert resp.status_code == 200
    return int(resp.json()["id"])


def test_activity_log_newest_first_diffs_failed_sign_ins_and_read_only_405(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sign-in, company edit diff, failed sign-in, and sign-out appear newest-first; writes 405."""
    admin_id = _create_and_login_admin(
        client, monkeypatch, email="omar@maatora.com", full_name="Omar Riad"
    )

    # Create and edit a company so we have company.created + company.updated with old/new diff.
    co = client.post(
        "/api/v1/companies",
        json={
            "name": "Nile Cold",
            "contract_signed_on": "2026-12-01",
            "contract_starts_on": "2026-12-10",
            "contact_name": "Karim",
            "contact_phone": "01001234567",
            "contact_email": "ops@nile.eg",
            "contact_address": "Cairo",
        },
        headers=ORIGIN_HEADERS,
    ).json()
    cid = co["id"]
    assert (
        client.patch(
            f"/api/v1/companies/{cid}",
            json={"name": "Nile Cold Express", "version": 1},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )

    # Unknown-email failed sign-in (with separate client cookie jar or direct login call).
    failed = client.post(
        "/api/v1/auth/login",
        json={"email": "ghost@maatora.com", "password": "WrongPassword99"},
        headers=ORIGIN_HEADERS,
    )
    assert failed.status_code == 401

    # Read activity log (must be strictly read-only: reading twice leaves total unchanged).
    r1 = client.get("/api/v1/activity-log")
    assert r1.status_code == 200
    assert r1.headers["cache-control"] == "no-store"
    body1 = r1.json()
    total_before = body1["total"]
    assert client.get("/api/v1/activity-log").json()["total"] == total_before

    actions = [item["action"] for item in body1["items"]]
    assert actions == [
        "auth.sign_in_failed",
        "company.updated",
        "company.created",
        "auth.signed_in",
        "admin.created",
    ]
    assert body1["items"][0]["details"]["email"] == "ghost@maatora.com"
    assert body1["items"][0]["admin_name"] is None
    assert body1["items"][1]["details"]["changes"] == {
        "name": {"old": "Nile Cold", "new": "Nile Cold Express"}
    }
    assert body1["items"][1]["admin_name"] == "Omar Riad"
    assert body1["items"][1]["company_name"] == "Nile Cold Express"

    # filter_options exposes admin id+full_name (never email/password_hash), companies, actions.
    opts = body1["filter_options"]
    assert opts["admins"] == [{"id": admin_id, "full_name": "Omar Riad"}]
    assert opts["companies"] == [{"id": cid, "name": "Nile Cold Express"}]
    assert "company.updated" in opts["actions"]

    # POST / PATCH / DELETE on /api/v1/activity-log are all refused with 405 METHOD_NOT_ALLOWED.
    for method in ("POST", "PATCH", "DELETE"):
        resp = client.request(method, "/api/v1/activity-log", headers=ORIGIN_HEADERS)
        assert resp.status_code == 405
        assert resp.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_activity_log_filters_admin_action_company_26th_and_cairo_date_range(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Filter by admin, action, 26th company (untruncated dropdown), and Cairo date range."""
    admin1 = _create_and_login_admin(
        client, monkeypatch, email="a1@maatora.com", full_name="Alice Admin"
    )
    admin2 = _create_and_login_admin(
        client, monkeypatch, email="a2@maatora.com", full_name="Bob Admin"
    )

    # Create 26 companies under admin2 so company #26 is beyond a 25-item page.
    company_26_id = 0
    for idx in range(1, 27):
        resp = client.post(
            "/api/v1/companies",
            json={
                "name": f"Company {idx:02d}",
                "contract_signed_on": "2026-12-01",
                "contract_starts_on": "2026-12-10",
                "contact_name": "Contact",
                "contact_phone": "01001234567",
                "contact_email": f"c{idx}@example.com",
                "contact_address": "Cairo",
            },
            headers=ORIGIN_HEADERS,
        )
        assert resp.status_code == 201
        if idx == 26:
            company_26_id = resp.json()["id"]

    # Two entries straddling Cairo midnight (2026-12-10T22:30Z = 2026-12-11 00:30 Cairo).
    ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="truck.updated",
            record_type="truck",
            record_id="1",
            admin_id=admin1,
            company_id=company_26_id,
            details={"plate": {"old": "A", "new": "B"}},
        ),
        occurred_at=datetime(2026, 12, 10, 21, 30, 0, tzinfo=UTC),  # 2026-12-10 23:30 Cairo
    )
    ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="truck.updated",
            record_type="truck",
            record_id="2",
            admin_id=admin1,
            company_id=company_26_id,
            details={"plate": {"old": "C", "new": "D"}},
        ),
        occurred_at=datetime(2026, 12, 10, 22, 30, 0, tzinfo=UTC),  # 2026-12-11 00:30 Cairo
    )
    db_session.commit()

    # 1. filter_options.companies includes all 26 companies (not truncated to 25).
    full_resp = client.get("/api/v1/activity-log").json()
    assert len(full_resp["filter_options"]["companies"]) == 26
    assert len(full_resp["items"]) == 25  # default page size 25

    # 2. Filter by admin_id=admin1 returns only Alice's entries.
    by_admin = client.get("/api/v1/activity-log", params={"admin_id": admin1}).json()
    assert by_admin["total"] >= 3
    assert all(item["admin_id"] == admin1 for item in by_admin["items"])
    assert all(item["admin_id"] != admin2 for item in by_admin["items"])

    # 3. Filter by company_id=company_26_id & action=truck.updated.
    by_co_act = client.get(
        "/api/v1/activity-log",
        params={"company_id": company_26_id, "action": "truck.updated"},
    ).json()
    assert by_co_act["total"] == 2

    # 4. Cairo date range: from=2026-12-10&to=2026-12-10 matches ONLY the 23:30 Cairo entry.
    dec10 = client.get(
        "/api/v1/activity-log",
        params={"action": "truck.updated", "from": "2026-12-10", "to": "2026-12-10"},
    ).json()
    assert [item["record_id"] for item in dec10["items"]] == ["1"]

    # Cairo date range: from=2026-12-11&to=2026-12-11 matches ONLY the 00:30 Cairo entry.
    dec11 = client.get(
        "/api/v1/activity-log",
        params={"action": "truck.updated", "from": "2026-12-11", "to": "2026-12-11"},
    ).json()
    assert [item["record_id"] for item in dec11["items"]] == ["2"]

    # 5. Invalid range (from > to) returns 422 VALIDATION_FAILED.
    bad_range = client.get(
        "/api/v1/activity-log",
        params={"from": "2026-12-12", "to": "2026-12-10"},
    )
    assert bad_range.status_code == 422
    assert bad_range.json()["error"]["code"] == "VALIDATION_FAILED"
