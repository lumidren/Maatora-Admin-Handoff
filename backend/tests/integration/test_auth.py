"""Real-PostgreSQL tests for T003: admin auth, lockout, JWT lifecycle, and admin CLI."""

import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.core.auth import create_access_token
from app.core.database import get_session_factory
from app.core.errors import SessionExpiredError, UnauthenticatedError
from app.core.settings import get_settings
from app.repositories.postgres import PostgresActivityRepository, PostgresAdminRepository
from app.services.container import ServiceContainer, run_cleanup_once

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}


def _create_admin_via_cli(
    monkeypatch: pytest.MonkeyPatch,
    *,
    email: str = "admin@maatora.com",
    full_name: str = "Omar Riad",
    password: str = "StrongPass123",
) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{password}\n"))
    return cli.main(
        [
            "create-admin",
            "--email",
            email,
            "--full-name",
            full_name,
            "--password-stdin",
        ]
    )


def test_cli_create_admin_policy_logging_and_no_delete_grant(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI create-admin enforces full_name + password policy, logs admin.created, blocks DELETE."""
    # Rejects weak passwords (<10 chars, no digit, no letter) and blank full_name.
    for bad_pw in ("Short1", "onlylettersonly", "123456789012"):
        assert _create_admin_via_cli(monkeypatch, password=bad_pw) == 1
        assert "ERROR:" in capsys.readouterr().err

    assert _create_admin_via_cli(monkeypatch, full_name="   ") == 1
    assert "ERROR:" in capsys.readouterr().err

    # Valid creation succeeds and logs admin.created with admin_id=NULL.
    assert _create_admin_via_cli(monkeypatch) == 0
    assert "Created admin" in capsys.readouterr().out

    # Duplicate email is rejected cleanly.
    assert _create_admin_via_cli(monkeypatch, email="ADMIN@MAATORA.COM") == 1
    assert "already exists" in capsys.readouterr().err

    rows = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    assert len(rows) == 1
    assert rows[0].action == "admin.created"
    assert rows[0].admin_id is None
    assert rows[0].details["email"] == "admin@maatora.com"
    assert "password" not in rows[0].details

    # maatora_app has no DELETE grant on admin_users.
    with pytest.raises(DBAPIError):
        db_session.execute(text("DELETE FROM admin_users"))
    db_session.rollback()


def test_unified_401_and_sign_in_failed_logging_for_unknown_wrong_and_deactivated(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown email, wrong/short password, and deactivated admin return identical 401 and log."""
    assert _create_admin_via_cli(monkeypatch, email="active@maatora.com") == 0
    assert _create_admin_via_cli(monkeypatch, email="inactive@maatora.com") == 0
    assert cli.main(["deactivate-admin", "--email", "inactive@maatora.com"]) == 0

    active_admin = PostgresAdminRepository(db_session).get_admin_by_email("active@maatora.com")
    inactive_admin = PostgresAdminRepository(db_session).get_admin_by_email("inactive@maatora.com")
    assert active_admin is not None
    assert inactive_admin is not None

    cases = [
        ("unknown@maatora.com", "StrongPass123", None),
        ("active@maatora.com", "bad", active_admin.id),  # short password still hits service -> 401
        ("inactive@maatora.com", "StrongPass123", inactive_admin.id),
    ]
    for email, pw, _expected_admin_id in cases:
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": pw},
            headers=ORIGIN_HEADERS,
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "UNAUTHENTICATED"
        assert resp.json()["error"]["message"] == "Invalid email or password"

    failed_rows = [
        r
        for r in PostgresActivityRepository(db_session).iter_entries_ordered()
        if r.action == "auth.sign_in_failed"
    ]
    assert len(failed_rows) == 3
    assert [r.admin_id for r in failed_rows] == [None, active_admin.id, inactive_admin.id]
    assert [r.details["email"] for r in failed_rows] == [
        "unknown@maatora.com",
        "active@maatora.com",
        "inactive@maatora.com",
    ]


def test_five_concurrent_wrong_passwords_lock_for_15_minutes_then_reset(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """5 parallel wrong passwords lock for 15 minutes; after cooldown it resets cleanly."""
    assert _create_admin_via_cli(monkeypatch, email="lockme@maatora.com") == 0
    t0 = datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC)

    def _try_wrong_password(_idx: int) -> None:
        session = get_session_factory()()
        try:
            with pytest.raises(UnauthenticatedError, match="Invalid email or password"):
                ServiceContainer.postgres(session).auth.login(
                    email="lockme@maatora.com", password="Wrong12345", now=t0
                )
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(_try_wrong_password, range(5)))

    # 6th attempt with the RIGHT password during the 15-minute window is still refused.
    with pytest.raises(UnauthenticatedError, match="Invalid email or password"):
        ServiceContainer.postgres(db_session).auth.login(
            email="lockme@maatora.com",
            password="StrongPass123",
            now=t0 + timedelta(minutes=10),
        )

    # After 15-minute cooldown expires, counter resets and right password succeeds.
    result = ServiceContainer.postgres(db_session).auth.login(
        email="lockme@maatora.com",
        password="StrongPass123",
        now=t0 + timedelta(minutes=16),
    )
    assert result.admin.email == "lockme@maatora.com"

    # Verify sign_in_attempts counter was reset to 0.
    attempt_row = db_session.execute(
        text("SELECT failed_count, locked_until FROM sign_in_attempts WHERE email = :email"),
        {"email": "lockme@maatora.com"},
    ).one()
    assert attempt_row.failed_count == 0
    assert attempt_row.locked_until is None


