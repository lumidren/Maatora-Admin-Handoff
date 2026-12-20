"""Scaffolding verification tests for T001 (settings, DB, middlewares, error envelopes, CLI)."""

import logging
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import APIRouter, Request, Response
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.errors import ErrorCode
from app.core.settings import Settings, get_settings
from app.main import MAX_JSON_BODY_BYTES, MAX_UPLOAD_BODY_BYTES, create_app
from app.repositories.query_utils import escape_ilike
from app.schemas.base import BaseInputSchema, PaginationParams

VALID_ORIGIN = "http://localhost:5173"
VALID_DB_URL = "postgresql+psycopg://maatora_app:pw@localhost:5432/maatora_test"
VALID_SECRET = "a-real-random-jwt-secret-with-more-than-32-bytes-0123456789"


def test_settings_ignores_extra_env_vars_and_excludes_migration_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                f"DATABASE_URL={VALID_DB_URL}",
                "MIGRATION_DATABASE_URL=postgresql+psycopg://maatora_owner:pw@localhost:5432/maatora_dev",
                f"TEST_DATABASE_URL={VALID_DB_URL}",
                "TEST_MIGRATION_DATABASE_URL=postgresql+psycopg://maatora_owner:pw@localhost:5432/maatora_test",
                f"JWT_SECRET_KEY={VALID_SECRET}",
            ]
        ),
        encoding="utf-8",
    )

    loaded = Settings(_env_file=env_file)  # type: ignore[call-arg]
    assert not hasattr(loaded, "migration_database_url")
    assert loaded.database_url is not None
    assert loaded.database_url.get_secret_value() == VALID_DB_URL
    assert "pw" not in repr(loaded.database_url)
    assert VALID_SECRET not in repr(loaded.jwt_secret_key)


