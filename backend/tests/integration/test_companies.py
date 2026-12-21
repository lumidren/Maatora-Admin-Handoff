"""Real-PostgreSQL tests for T004: companies, contracts, PDF upload/download, and subscriptions."""

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.core.settings import get_settings
from app.repositories.postgres import PostgresActivityRepository
from app.services.container import ServiceContainer

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"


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


def _company_payload(
    *,
    name: str = "Nile Cold Logistics",
    is_active: bool = True,
    contact_email: str = "ops@nilecold.eg",
    contact_phone: str = "01001234567",
) -> dict[str, object]:
    return {
        "name": name,
        "contract_signed_on": "2026-12-01",
        "contract_starts_on": "2026-12-10",
        "contact_name": "Karim Hassan",
        "contact_phone": contact_phone,
        "contact_email": contact_email,
        "contact_address": "14 Corniche El Nil, Cairo, Egypt",
        "is_active": is_active,
    }


def test_create_company_validation_uniqueness_and_no_delete(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Create normalizes EG phone & email, blocks blank email/duplicate name, forbids DELETE."""
    _login_admin(client, monkeypatch)

    # Empty email is refused (422).
    bad_resp = client.post(
        "/api/v1/companies",
        json=_company_payload(contact_email=""),
        headers=ORIGIN_HEADERS,
    )
    assert bad_resp.status_code == 422
    assert bad_resp.json()["error"]["code"] == "VALIDATION_FAILED"

    # Valid company without a contract succeeds and normalizes phone to E.164.
    create_resp = client.post(
        "/api/v1/companies",
        json=_company_payload(contact_phone="0100 123 4567", contact_email="OPS@NileCold.EG"),
        headers=ORIGIN_HEADERS,
    )
    assert create_resp.status_code == 201
    company = create_resp.json()
    assert company["contact_phone"] == "+201001234567"
    assert company["contact_email"] == "ops@nilecold.eg"
    assert company["version"] == 1

    # Duplicate company name ignoring case returns 409 ALREADY_EXISTS.
    dup_resp = client.post(
        "/api/v1/companies",
        json=_company_payload(name="  nile COLD logistics  "),
        headers=ORIGIN_HEADERS,
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "ALREADY_EXISTS"

    # No DELETE route on companies (405 METHOD_NOT_ALLOWED).
    del_resp = client.delete(f"/api/v1/companies/{company['id']}", headers=ORIGIN_HEADERS)
    assert del_resp.status_code == 405
    assert del_resp.json()["error"]["code"] == "METHOD_NOT_ALLOWED"

    # maatora_app has no DELETE grant on companies, contracts, or stored_files.
    for table in ("companies", "contracts", "stored_files"):
        with pytest.raises(DBAPIError):
            db_session.execute(text(f"DELETE FROM {table}"))
        db_session.rollback()


def test_list_sorting_pagination_status_filter_and_contractor_search_no_duplicates(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Active-first A-Z sort, 25/page pagination (26th on page 2), and duplicate-free search."""
    _login_admin(client, monkeypatch)

    # Create 25 Active companies + 1 Inactive company (26 total).
    created_ids: dict[str, int] = {}
    for idx in range(1, 26):
        name = f"Active Co {idx:02d}"
        resp = client.post(
            "/api/v1/companies",
            json=_company_payload(name=name, is_active=True),
            headers=ORIGIN_HEADERS,
        )
        assert resp.status_code == 201
        created_ids[name] = resp.json()["id"]

    inactive_resp = client.post(
        "/api/v1/companies",
        json=_company_payload(name="AAA Inactive First Alphabetically", is_active=False),
        headers=ORIGIN_HEADERS,
    )
    assert inactive_resp.status_code == 201

    # Page 1 has 25 Active companies; Inactive company is pushed to Page 2 despite "AAA".
    page1 = client.get("/api/v1/companies?page=1&page_size=25")
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total"] == 26
    assert len(body1["items"]) == 25
    assert all(item["is_active"] is True for item in body1["items"])
    assert body1["items"][0]["name"] == "Active Co 01"
    assert body1["items"][0]["trucks_count"] == 0

    page2 = client.get("/api/v1/companies?page=2&page_size=25")
    assert page2.status_code == 200
    body2 = page2.json()
    assert len(body2["items"]) == 1
    assert body2["items"][0]["name"] == "AAA Inactive First Alphabetically"

    # Filter by status=inactive.
    inact_list = client.get("/api/v1/companies?status=inactive")
    assert inact_list.status_code == 200
    assert inact_list.json()["total"] == 1

    # Add TWO contracts with the same signatory to Active Co 01 -> search returns 1 row, not 2.
    co_id = created_ids["Active Co 01"]
    for num in ("CTR-100", "CTR-200"):
        r = client.post(
            f"/api/v1/companies/{co_id}/contracts",
            data={
                "number": num,
                "contractor_name": "Mona 100%_Signatory",
                "signed_on": "2026-12-05",
                "starts_on": "2026-12-10",
            },
            files={"pdf": ("signed.pdf", VALID_PDF_BYTES, "application/pdf")},
            headers=ORIGIN_HEADERS,
        )
        assert r.status_code == 201

    search_resp = client.get("/api/v1/companies", params={"search": "100%_Signatory"})
    assert search_resp.status_code == 200
    search_body = search_resp.json()
    assert search_body["total"] == 1
    assert len(search_body["items"]) == 1
    assert search_body["items"][0]["id"] == co_id

    # Literal '%' must NOT act as wildcard matching unrelated companies.
    wildcard_resp = client.get("/api/v1/companies", params={"search": "___%"})
    assert wildcard_resp.status_code == 200
    assert wildcard_resp.json()["total"] == 0


def test_patch_optimistic_locking_inactive_editable_and_activity_log_diffs(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Toggle Inactive, edit while Inactive, 409 EDIT_CONFLICT on stale version, diff logged."""
    _login_admin(client, monkeypatch)

    created = client.post(
        "/api/v1/companies",
        json=_company_payload(name="Delta Cold"),
        headers=ORIGIN_HEADERS,
    ).json()
    cid = created["id"]

    # Unknown company returns 404 "Company not found".
    missing = client.get("/api/v1/companies/999999")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    assert missing.json()["error"]["message"] == "Company not found"

    # Toggle Inactive with partial PATCH {is_active, version}.
    patch1 = client.patch(
        f"/api/v1/companies/{cid}",
        json={"is_active": False, "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert patch1.status_code == 200
    assert patch1.json()["is_active"] is False
    assert patch1.json()["version"] == 2

    # Stale version (1) returns 409 EDIT_CONFLICT without modifying the record.
    stale = client.patch(
        f"/api/v1/companies/{cid}",
        json={"name": "Should Not Save", "version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "EDIT_CONFLICT"

    # Still editable while Inactive using current version (2).
    patch2 = client.patch(
        f"/api/v1/companies/{cid}",
        json={"name": "Delta Cold Group", "contact_name": "Karim Hassan", "version": 2},
        headers=ORIGIN_HEADERS,
    )
    assert patch2.status_code == 200
    assert patch2.json()["name"] == "Delta Cold Group"
    assert patch2.json()["version"] == 3

    # Verify activity_log diffs exclude unchanged fields (contact_name was unchanged in patch2).
    updated_entries = [
        r
        for r in PostgresActivityRepository(db_session).iter_entries_ordered()
        if r.action == "company.updated"
    ]
    assert len(updated_entries) == 2
    assert updated_entries[0].details["changes"] == {"is_active": {"old": True, "new": False}}
    assert updated_entries[1].details["changes"] == {
        "name": {"old": "Delta Cold", "new": "Delta Cold Group"}
    }
    assert ServiceContainer.postgres(db_session).activity.verify_log_chain().ok is True


def test_contracts_pdf_upload_download_headers_cleanup_and_subscriptions(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contracts sort newest-first, PDFs stream inline with hardened headers, bad uploads fail."""
    _login_admin(client, monkeypatch)
    upload_dir: Path = get_settings().upload_dir

    co_a = client.post(
        "/api/v1/companies", json=_company_payload(name="Alpha Co"), headers=ORIGIN_HEADERS
    ).json()["id"]
    co_b = client.post(
        "/api/v1/companies", json=_company_payload(name="Beta Co"), headers=ORIGIN_HEADERS
    ).json()["id"]

    # Unknown company fails 404 before writing any file to disk.
    unknown_upload = client.post(
        "/api/v1/companies/999999/contracts",
        data={
            "number": "C-01",
            "contractor_name": "Ali",
            "signed_on": "2026-12-01",
            "starts_on": "2026-12-02",
        },
        files={"pdf": ("c.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert unknown_upload.status_code == 404
    assert not upload_dir.exists() or list(upload_dir.iterdir()) == []

    # Missing PDF -> 422 VALIDATION_FAILED.
    missing_pdf = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-01",
            "contractor_name": "Ali",
            "signed_on": "2026-12-01",
            "starts_on": "2026-12-02",
        },
        headers=ORIGIN_HEADERS,
    )
    assert missing_pdf.status_code == 422

    # Unexpected extra multipart form field -> 422 VALIDATION_FAILED.
    extra_field = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-01",
            "contractor_name": "Ali",
            "signed_on": "2026-12-01",
            "starts_on": "2026-12-02",
            "evil_extra": "1",
        },
        files={"pdf": ("c.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert extra_field.status_code == 422

    # Non-PDF (wrong content-type or wrong magic bytes or empty) -> 422 NOT_A_PDF.
    bad_magic = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-01",
            "contractor_name": "Ali",
            "signed_on": "2026-12-01",
            "starts_on": "2026-12-02",
        },
        files={"pdf": ("fake.pdf", b"NOT_A_PDF_FILE", "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert bad_magic.status_code == 422
    assert bad_magic.json()["error"]["code"] == "NOT_A_PDF"

    # > 10 MB PDF -> 413 FILE_TOO_LARGE.
    oversized = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-BIG",
            "contractor_name": "Ali",
            "signed_on": "2026-12-01",
            "starts_on": "2026-12-02",
        },
        files={"pdf": ("big.pdf", b"%PDF-" + (b"0" * (10_485_760 + 10)), "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert not upload_dir.exists() or list(upload_dir.iterdir()) == []

    # Add two valid contracts to Company A (older then newer).
    c1 = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-2025-01",
            "contractor_name": "Ali Older",
            "signed_on": "2025-11-01",
            "starts_on": "2025-11-10",
            "ends_on": "2026-11-10",
        },
        files={"pdf": ("old contract (2025).pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert c1.status_code == 201

    c2 = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-2026-02",
            "contractor_name": "Sara Newer",
            "signed_on": "2026-12-01",
            "starts_on": "2026-12-10",
        },
        files={"pdf": ("new_contract.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert c2.status_code == 201
    c2_id = c2.json()["id"]

    # Duplicate contract number within Company A -> 409 ALREADY_EXISTS and no orphan file left.
    files_before = set(upload_dir.iterdir())
    dup_contract = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-2026-02",
            "contractor_name": "Duplicate",
            "signed_on": "2026-12-02",
            "starts_on": "2026-12-12",
        },
        files={"pdf": ("dup.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert dup_contract.status_code == 409
    assert dup_contract.json()["error"]["code"] == "ALREADY_EXISTS"
    assert set(upload_dir.iterdir()) == files_before

    # List contracts returns newest first.
    listed = client.get(f"/api/v1/companies/{co_a}/contracts")
    assert listed.status_code == 200
    assert [item["number"] for item in listed.json()["items"]] == ["C-2026-02", "C-2025-01"]

    # Stream PDF inline with hardened security headers.
    pdf_resp = client.get(f"/api/v1/companies/{co_a}/contracts/{c2_id}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.headers["content-disposition"] == 'inline; filename="new_contract.pdf"'
    assert pdf_resp.headers["x-content-type-options"] == "nosniff"
    assert "object-src 'self'" in pdf_resp.headers["content-security-policy"]
    assert pdf_resp.headers["cross-origin-resource-policy"] == "same-origin"
    assert pdf_resp.headers["referrer-policy"] == "no-referrer"
    assert pdf_resp.headers["cache-control"] == "no-store"
    assert pdf_resp.content == VALID_PDF_BYTES

    # Cross-company PDF access returns 404 NOT_FOUND.
    cross_resp = client.get(f"/api/v1/companies/{co_b}/contracts/{c2_id}/pdf")
    assert cross_resp.status_code == 404

    # Read-only subscriptions endpoint returns empty list for existing company, 404 for missing.
    subs_ok = client.get(f"/api/v1/companies/{co_a}/subscriptions")
    assert subs_ok.status_code == 200
    assert subs_ok.json() == {"items": [], "total": 0, "page": 1, "page_size": 25}
    assert client.get("/api/v1/companies/999999/subscriptions").status_code == 404

    assert ServiceContainer.postgres(db_session).activity.verify_log_chain().ok is True


def test_patch_contract_optimistic_locking_pdf_replacement_and_guards(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PATCH contract edits metadata/PDF with version lock, preserves old file, logs diff."""
    _login_admin(client, monkeypatch)
    upload_dir: Path = get_settings().upload_dir

    co_a = client.post(
        "/api/v1/companies", json=_company_payload(name="Patch Alpha"), headers=ORIGIN_HEADERS
    ).json()["id"]
    co_b = client.post(
        "/api/v1/companies", json=_company_payload(name="Patch Beta"), headers=ORIGIN_HEADERS
    ).json()["id"]

    c1 = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-EDIT-1",
            "contractor_name": "Original Signer",
            "signed_on": "2026-11-01",
            "starts_on": "2026-11-10",
            "ends_on": "2027-11-10",
        },
        files={"pdf": ("v1.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    ).json()
    c2 = client.post(
        f"/api/v1/companies/{co_a}/contracts",
        data={
            "number": "C-EDIT-2",
            "contractor_name": "Second Signer",
            "signed_on": "2026-11-02",
            "starts_on": "2026-11-12",
        },
        files={"pdf": ("v2.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    ).json()
    c1_id = c1["id"]
    original_pdf_id = c1["pdf_file_id"]

    # No DELETE route on contracts (405 METHOD_NOT_ALLOWED).
    del_resp = client.delete(
        f"/api/v1/companies/{co_a}/contracts/{c1_id}",
        headers=ORIGIN_HEADERS,
    )
    assert del_resp.status_code == 405
    assert del_resp.json()["error"]["code"] == "METHOD_NOT_ALLOWED"

    # Edit metadata (clear ends_on, keep signed_on) + replace PDF > 1 MB (tests UPLOAD_ROUTES).
    large_pdf_bytes = b"%PDF-1.4\n" + (b"A" * 1_200_000) + b"\n%%EOF\n"
    patch1 = client.patch(
        f"/api/v1/companies/{co_a}/contracts/{c1_id}",
        data={
            "version": "1",
            "number": "C-EDIT-1A",
            "contractor_name": "Updated Signer",
            "signed_on": "2026-11-01",
            "ends_on": "",
        },
        files={"pdf": ("amended.pdf", large_pdf_bytes, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert patch1.status_code == 200
    body1 = patch1.json()
    assert body1["version"] == 2
    assert body1["number"] == "C-EDIT-1A"
    assert body1["contractor_name"] == "Updated Signer"
    assert body1["ends_on"] is None
    assert body1["pdf_file_id"] != original_pdf_id
    assert body1["pdf_original_name"] == "amended.pdf"
    assert body1["pdf_size_bytes"] == len(large_pdf_bytes)

    # Prior stored_files row is preserved as history; GET .../pdf serves the new PDF.
    old_exists = db_session.execute(
        text("SELECT 1 FROM stored_files WHERE id = :fid"),
        {"fid": original_pdf_id},
    ).scalar_one_or_none()
    assert old_exists == 1
    pdf_dl = client.get(f"/api/v1/companies/{co_a}/contracts/{c1_id}/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.headers["content-disposition"] == 'inline; filename="amended.pdf"'
    assert pdf_dl.content == large_pdf_bytes

    # Empty browser <input type="file"> keeps existing pdf_file_id and bumps version 2 -> 3.
    patch2 = client.patch(
        f"/api/v1/companies/{co_a}/contracts/{c1_id}",
        data={"version": "2", "contractor_name": "Final Signer"},
        files={"pdf": ("", b"", "application/octet-stream")},
        headers=ORIGIN_HEADERS,
    )
    assert patch2.status_code == 200
    assert patch2.json()["version"] == 3
    assert patch2.json()["pdf_file_id"] == body1["pdf_file_id"]

    files_before = set(upload_dir.iterdir())

    # Cross-company PATCH -> 404 NOT_FOUND without writing any file to disk.
    cross_patch = client.patch(
        f"/api/v1/companies/{co_b}/contracts/{c1_id}",
        data={"version": "3", "contractor_name": "Hijack"},
        files={"pdf": ("cross.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert cross_patch.status_code == 404
    assert cross_patch.json()["error"]["code"] == "NOT_FOUND"
    assert set(upload_dir.iterdir()) == files_before

    # Stale version -> 409 EDIT_CONFLICT + orphan PDF cleaned up.
    stale_patch = client.patch(
        f"/api/v1/companies/{co_a}/contracts/{c1_id}",
        data={"version": "1", "contractor_name": "Stale"},
        files={"pdf": ("stale.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert stale_patch.status_code == 409
    assert stale_patch.json()["error"]["code"] == "EDIT_CONFLICT"
    assert set(upload_dir.iterdir()) == files_before

    # Duplicate number within same company -> 409 ALREADY_EXISTS + orphan PDF cleaned up.
    dup_patch = client.patch(
        f"/api/v1/companies/{co_a}/contracts/{c1_id}",
        data={"version": "3", "number": c2["number"]},
        files={"pdf": ("dup.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert dup_patch.status_code == 409
    assert dup_patch.json()["error"]["code"] == "ALREADY_EXISTS"
    assert set(upload_dir.iterdir()) == files_before

    # Partial PATCH making ends_on < existing starts_on -> 422 VALIDATION_FAILED + orphan cleaned.
    bad_dates = client.patch(
        f"/api/v1/companies/{co_a}/contracts/{c1_id}",
        data={"version": "3", "ends_on": "2026-11-01"},
        files={"pdf": ("bad_date.pdf", VALID_PDF_BYTES, "application/pdf")},
        headers=ORIGIN_HEADERS,
    )
    assert bad_dates.status_code == 422
    assert bad_dates.json()["error"]["code"] == "VALIDATION_FAILED"
    assert set(upload_dir.iterdir()) == files_before

    # Unexpected extra form field -> 422 VALIDATION_FAILED.
    extra = client.patch(
        f"/api/v1/companies/{co_a}/contracts/{c1_id}",
        data={"version": "3", "unexpected_field": "x"},
        headers=ORIGIN_HEADERS,
    )
    assert extra.status_code == 422
    assert extra.json()["error"]["code"] == "VALIDATION_FAILED"

    # Activity log recorded contract.updated diffs excluding unchanged signed_on.
    updated_entries = [
        r
        for r in PostgresActivityRepository(db_session).iter_entries_ordered()
        if r.action == "contract.updated"
    ]
    assert len(updated_entries) == 2
    first_changes = updated_entries[0].details["changes"]
    assert "signed_on" not in first_changes
    assert first_changes["number"] == {"old": "C-EDIT-1", "new": "C-EDIT-1A"}
    assert first_changes["contractor_name"] == {"old": "Original Signer", "new": "Updated Signer"}
    assert first_changes["ends_on"] == {"old": "2027-11-10", "new": None}
    assert first_changes["pdf_file_id"] == {"old": original_pdf_id, "new": body1["pdf_file_id"]}
    assert updated_entries[1].details["changes"] == {
        "contractor_name": {"old": "Updated Signer", "new": "Final Signer"}
    }
    assert ServiceContainer.postgres(db_session).activity.verify_log_chain().ok is True
