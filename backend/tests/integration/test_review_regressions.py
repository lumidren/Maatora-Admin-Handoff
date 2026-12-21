"""Deep-review regression tests covering every security, OpenAPI, DB, and edge-case finding."""

import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.actions.file_upload import sanitize_download_filename, sanitize_original_name
from app.core.auth import create_access_token
from app.core.errors import AlreadyExistsError, ValidationFailedError
from app.core.settings import get_settings
from app.main import BodySizeAndUploadAuthMiddleware, CsrfOriginMiddleware, app
from app.repositories.postgres import PostgresAdminRepository, PostgresCompanyRepository
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.company_schemas import CompanyCreate
from app.schemas.stock_schemas import cairo_today
from app.services.container import ServiceContainer

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"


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


def test_openapi_multipart_schemas_and_subscription_contract() -> None:
    """All 4 multipart routes expose multipart/form-data; SubscriptionResponse matches DB."""
    schema = app.openapi()
    for path, method in (
        ("/api/v1/companies/{company_id}/contracts", "post"),
        ("/api/v1/companies/{company_id}/contracts/{contract_id}", "patch"),
        ("/api/v1/purchases", "post"),
        ("/api/v1/purchases/{purchase_id}", "patch"),
    ):
        req_body = schema["paths"][path][method]["requestBody"]
        assert "multipart/form-data" in req_body["content"]

    sub_props = schema["components"]["schemas"]["SubscriptionResponse"]["properties"]
    assert {"monthly_amount", "currency", "device_code", "device_model", "truck_plate"} <= set(
        sub_props.keys()
    )


def test_filename_sanitization_long_names_and_windows_paths() -> None:
    """Long filenames preserve .pdf within 120 chars; Windows backslashes are stripped."""
    long_name = ("a" * 150) + ".pdf"
    safe = sanitize_download_filename(long_name)
    assert len(safe) <= 120
    assert safe.endswith(".pdf")

    assert sanitize_download_filename(".pdf", fallback="contract.pdf") == "contract.pdf"
    assert sanitize_download_filename("   ", fallback="receipt.pdf") == "receipt.pdf"
    assert sanitize_original_name(r"C:\Users\admin\Desktop\signed.pdf") == "signed.pdf"
    assert sanitize_original_name("../../etc/passwd") == "passwd"


