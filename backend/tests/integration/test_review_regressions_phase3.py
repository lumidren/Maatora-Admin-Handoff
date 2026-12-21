"""Adversarial review regression tests for T013, T009, T014, and T010."""

import io
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import cli
from app.repositories.postgres import PostgresActivityRepository

BACKEND_ROOT = Path(__file__).resolve().parents[2]
ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}
LIVE_HEADERS = {"X-Requested-With": "fetch", "Sec-Fetch-Site": "same-origin"}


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


def test_t013_stale_version_edit_conflict_and_noop_patch(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stale version on Completed returns 409 EDIT_CONFLICT; no-op PATCH skips version/log bump."""
    _login_admin(client, monkeypatch)
    co = client.post(
        "/api/v1/companies",
        json={
            "name": "Regression Co",
            "contract_signed_on": "2026-11-01",
            "contract_starts_on": "2026-11-05",
            "contact_name": "Karim",
            "contact_phone": "01001234567",
            "contact_email": "ops@reg.eg",
            "contact_address": "Cairo",
            "is_active": True,
        },
        headers=ORIGIN_HEADERS,
    ).json()["id"]
    truck = client.post(
        f"/api/v1/companies/{co}/trucks",
        json={"plate": "أ ١١١"},
        headers=ORIGIN_HEADERS,
    ).json()["id"]
    driver = client.post(
        f"/api/v1/companies/{co}/drivers",
        json={"full_name": "Ali", "phone": "01001112222"},
        headers=ORIGIN_HEADERS,
    ).json()["id"]

    now = datetime.now(UTC)
    s = client.post(
        "/api/v1/shipments",
        json={
            "status": "planned",
            "company_id": co,
            "truck_id": truck,
            "driver_id": driver,
            "origin": "Cairo",
            "destination": "Suez",
            "temp_min_c": "2.0",
            "temp_max_c": "8.0",
            "planned_start": (now + timedelta(hours=1)).isoformat(),
            "planned_end": (now + timedelta(hours=5)).isoformat(),
        },
        headers=ORIGIN_HEADERS,
    ).json()

    # No-op PATCH with same truck_id does NOT bump version or log empty shipment.updated
    noop = client.patch(
        f"/api/v1/shipments/{s['id']}",
        json={"version": 1, "truck_id": truck},
        headers=ORIGIN_HEADERS,
    )
    assert noop.status_code == 200
    assert noop.json()["version"] == 1
    db_session.expire_all()
    assert not any(
        e.action == "shipment.updated"
        for e in PostgresActivityRepository(db_session).iter_entries_ordered()
    )

    # Start & Complete -> version becomes 3
    assert (
        client.post(
            f"/api/v1/shipments/{s['id']}/transition",
            json={"to": "in_progress", "version": 1},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/shipments/{s['id']}/transition",
            json={"to": "completed", "version": 2},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )

    # Stale version 1 on Completed returns 409 EDIT_CONFLICT (not INVALID_TRANSITION)
    stale = client.patch(
        f"/api/v1/shipments/{s['id']}",
        json={"version": 1, "truck_id": truck},
        headers=ORIGIN_HEADERS,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "EDIT_CONFLICT"


def test_error_cache_control_bigint_bounds_and_cli_validation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    test_db_urls: tuple[str, str],
) -> None:
    """Error responses carry Cache-Control: no-store; bigint overflow -> 422; CLI guards exit 2."""
    # Unauthenticated 401 carries Cache-Control: no-store
    unauth = client.get("/api/v1/companies/1/activity")
    assert unauth.status_code == 401
    assert unauth.headers.get("cache-control") == "no-store"

    _login_admin(client, monkeypatch)

    # 404 carries Cache-Control: no-store
    not_found = client.get("/api/v1/companies/99999/activity")
    assert not_found.status_code == 404
    assert not_found.headers.get("cache-control") == "no-store"

    # Oversized bigint path params return 422 (not 500)
    huge = 10**25
    assert client.get(f"/api/v1/companies/{huge}/activity").status_code == 422
    assert client.get(f"/api/v1/shipments/{huge}/live", headers=LIVE_HEADERS).status_code == 422
    assert client.get(f"/api/v1/shipments/{huge}").status_code == 422

    # seed.py rejects committed placeholder password without echoing it
    app_url, _ = test_db_urls
    placeholder = "CHANGE_ME_AT_LEAST_10_CHARS_1"
    env = dict(os.environ)
    env.update(
        {
            "DATABASE_URL": app_url,
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "JWT_SECRET_KEY": "test-only-jwt-secret-key-at-least-32-bytes-long-0123456789",
            "FRONTEND_ORIGIN": "http://localhost:5173",
            "SEED_ADMIN_EMAIL": "demo@maatora.com",
            "SEED_ADMIN_PASSWORD": placeholder,
            "SEED_ADMIN_FULL_NAME": "Demo Admin",
        }
    )
    bad_seed = subprocess.run(
        [sys.executable, "seed/seed.py"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_seed.returncode != 0
    assert placeholder not in bad_seed.stdout
    assert placeholder not in bad_seed.stderr

    # telemetry_generator.py rejects nan/inf/out-of-range/blank CLI args up front with exit 2
    for bad_args in (
        ["--interval", "nan"],
        ["--interval", "inf"],
        ["--once", "--temp", "1000"],
        ["--once", "--warning", "   "],
        ["--once", "--shipment", "   "],
    ):
        res = subprocess.run(
            [sys.executable, "seed/telemetry_generator.py", *bad_args],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 2, (bad_args, res.returncode, res.stderr)
