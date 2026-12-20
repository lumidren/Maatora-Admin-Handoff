"""Real-PostgreSQL subprocess & integration tests for T010 seed & telemetry generator."""

import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}
LIVE_HEADERS = {"X-Requested-With": "fetch", "Sec-Fetch-Site": "same-origin"}


def _seed_env(
    test_db_urls: tuple[str, str],
    upload_dir: Path,
    *,
    password: str = "DemoSeedPass123",
) -> dict[str, str]:
    app_url, _ = test_db_urls
    env = dict(os.environ)
    env.update(
        {
            "DATABASE_URL": app_url,
            "UPLOAD_DIR": str(upload_dir),
            "ENABLE_CLEANUP_THREAD": "false",
            "JWT_SECRET_KEY": "test-only-jwt-secret-key-at-least-32-bytes-long-0123456789",
            "FRONTEND_ORIGIN": "http://localhost:5173",
            "SEED_ADMIN_EMAIL": "demo.admin@maatora.com",
            "SEED_ADMIN_PASSWORD": password,
            "SEED_ADMIN_FULL_NAME": "Demo Admin",
        }
    )
    return env


def test_seed_idempotency_hash_chain_and_telemetry_generator_cli(
    client: TestClient,
    db_session: Session,
    tmp_path: Path,
    test_db_urls: tuple[str, str],
) -> None:
    """Running seed.py twice via subprocess creates zero duplicates; generator triggers live OOR."""
    upload_dir = tmp_path / "uploads"
    env = _seed_env(test_db_urls, upload_dir)

    # 1. First seed run via subprocess from backend/
    run1 = subprocess.run(
        [sys.executable, "seed/seed.py"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run1.returncode == 0, run1.stderr
    assert "DemoSeedPass123" not in run1.stdout
    assert "DemoSeedPass123" not in run1.stderr

    tables_to_check = (
        "admin_users",
        "companies",
        "contracts",
        "stored_files",
        "trucks",
        "drivers",
        "purchases",
        "devices",
        "device_installations",
        "subscriptions",
        "alerts",
        "shipments",
        "telemetry_readings",
    )

    def _snapshot_counts() -> dict[str, int]:
        db_session.expire_all()
        return {
            tbl: int(db_session.execute(text(f"SELECT count(*) FROM {tbl}")).scalar_one())
            for tbl in tables_to_check
        }

    counts_after_1 = _snapshot_counts()
    pdfs_after_1 = sorted(p.name for p in upload_dir.iterdir() if p.is_file())
    assert counts_after_1["admin_users"] == 1
    assert counts_after_1["companies"] == 3
    assert counts_after_1["contracts"] == 2
    assert counts_after_1["stored_files"] == 3  # 2 contract PDFs + 1 purchase receipt PDF
    assert len(pdfs_after_1) == 3
    assert all(not name.endswith(".pdf") for name in pdfs_after_1)
    assert counts_after_1["devices"] == 6
    assert counts_after_1["shipments"] == 7
    assert counts_after_1["alerts"] == 2  # 1 open + 1 resolved
    assert counts_after_1["telemetry_readings"] >= 25

    # 2. Second seed run -> zero duplicate rows & zero duplicate PDFs
    run2 = subprocess.run(
        [sys.executable, "seed/seed.py"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run2.returncode == 0, run2.stderr
    assert _snapshot_counts() == counts_after_1
    assert sorted(p.name for p in upload_dir.iterdir() if p.is_file()) == pdfs_after_1

    # 3. check-log-chain CLI exits 0
    chain_run = subprocess.run(
        [sys.executable, "-m", "app.cli", "check-log-chain"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert chain_run.returncode == 0, chain_run.stderr

    # 4. telemetry_generator.py --once --shipment s-101 (case-insensitive) triggers live OOR
    gen_ok = subprocess.run(
        [
            sys.executable,
            "seed/telemetry_generator.py",
            "--once",
            "--shipment",
            "s-101",
            "--temp",
            "9.0",
            "--warning",
            "Door open alert test",
        ],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert gen_ok.returncode == 0, gen_ok.stderr

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "demo.admin@maatora.com", "password": "DemoSeedPass123"},
        headers=ORIGIN_HEADERS,
    )
    assert login_resp.status_code == 200

    # Verify seeded contract PDF and purchase receipt PDF download cleanly via API
    contract_row = db_session.execute(
        text("SELECT id, company_id FROM contracts ORDER BY id LIMIT 1")
    ).one()
    contract_pdf_resp = client.get(
        f"/api/v1/companies/{contract_row.company_id}/contracts/{contract_row.id}/pdf"
    )
    assert contract_pdf_resp.status_code == 200
    assert contract_pdf_resp.headers["content-type"] == "application/pdf"
    assert contract_pdf_resp.content.startswith(b"%PDF-")

    purchase_id = int(
        db_session.execute(
            text("SELECT id FROM purchases WHERE receipt_file_id IS NOT NULL ORDER BY id LIMIT 1")
        ).scalar_one()
    )
    receipt_pdf_resp = client.get(f"/api/v1/purchases/{purchase_id}/receipt")
    assert receipt_pdf_resp.status_code == 200
    assert receipt_pdf_resp.headers["content-type"] == "application/pdf"
    assert receipt_pdf_resp.content.startswith(b"%PDF-")

    s101_id = int(
        db_session.execute(text("SELECT id FROM shipments WHERE code = 'S-101'")).scalar_one()
    )
    live_resp = client.get(
        f"/api/v1/shipments/{s101_id}/live",
        params={"opened": "true"},
        headers=LIVE_HEADERS,
    )
    assert live_resp.status_code == 200
    live = live_resp.json()
    assert live["out_of_range"] is True
    assert live["is_offline"] is False
    assert "Door open alert test" in live["warnings"]

    # 5. Unknown or non-In-Progress shipment exits non-zero
    for bad_code in ("S-999", "S-103", "S-102"):  # missing, planned, no-device
        gen_bad = subprocess.run(
            [sys.executable, "seed/telemetry_generator.py", "--once", "--shipment", bad_code],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert gen_bad.returncode != 0, bad_code


def test_seed_weak_password_rejected_without_echoing_secret(
    tmp_path: Path,
    test_db_urls: tuple[str, str],
) -> None:
    """Weak SEED_ADMIN_PASSWORD fails validation and never echoes the password to output."""
    weak_secret = "weakpass"
    env = _seed_env(test_db_urls, tmp_path / "uploads", password=weak_secret)
    bad = subprocess.run(
        [sys.executable, "seed/seed.py"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0
    assert weak_secret not in bad.stdout
    assert weak_secret not in bad.stderr
