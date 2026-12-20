"""Tests for the idempotent in-memory demo seeder and lifespan SEED_DEMO_DATA=true."""

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app
from app.services.container import ServiceContainer, get_default_inmemory_store
from app.services.demo_seed import seed_inmemory_demo

ORIGIN = {"Origin": "http://localhost:5173"}


def test_seed_inmemory_demo_is_idempotent_and_hash_chain_valid(
    container: ServiceContainer,
) -> None:
    assert seed_inmemory_demo(container) is True
    first_count = container.activity.verify_log_chain().row_count
    assert first_count > 10

    # Calling a second time is a no-op
    assert seed_inmemory_demo(container) is False
    check = container.activity.verify_log_chain()
    assert check.ok is True
    assert check.row_count == first_count


def test_lifespan_seeds_demo_data_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEED_DEMO_DATA", "true")
    get_settings.cache_clear()
    get_default_inmemory_store().reset()

    with TestClient(app) as tc:
        # Sign in as seeded demo admin
        r_login = tc.post(
            "/api/v1/auth/login",
            headers=ORIGIN,
            json={"email": "admin@maatora.com", "password": "DemoAdmin123!"},
        )
        assert r_login.status_code == 200

        # Seeded companies, contract PDF, alerts, shipments, live data, and activity log work
        companies = tc.get("/api/v1/companies").json()
        assert companies["total"] == 2
        c1_id = next(c["id"] for c in companies["items"] if c["name"] == "Nile Cold Chain")

        contracts = tc.get(f"/api/v1/companies/{c1_id}/contracts").json()
        assert len(contracts) == 1
        pdf_resp = tc.get(f"/api/v1/companies/{c1_id}/contracts/{contracts[0]['id']}/pdf")
        assert pdf_resp.status_code == 200
        assert pdf_resp.content.startswith(b"%PDF-1.4")

        alerts = tc.get(f"/api/v1/companies/{c1_id}/alerts").json()
        assert alerts["total"] == 1

        shipments = tc.get("/api/v1/shipments?status=in_progress").json()
        assert shipments["total"] == 1
        live = tc.get(f"/api/v1/shipments/{shipments['items'][0]['id']}/live").json()
        assert live["reading"] is not None
        assert live["out_of_range"] is False

        verify = tc.get("/api/v1/activity-log/verify").json()
        assert verify["ok"] is True