def test_unauthenticated_401_and_bearer_auth_gating(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Protected routes return 401 when signed out; Bearer auth works only when enabled."""
    for url in (
        "/api/v1/companies",
        "/api/v1/purchases",
        "/api/v1/devices",
        "/api/v1/activity-log",
    ):
        resp = client.get(url)
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "UNAUTHENTICATED"

    monkeypatch.setattr("sys.stdin", io.StringIO("StrongPass123\n"))
    assert (
        cli.main(
            [
                "create-admin",
                "--email",
                "bearer@maatora.com",
                "--full-name",
                "Bearer Admin",
                "--password-stdin",
            ]
        )
        == 0
    )
    admin = PostgresAdminRepository(db_session).get_admin_by_email("bearer@maatora.com")
    assert admin is not None
    token, _, _ = create_access_token(admin_id=admin.id)

    # ALLOW_BEARER_AUTH=false (default) rejects Authorization: Bearer.
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code
        == 401
    )

    # ALLOW_BEARER_AUTH=true accepts Bearer and does NOT emit Set-Cookie.
    monkeypatch.setenv("ALLOW_BEARER_AUTH", "true")
    get_settings.cache_clear()
    ok = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    assert "set-cookie" not in {k.lower() for k in ok.headers}


def test_pdf_download_preserves_sliding_cookie_and_malformed_multipart_returns_422(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PDF downloads refresh the sliding cookie on same-origin; malformed multipart is 422."""
    _login_admin(client, monkeypatch)
    today = cairo_today()

    co = client.post(
        "/api/v1/companies",
        json={
            "name": "Cairo Fresh",
            "contract_signed_on": "2026-12-01",
            "contract_starts_on": "2026-12-05",
            "contact_name": "Hossam",
            "contact_phone": "01001234567",
            "contact_email": "h@cairofresh.eg",
            "contact_address": "Giza",
        },
        headers=ORIGIN_HEADERS,
    ).json()
    cid = co["id"]

    # Contract ends_on < starts_on -> 422.
    bad_dates = client.post(
        f"/api/v1/companies/{cid}/contracts",
        data={
            "number": "C-BAD",
            "contractor_name": "Ali",
            "signed_on": "2026-12-01",
            "starts_on": "2026-12-10",
            "ends_on": "2026-12-05",
        },
        files={"pdf": ("c.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert bad_dates.status_code == 422

    # Valid contract with 150-char filename -> download preserves .pdf AND refreshes Set-Cookie.
    long_pdf_name = ("contract_" * 18) + ".pdf"
    c_resp = client.post(
        f"/api/v1/companies/{cid}/contracts",
        data={
            "number": "C-OK",
            "contractor_name": "Ali",
            "signed_on": "2026-12-01",
            "starts_on": "2026-12-05",
        },
        files={"pdf": (long_pdf_name, VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert c_resp.status_code == 201
    contract_id = c_resp.json()["id"]

    pdf_ok = client.get(
        f"/api/v1/companies/{cid}/contracts/{contract_id}/pdf",
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert pdf_ok.status_code == 200
    assert "maatora_access_token=" in pdf_ok.headers.get("set-cookie", "")
    assert pdf_ok.headers["content-disposition"].endswith('.pdf"')

    # Cross-site PDF GET does not refresh the cookie.
    pdf_cross = client.get(
        f"/api/v1/companies/{cid}/contracts/{contract_id}/pdf",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert pdf_cross.status_code == 200
    assert "set-cookie" not in {k.lower() for k in pdf_cross.headers}

    # Malformed multipart boundary returns 422 VALIDATION_FAILED (never 400 INTERNAL_ERROR).
    malformed = client.post(
        "/api/v1/purchases",
        content=b"--broken-multipart",
        headers={
            **ORIGIN_HEADERS,
            "Content-Type": "multipart/form-data",
        },
    )
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "VALIDATION_FAILED"

    # Empty browser <input type="file"> part (filename="", octet-stream, 0 bytes) succeeds!
    empty_file_resp = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": today.isoformat(),
            "model": "MT-EmptyFile",
            "quantity": "2",
            "bought_by": "Omar",
            "received_by": "Ali",
        },
        files={"receipt": ("", b"", "application/octet-stream")},
        headers=ORIGIN_HEADERS,
    )
    assert empty_file_resp.status_code == 201
    assert empty_file_resp.json()["receipt_file_id"] is None


def test_purchase_patch_orphan_cleanup_clear_optionals_and_device_edge_cases(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PATCH orphan cleanup on 409, clearing optionals, receipt refresh, transition guards."""
    _login_admin(client, monkeypatch)
    today = cairo_today()
    upload_dir: Path = get_settings().upload_dir

    p_resp = client.post(
        "/api/v1/purchases",
        data={
            "purchased_on": (today - timedelta(days=5)).isoformat(),
            "model": "MT-100%_Edge",
            "quantity": "2",
            "bought_by": "Omar",
            "received_by": "Ali",
            "supplier": "Initial Supplier",
            "total_cost": "500.00",
        },
        files={"receipt": ("r1.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert p_resp.status_code == 201
    pid = p_resp.json()["id"]

    # Receipt download refreshes sliding cookie.
    rcpt = client.get(f"/api/v1/purchases/{pid}/receipt", headers={"Sec-Fetch-Site": "same-origin"})
    assert rcpt.status_code == 200
    assert "maatora_access_token=" in rcpt.headers.get("set-cookie", "")

    # Clear optional supplier and total_cost via "" and keep version updated (1 -> 2).
    cleared = client.patch(
        f"/api/v1/purchases/{pid}",
        data={"version": "1", "supplier": "", "total_cost": ""},
        files={"receipt": ("", b"", "application/octet-stream")},
        headers=ORIGIN_HEADERS,
    )
    assert cleared.status_code == 200
    assert cleared.json()["supplier"] is None
    assert cleared.json()["total_cost"] is None
    assert cleared.json()["version"] == 2

    # Stale version (1) with replacement PDF returns 409 EDIT_CONFLICT and removes orphan file.
    files_before = set(upload_dir.iterdir())
    stale_patch = client.patch(
        f"/api/v1/purchases/{pid}",
        data={"version": "1", "supplier": "Stale"},
        files={"receipt": ("orphan.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert stale_patch.status_code == 409
    assert stale_patch.json()["error"]["code"] == "EDIT_CONFLICT"
    assert set(upload_dir.iterdir()) == files_before

    # .docx MIME type and 0-byte PDF are rejected with 422 NOT_A_PDF.
    for fname, content, ctype in (
        (
            "doc.docx",
            b"PK\x03\x04...",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("empty.pdf", b"", "application/pdf"),
    ):
        bad = client.patch(
            f"/api/v1/purchases/{pid}",
            data={"version": "2"},
            files={"receipt": (fname, content, ctype)},
            headers=ORIGIN_HEADERS,
        )
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "NOT_A_PDF"

    # Search purchases with literal %_ matches MT-100%_Edge cleanly.
    assert client.get("/api/v1/purchases", params={"search": "100%_Edge"}).json()["total"] == 1
    assert client.get(f"/api/v1/purchases/{pid}").status_code == 200

    # Register device and test invalid state transitions & fault_on < purchased_on.
    dev = client.post(
        "/api/v1/devices",
        json={"purchase_id": pid, "code": "DEV-100%_A", "serial_number": "SN-EDGE-1"},
        headers=ORIGIN_HEADERS,
    ).json()
    did = dev["id"]
    assert client.get(f"/api/v1/devices/{did}").status_code == 200
    assert client.get("/api/v1/devices", params={"search": "100%_A"}).json()["total"] == 1

    # mark-repaired / restore on in_stock -> 409 INVALID_TRANSITION.
    assert (
        client.post(f"/api/v1/devices/{did}/mark-repaired", headers=ORIGIN_HEADERS).status_code
        == 409
    )
    assert client.post(f"/api/v1/devices/{did}/restore", headers=ORIGIN_HEADERS).status_code == 409

    # fault_on before purchased_on -> 422 VALIDATION_FAILED.
    too_early = client.post(
        f"/api/v1/devices/{did}/mark-fault",
        json={"fault_on": (today - timedelta(days=20)).isoformat(), "fault_note": "Early"},
        headers=ORIGIN_HEADERS,
    )
    assert too_early.status_code == 422


def test_activity_log_extreme_dates_dst_field_loc_and_sign_out(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Extreme dates return 422 with field loc (never 500), Cairo DST works, sign-out logged."""
    admin_id = _login_admin(client, monkeypatch)

    # Extreme dates return 422 with exact field-level loc (not 500 OverflowError).
    for param, value in (("to", "9999-12-31"), ("from", "0001-01-01"), ("from", "not-a-date")):
        r = client.get("/api/v1/activity-log", params={param: value})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "VALIDATION_FAILED"
        assert r.json()["error"]["details"][0]["loc"] == ["query", param]

    # Cairo DST transition day (2026-04-24) and aware ISO-8601 filtering.
    dst_ts = datetime(2026, 4, 24, 10, 0, 0, tzinfo=UTC)
    ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="truck.created",
            record_type="truck",
            record_id="dst-1",
            admin_id=admin_id,
            details={},
        ),
        occurred_at=dst_ts,
    )
    db_session.commit()

    dst_resp = client.get(
        "/api/v1/activity-log",
        params={"action": "truck.created", "from": "2026-04-24", "to": "2026-04-24"},
    )
    assert dst_resp.status_code == 200
    assert [item["record_id"] for item in dst_resp.json()["items"]] == ["dst-1"]

    iso_resp = client.get(
        "/api/v1/activity-log",
        params={
            "action": "truck.created",
            "from": "2026-04-24T09:59:00Z",
            "to": "2026-04-24T10:01:00Z",
        },
    )
    assert iso_resp.status_code == 200
    assert len(iso_resp.json()["items"]) == 1

    # Sign out and sign back in -> auth.signed_out appears in GET /api/v1/activity-log.
    assert client.post("/api/v1/auth/logout", headers=ORIGIN_HEADERS).status_code == 204
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "admin@maatora.com", "password": "StrongPass123"},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 200
    )
    signed_out = client.get("/api/v1/activity-log", params={"action": "auth.signed_out"}).json()
    assert signed_out["total"] == 1


def test_service_rollback_keeps_session_reusable_and_check_violation_is_422(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failing service rolls back cleanly; DB CheckViolation translates to ValidationFailedError."""
    monkeypatch.setattr("sys.stdin", io.StringIO("StrongPass123\n"))
    assert (
        cli.main(
            [
                "create-admin",
                "--email",
                "svc@maatora.com",
                "--full-name",
                "Svc Admin",
                "--password-stdin",
            ]
        )
        == 0
    )
    admin = PostgresAdminRepository(db_session).get_admin_by_email("svc@maatora.com")
    assert admin is not None

    payload = CompanyCreate(
        name="Unique Co",
        contract_signed_on=cairo_today(),
        contract_starts_on=cairo_today(),
        contact_name="Nadia",
        contact_phone="01001234567",
        contact_email="n@unique.eg",
        contact_address="Alexandria",
    )
    first = ServiceContainer.postgres(db_session).companies.create_company(
        payload=payload, admin_id=admin.id
    )

    # Duplicate raises AlreadyExistsError and rolls back db_session cleanly.
    with pytest.raises(AlreadyExistsError):
        ServiceContainer.postgres(db_session).companies.create_company(
            payload=payload, admin_id=admin.id
        )

    # Same db_session immediately works for the next query/mutation without manual rollback.
    fetched = ServiceContainer.postgres(db_session).companies.get_company(company_id=first.id)
    assert fetched.name == "Unique Co"

    # Direct repository CheckViolation translates to 422 ValidationFailedError.
    with pytest.raises(ValidationFailedError):
        PostgresCompanyRepository(db_session).create_company(
            name="",  # violates companies_name_check
            contract_signed_on=cairo_today(),
            contract_starts_on=cairo_today(),
            contact_name="Nadia",
            contact_phone="+201001234567",
            contact_email="bad@unique.eg",
            contact_address="Alexandria",
            is_active=True,
        )
    db_session.rollback()


@pytest.mark.anyio
async def test_asgi_split_cookie_frames_and_duplicate_origin_rejection() -> None:
    """HTTP/2 split Cookie headers pass upload pre-auth; duplicate Origin headers get 403."""
    import re

    reached = False

    async def dummy_app(_scope: object, _receive: object, send: object) -> None:
        nonlocal reached
        reached = True
        await send({"type": "http.response.start", "status": 200, "headers": []})  # type: ignore[operator]
        await send({"type": "http.response.body", "body": b"ok"})  # type: ignore[operator]

    # 1. Split Cookie headers (RFC 9113) pass BodySizeAndUploadAuthMiddleware.
    upload_mw = BodySizeAndUploadAuthMiddleware(
        dummy_app, upload_routes=(("POST", re.compile(r"^/api/v1/purchases$")),)
    )
    statuses: list[int] = []

    async def capture_send(msg: dict[str, object]) -> None:
        if msg["type"] == "http.response.start":
            statuses.append(int(str(msg["status"])))

    async def empty_receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    split_scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/purchases",
        "headers": [
            (b"cookie", b"other=1"),
            (b"cookie", b"maatora_access_token=abc.def.ghi"),
        ],
    }
    await upload_mw(split_scope, empty_receive, capture_send)  # type: ignore[arg-type]
    assert reached is True
    assert statuses == [200]

    # 2. Duplicate Origin headers are rejected with 403 BAD_ORIGIN.
    csrf_mw = CsrfOriginMiddleware(dummy_app)
    csrf_statuses: list[int] = []

    async def capture_csrf(msg: dict[str, object]) -> None:
        if msg["type"] == "http.response.start":
            csrf_statuses.append(int(str(msg["status"])))

    dup_origin_scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": [
            (b"origin", b"http://localhost:5173"),
            (b"origin", b"https://evil.example"),
        ],
    }
    await csrf_mw(dup_origin_scope, empty_receive, capture_csrf)  # type: ignore[arg-type]
    assert csrf_statuses == [403]


def test_alembic_version_is_read_only_for_maatora_app(db_session: Session) -> None:
    """maatora_app can SELECT alembic_version but cannot mutate or delete it."""
    assert db_session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    with pytest.raises(DBAPIError):
        db_session.execute(text("DELETE FROM alembic_version"))
    db_session.rollback()