@pytest.mark.parametrize(
    "bad_secret",
    [
        "short-secret-under-32-bytes",
        "replace-with-at-least-32-random-bytes-secret",
        "CHANGE_ME_super_long_placeholder_secret_value_123456",
    ],
)
def test_settings_rejects_weak_or_placeholder_secret_without_echoing_value(
    bad_secret: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"DATABASE_URL={VALID_DB_URL}\nJWT_SECRET_KEY={bad_secret}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=env_file)  # type: ignore[call-arg]
    assert bad_secret not in str(exc_info.value)


def test_settings_warns_when_allow_bearer_auth_enabled(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("ALLOW_BEARER_AUTH", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"DATABASE_URL={VALID_DB_URL}\nJWT_SECRET_KEY={VALID_SECRET}\nALLOW_BEARER_AUTH=true\n",
        encoding="utf-8",
    )
    with caplog.at_level(logging.WARNING, logger="maatora.security"):
        loaded = Settings(_env_file=env_file)  # type: ignore[call-arg]
    assert loaded.allow_bearer_auth is True
    assert any("ALLOW_BEARER_AUTH=true" in record.message for record in caplog.records)


def test_escape_ilike_escapes_backslash_percent_and_underscore() -> None:
    assert escape_ilike(r"100% _test\path") == r"100\% \_test\\path"


def test_base_input_schema_strips_whitespace_and_bidi_overrides_and_forbids_extras() -> None:
    class SampleInput(BaseInputSchema):
        name: str

    parsed = SampleInput(name="  \u202eMaatora\u2066 Logistics\u202c  ")
    assert parsed.name == "Maatora Logistics"

    with pytest.raises(ValidationError):
        SampleInput(name="Ok", unexpected="nope")  # type: ignore[call-arg]


def test_pagination_params_bounds() -> None:
    params = PaginationParams(page=1, page_size=25, search="  cairo  ")
    assert params.search == "cairo"

    with pytest.raises(ValidationError):
        PaginationParams(page=0)
    with pytest.raises(ValidationError):
        PaginationParams(page_size=101)
    with pytest.raises(ValidationError):
        PaginationParams(search="x" * 101)


def test_settings_repo_backend_defaults_to_inmemory_and_requires_db_url_for_postgres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REPO_BACKEND", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    env_inmem = tmp_path / "inmem.env"
    env_inmem.write_text(f"JWT_SECRET_KEY={VALID_SECRET}\n", encoding="utf-8")
    loaded_inmem = Settings(_env_file=env_inmem)  # type: ignore[call-arg]
    assert loaded_inmem.repo_backend == "inmemory"
    assert loaded_inmem.database_url is None

    env_pg_missing = tmp_path / "pg_missing.env"
    env_pg_missing.write_text(
        f"REPO_BACKEND=postgres\nJWT_SECRET_KEY={VALID_SECRET}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="DATABASE_URL is required"):
        Settings(_env_file=env_pg_missing)  # type: ignore[call-arg]


def test_openapi_serves_200_with_security_headers_and_error_codes(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["content-security-policy"] == (
        "default-src 'none'; frame-ancestors 'none'"
    )

    body = response.json()
    error_code_enum = set(body["components"]["schemas"]["ErrorCode"]["enum"])
    assert error_code_enum == {code.value for code in ErrorCode}


def test_404_and_405_return_uniform_error_envelope(client: TestClient) -> None:
    not_found = client.get("/api/v1/does-not-exist")
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == ErrorCode.NOT_FOUND.value

    method_not_allowed = client.delete("/openapi.json", headers={"Origin": VALID_ORIGIN})
    assert method_not_allowed.status_code == 405
    assert method_not_allowed.json()["error"]["code"] == ErrorCode.METHOD_NOT_ALLOWED.value


def test_csrf_origin_and_referer_guard(client: TestClient) -> None:
    missing = client.post("/api/v1/nonexistent")
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == ErrorCode.BAD_ORIGIN.value
    assert missing.headers["x-frame-options"] == "DENY"

    bad_origin = client.post("/api/v1/nonexistent", headers={"Origin": "http://evil.example"})
    assert bad_origin.status_code == 403
    assert bad_origin.json()["error"]["code"] == ErrorCode.BAD_ORIGIN.value

    spoofed_referer = client.post(
        "/api/v1/nonexistent",
        headers={"Referer": "http://localhost:5173.evil.com/companies"},
    )
    assert spoofed_referer.status_code == 403
    assert spoofed_referer.json()["error"]["code"] == ErrorCode.BAD_ORIGIN.value

    valid_referer = client.post(
        "/api/v1/nonexistent",
        headers={"Referer": "http://localhost:5173/companies"},
    )
    assert valid_referer.status_code == 404
    assert valid_referer.json()["error"]["code"] == ErrorCode.NOT_FOUND.value


def test_422_strips_input_values_500_hides_tracebacks_and_pdf_csp_is_preserved() -> None:
    test_app = create_app()
    router = APIRouter()

    class SecretPayload(BaseInputSchema):
        age: int
        password: str

    @router.post("/test/validate")
    def validate_endpoint(payload: SecretPayload) -> dict[str, int]:
        return {"age": payload.age}

    @router.get("/test/boom")
    def boom_endpoint() -> None:
        raise RuntimeError("sensitive internal details")

    @router.get("/test/pdf")
    def pdf_endpoint() -> Response:
        return Response(
            content=b"%PDF-1.4\n",
            media_type="application/pdf",
            headers={
                "Content-Security-Policy": (
                    "default-src 'none'; object-src 'self'; script-src 'none'; "
                    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
                )
            },
        )

    test_app.include_router(router)

    with TestClient(test_app, raise_server_exceptions=False) as tc:
        secret_value = "SuperSecretPassword123!"
        resp_422 = tc.post(
            "/test/validate",
            headers={"Origin": VALID_ORIGIN},
            json={"age": "not-an-int", "password": secret_value},
        )
        assert resp_422.status_code == 422
        assert resp_422.json()["error"]["code"] == ErrorCode.VALIDATION_FAILED.value
        assert secret_value not in resp_422.text
        for detail in resp_422.json()["error"]["details"]:
            assert "input" not in detail

        resp_500 = tc.get("/test/boom")
        assert resp_500.status_code == 500
        assert resp_500.json() == {
            "error": {
                "code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Internal server error",
                "details": None,
            }
        }
        assert "sensitive internal details" not in resp_500.text

        resp_pdf = tc.get("/test/pdf")
        assert resp_pdf.status_code == 200
        assert "object-src 'self'" in resp_pdf.headers["content-security-policy"]
        assert resp_pdf.headers["x-content-type-options"] == "nosniff"


def test_body_size_limit_and_pre_body_upload_auth_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_pattern = re.compile(r"^/test/upload$")
    test_app = create_app(upload_routes=(("POST", upload_pattern),))
    body_read_called = False

    @test_app.post("/test/json")
    async def json_endpoint(request: Request) -> dict[str, int]:
        nonlocal body_read_called
        raw = await request.body()
        body_read_called = True
        return {"size": len(raw)}

    @test_app.post("/test/upload")
    async def upload_endpoint(request: Request) -> dict[str, int]:
        raw = await request.body()
        return {"size": len(raw)}

    with TestClient(test_app) as tc:
        # 1. JSON body over 1 MB rejected upfront via Content-Length
        oversized_json = b"x" * (MAX_JSON_BODY_BYTES + 1)
        resp_big_json = tc.post(
            "/test/json",
            headers={"Origin": VALID_ORIGIN, "Content-Type": "application/json"},
            content=oversized_json,
        )
        assert resp_big_json.status_code == 413
        assert resp_big_json.json()["error"]["code"] == ErrorCode.FILE_TOO_LARGE.value
        assert body_read_called is False

        # 2. Streamed/chunked JSON body without Content-Length aborted mid-stream with 413
        def oversized_chunks() -> Iterator[bytes]:
            chunk = b"a" * 262_144
            for _ in range(5):
                yield chunk

        resp_streamed = tc.post(
            "/test/json",
            headers={"Origin": VALID_ORIGIN, "Content-Type": "application/octet-stream"},
            content=oversized_chunks(),
        )
        assert resp_streamed.status_code == 413
        assert resp_streamed.json()["error"]["code"] == ErrorCode.FILE_TOO_LARGE.value

        # 3. Upload route with bad Origin returns 403 BAD_ORIGIN BEFORE 401/413
        resp_bad_origin_upload = tc.post("/test/upload", content=b"%PDF-1.4")
        assert resp_bad_origin_upload.status_code == 403
        assert resp_bad_origin_upload.json()["error"]["code"] == ErrorCode.BAD_ORIGIN.value

        # 4. Upload route without cookie (and ALLOW_BEARER_AUTH=false) returns 401 pre-body
        resp_unauth = tc.post(
            "/test/upload",
            headers={"Origin": VALID_ORIGIN},
            content=b"%PDF-1.4",
        )
        assert resp_unauth.status_code == 401
        assert resp_unauth.json()["error"]["code"] == ErrorCode.UNAUTHENTICATED.value

        # 5. Upload route with cookie allows normal size, blocks > 10 MB + 64 KB
        resp_ok_upload = tc.post(
            "/test/upload",
            headers={"Origin": VALID_ORIGIN, "Cookie": "maatora_access_token=dummy"},
            content=b"%PDF-1.4",
        )
        assert resp_ok_upload.status_code == 200

        resp_big_upload = tc.post(
            "/test/upload",
            headers={
                "Origin": VALID_ORIGIN,
                "Cookie": "maatora_access_token=dummy",
                "Content-Length": str(MAX_UPLOAD_BODY_BYTES + 1),
            },
            content=b"small",
        )
        assert resp_big_upload.status_code == 413
        assert resp_big_upload.json()["error"]["code"] == ErrorCode.FILE_TOO_LARGE.value

        # 6. Bearer token accepted on upload route ONLY when ALLOW_BEARER_AUTH=true
        monkeypatch.setenv("ALLOW_BEARER_AUTH", "true")
        get_settings.cache_clear()
        resp_bearer_upload = tc.post(
            "/test/upload",
            headers={"Origin": VALID_ORIGIN, "Authorization": "Bearer test-token"},
            content=b"%PDF-1.4",
        )
        assert resp_bearer_upload.status_code == 200


def test_cli_entrypoint_help_exits_zero() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "app.cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "Maatora Admin Dashboard" in result.stdout