def test_login_me_sliding_refresh_sec_fetch_site_and_logout(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valid login sets HttpOnly cookie, /me refreshes on same-origin only, logout revokes +12h."""
    assert _create_admin_via_cli(monkeypatch, email="omar@maatora.com", full_name="Omar Riad") == 0

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "  OMAR@MAATORA.COM  ", "password": "StrongPass123"},
        headers=ORIGIN_HEADERS,
    )
    assert login_resp.status_code == 200
    assert login_resp.headers["cache-control"] == "no-store"
    body = login_resp.json()
    assert set(body.keys()) == {"id", "full_name", "email"}
    assert body["email"] == "omar@maatora.com"
    assert body["full_name"] == "Omar Riad"

    set_cookie = login_resp.headers.get("set-cookie", "")
    assert "maatora_access_token=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()
    saved_token = client.cookies.get("maatora_access_token")
    assert saved_token is not None

    # Same-origin GET /me returns profile, Cache-Control: no-store, and refreshes sliding cookie.
    me_resp = client.get("/api/v1/auth/me", headers={"Sec-Fetch-Site": "same-origin"})
    assert me_resp.status_code == 200
    assert me_resp.headers["cache-control"] == "no-store"
    assert me_resp.json()["email"] == "omar@maatora.com"
    assert "maatora_access_token=" in me_resp.headers.get("set-cookie", "")

    # Cross-site / same-site GET /me must NOT refresh the sliding cookie.
    for site in ("cross-site", "same-site"):
        no_refresh_resp = client.get("/api/v1/auth/me", headers={"Sec-Fetch-Site": site})
        assert no_refresh_resp.status_code == 200
        assert "set-cookie" not in {k.lower() for k in no_refresh_resp.headers}

    # Logout revokes jti with expires_at = auth_time + 12h and emits no refreshed cookie.
    logout_resp = client.post("/api/v1/auth/logout", headers=ORIGIN_HEADERS)
    assert logout_resp.status_code == 204
    assert logout_resp.headers["cache-control"] == "no-store"
    logout_cookie = logout_resp.headers.get("set-cookie", "")
    assert "max-age=0" in logout_cookie.lower()

    revoked_row = db_session.execute(text("SELECT jti, expires_at FROM revoked_tokens")).one()
    claims = jwt.decode(
        saved_token,
        get_settings().jwt_secret_key.get_secret_value(),
        algorithms=["HS256"],
    )
    expected_cap = datetime.fromtimestamp(float(claims["auth_time"]), tz=UTC) + timedelta(hours=12)
    assert abs((revoked_row.expires_at - expected_cap).total_seconds()) < 1.0

    # Reusing the signed-out token is rejected immediately.
    reuse_resp = client.get(
        "/api/v1/auth/me",
        cookies={"maatora_access_token": saved_token},
    )
    assert reuse_resp.status_code == 401
    assert reuse_resp.json()["error"]["code"] == "UNAUTHENTICATED"

    # Activity log chain is intact with admin.created, auth.signed_in, auth.signed_out.
    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True
    actions = [r.action for r in PostgresActivityRepository(db_session).iter_entries_ordered()]
    assert actions == ["admin.created", "auth.signed_in", "auth.signed_out"]


def test_deactivate_and_set_password_invalidate_old_sessions_with_same_second_relogin(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """deactivate-admin and set-password cut off old tokens; same-second relogin works."""
    assert _create_admin_via_cli(monkeypatch, email="rotate@maatora.com") == 0

    login1 = client.post(
        "/api/v1/auth/login",
        json={"email": "rotate@maatora.com", "password": "StrongPass123"},
        headers=ORIGIN_HEADERS,
    )
    assert login1.status_code == 200
    old_token = client.cookies.get("maatora_access_token")
    assert old_token is not None

    # Rotate password via CLI -> old session immediately gets 401 SESSION_EXPIRED.
    monkeypatch.setattr("sys.stdin", io.StringIO("NewStrongPass456\n"))
    assert cli.main(["set-password", "--email", "rotate@maatora.com", "--password-stdin"]) == 0

    stale_resp = client.get("/api/v1/auth/me", cookies={"maatora_access_token": old_token})
    assert stale_resp.status_code == 401
    assert stale_resp.json()["error"]["code"] == "SESSION_EXPIRED"

    # Signing in with the new password within the exact same second succeeds.
    login2 = client.post(
        "/api/v1/auth/login",
        json={"email": "rotate@maatora.com", "password": "NewStrongPass456"},
        headers=ORIGIN_HEADERS,
    )
    assert login2.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200

    # Deactivating via CLI immediately cuts off the new session.
    assert cli.main(["deactivate-admin", "--email", "rotate@maatora.com"]) == 0
    deactivated_resp = client.get("/api/v1/auth/me")
    assert deactivated_resp.status_code == 401
    assert deactivated_resp.json()["error"]["code"] == "UNAUTHENTICATED"


def test_expired_idle_capped_and_malformed_jwt_and_stale_attempt_pruning(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Idle 2h expiry, 12h cap, missing auth_time, and cleanup pruning of stale attempts."""
    assert _create_admin_via_cli(monkeypatch, email="timing@maatora.com") == 0
    admin = PostgresAdminRepository(db_session).get_admin_by_email("timing@maatora.com")
    assert admin is not None

    now = datetime.now(UTC)

    # 1. Idle expiry (> 2 hours old exp) -> SESSION_EXPIRED.
    expired_token, _, _ = create_access_token(
        admin_id=admin.id,
        now=now - timedelta(hours=3),
    )
    with pytest.raises(SessionExpiredError):
        ServiceContainer.postgres(db_session).auth.verify_session(token=expired_token, now=now)

    # 2. 12-hour hard cap (sliding exp still valid, auth_time > 12h ago) -> SESSION_EXPIRED.
    capped_token, _, _ = create_access_token(
        admin_id=admin.id,
        auth_time=now - timedelta(hours=12, minutes=1),
        now=now,
    )
    with pytest.raises(SessionExpiredError):
        ServiceContainer.postgres(db_session).auth.verify_session(token=capped_token, now=now)

    # 3. Malformed JWT missing auth_time -> UNAUTHENTICATED.
    secret = get_settings().jwt_secret_key.get_secret_value()
    malformed = jwt.encode(
        {
            "sub": str(admin.id),
            "jti": str(uuid4()),
            "iat": now.timestamp(),
            "exp": (now + timedelta(hours=1)).timestamp(),
        },
        secret,
        algorithm="HS256",
    )
    with pytest.raises(UnauthenticatedError):
        ServiceContainer.postgres(db_session).auth.verify_session(token=malformed, now=now)

    # 4. Stale unlocked sign_in_attempts are pruned by cleanup_service while locked ones stay.
    PostgresAdminRepository(db_session).lock_sign_in_attempt(
        email="stale@maatora.com", now=now - timedelta(days=2)
    )
    PostgresAdminRepository(db_session).lock_sign_in_attempt(email="locked@maatora.com", now=now)
    PostgresAdminRepository(db_session).update_sign_in_attempt(
        email="locked@maatora.com",
        failed_count=5,
        locked_until=now + timedelta(minutes=15),
        now=now - timedelta(days=2),
    )
    db_session.commit()

    summary = run_cleanup_once(now=now)
    assert summary.acquired_lock is True
    assert summary.pruned_counts.get("sign_in_attempts") == 1
    remaining = db_session.execute(text("SELECT email FROM sign_in_attempts")).scalars().all()
    assert remaining == ["locked@maatora.com"]
