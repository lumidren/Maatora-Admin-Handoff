"""Layer-3 service for admin sign-in, session verification, lockout, logout, and admin CLI."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_dummy_password,
    verify_password,
)
from app.core.errors import NotFoundError, SessionExpiredError, UnauthenticatedError
from app.core.settings import get_settings
from app.repositories import auth_repository, live_repository
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.auth_schemas import (
    AdminProfileResponse,
    LoginResult,
    VerifiedSession,
    normalize_email,
    validate_full_name,
    validate_password_policy,
)
from app.services import activity_service

MAX_FAILED_ATTEMPTS: int = 5
LOCKOUT_MINUTES: int = 15
INVALID_CREDENTIALS_MESSAGE: str = "Invalid email or password"

type SessionLogoutHook = Callable[[Session, int, UUID], None]
_SESSION_LOGOUT_HOOKS: dict[str, SessionLogoutHook] = {}


def register_session_logout_hook(name: str, hook: SessionLogoutHook) -> None:
    """Register a hook invoked inside logout's transaction (e.g. live_view_visits in T009)."""
    _SESSION_LOGOUT_HOOKS[name] = hook


def unregister_session_logout_hook(name: str) -> None:
    """Remove a registered session logout hook (used in tests)."""
    _SESSION_LOGOUT_HOOKS.pop(name, None)


def ensure_builtin_logout_hooks_registered() -> None:
    """Guarantee built-in logout hooks are registered regardless of module import order."""
    _SESSION_LOGOUT_HOOKS.setdefault("live_view_visits", live_repository.delete_visits_for_session)


def login(
    session: Session,
    *,
    email: str,
    password: str,
    now: datetime | None = None,
) -> LoginResult:
    """Authenticate an admin with equal-time failures, 5-try/15-min lockout, and audit logging."""
    normalized_email = email.strip().lower()
    current = (now or datetime.now(UTC)).astimezone(UTC)

    attempt = auth_repository.lock_sign_in_attempt(session, email=normalized_email, now=current)
    failed_count = attempt.failed_count
    locked_until = attempt.locked_until

    if locked_until is not None and locked_until <= current:
        failed_count = 0
        locked_until = None
        auth_repository.update_sign_in_attempt(
            session,
            email=normalized_email,
            failed_count=0,
            locked_until=None,
            now=current,
        )

    admin = auth_repository.get_admin_by_email(session, normalized_email)
    known_admin_id = admin.id if admin is not None else None
    record_id = str(admin.id) if admin is not None else normalized_email

    if locked_until is not None and locked_until > current:
        verify_dummy_password(password)
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="auth.sign_in_failed",
                record_type="admin",
                record_id=record_id,
                admin_id=known_admin_id,
                details={"email": normalized_email, "locked": True},
            ),
            occurred_at=current,
        )
        session.commit()
        raise UnauthenticatedError(INVALID_CREDENTIALS_MESSAGE)

    if admin is None or not admin.is_active:
        verify_dummy_password(password)
        password_ok = False
    else:
        password_ok = verify_password(password, admin.password_hash)

    if not password_ok:
        new_failed_count = failed_count + 1
        new_locked_until = (
            current + timedelta(minutes=LOCKOUT_MINUTES)
            if new_failed_count >= MAX_FAILED_ATTEMPTS
            else None
        )
        auth_repository.update_sign_in_attempt(
            session,
            email=normalized_email,
            failed_count=new_failed_count,
            locked_until=new_locked_until,
            now=current,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="auth.sign_in_failed",
                record_type="admin",
                record_id=record_id,
                admin_id=known_admin_id,
                details={
                    "email": normalized_email,
                    "locked": new_locked_until is not None,
                    "failed_count": new_failed_count,
                },
            ),
            occurred_at=current,
        )
        session.commit()
        raise UnauthenticatedError(INVALID_CREDENTIALS_MESSAGE)

    assert admin is not None
    auth_repository.update_sign_in_attempt(
        session,
        email=normalized_email,
        failed_count=0,
        locked_until=None,
        now=current,
    )
    auth_repository.prune_expired_revoked_tokens(session, now=current)
    activity_service.record_activity(
        session,
        ActivityEntryCreate(
            action="auth.signed_in",
            record_type="admin",
            record_id=str(admin.id),
            admin_id=admin.id,
            details={"email": admin.email},
        ),
        occurred_at=current,
    )
    token, _, _ = create_access_token(admin_id=admin.id, now=current)
    session.commit()

    return LoginResult(
        admin=AdminProfileResponse(id=admin.id, full_name=admin.full_name, email=admin.email),
        token=token,
    )


def verify_session(
    session: Session,
    *,
    token: str,
    refresh_sliding: bool = True,
    now: datetime | None = None,
) -> VerifiedSession:
    """Verify JWT, 12-hour cap, revocation, active status, and password_changed_at."""
    claims = decode_access_token(token)
    settings = get_settings()
    current = (now or datetime.now(UTC)).astimezone(UTC)

    hard_cap_deadline = claims.auth_time + timedelta(hours=settings.jwt_max_session_hours)
    if current >= hard_cap_deadline:
        raise SessionExpiredError()

    if auth_repository.is_token_revoked(session, jti=claims.jti):
        raise UnauthenticatedError("Session has been signed out")

    admin = auth_repository.get_admin_by_id(session, claims.admin_id)
    if admin is None or not admin.is_active:
        raise UnauthenticatedError("Account is inactive")

    if admin.password_changed_at is not None and claims.auth_time < admin.password_changed_at:
        raise SessionExpiredError()

    refreshed_token: str | None = None
    if refresh_sliding:
        refreshed_token, _, _ = create_access_token(
            admin_id=admin.id,
            jti=claims.jti,
            auth_time=claims.auth_time,
            now=current,
        )

    return VerifiedSession(
        admin=AdminProfileResponse(id=admin.id, full_name=admin.full_name, email=admin.email),
        jti=claims.jti,
        auth_time=claims.auth_time,
        refreshed_token=refreshed_token,
    )


def logout(
    session: Session,
    *,
    verified: VerifiedSession,
    now: datetime | None = None,
) -> None:
    """Revoke session ``jti`` until its 12-hour hard cap, run hooks, and log ``auth.signed_out``."""
    settings = get_settings()
    current = (now or datetime.now(UTC)).astimezone(UTC)
    hard_cap_expires = verified.auth_time + timedelta(hours=settings.jwt_max_session_hours)

    try:
        ensure_builtin_logout_hooks_registered()
        auth_repository.revoke_token(session, jti=verified.jti, expires_at=hard_cap_expires)
        for hook in list(_SESSION_LOGOUT_HOOKS.values()):
            hook(session, verified.admin.id, verified.jti)
        auth_repository.prune_expired_revoked_tokens(session, now=current)
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="auth.signed_out",
                record_type="admin",
                record_id=str(verified.admin.id),
                admin_id=verified.admin.id,
                details={"email": verified.admin.email},
            ),
            occurred_at=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


def create_admin(
    session: Session,
    *,
    full_name: str,
    email: str,
    password: str,
    now: datetime | None = None,
) -> AdminProfileResponse:
    """CLI service: create an active admin account enforcing P002 rules 10-11 and log it."""
    cleaned_name = validate_full_name(full_name)
    normalized_email = normalize_email(email)
    validate_password_policy(password)
    current = (now or datetime.now(UTC)).astimezone(UTC)

    try:
        admin = auth_repository.create_admin(
            session,
            full_name=cleaned_name,
            email=normalized_email,
            password_hash=hash_password(password),
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="admin.created",
                record_type="admin",
                record_id=str(admin.id),
                admin_id=None,
                details={
                    "command": "create-admin",
                    "email": admin.email,
                    "full_name": admin.full_name,
                },
            ),
            occurred_at=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return AdminProfileResponse(id=admin.id, full_name=admin.full_name, email=admin.email)


def deactivate_admin(
    session: Session,
    *,
    email: str,
    now: datetime | None = None,
) -> AdminProfileResponse:
    """CLI service: deactivate an admin account immediately and log ``admin.deactivated``."""
    normalized_email = normalize_email(email)
    current = (now or datetime.now(UTC)).astimezone(UTC)

    try:
        existing = auth_repository.get_admin_by_email(session, normalized_email)
        if existing is None:
            raise NotFoundError(f"Admin not found: {normalized_email}")

        updated = auth_repository.deactivate_admin(session, admin_id=existing.id, now=current)
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="admin.deactivated",
                record_type="admin",
                record_id=str(updated.id),
                admin_id=None,
                details={"command": "deactivate-admin", "email": updated.email},
            ),
            occurred_at=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return AdminProfileResponse(id=updated.id, full_name=updated.full_name, email=updated.email)


def set_password(
    session: Session,
    *,
    email: str,
    password: str,
    now: datetime | None = None,
) -> AdminProfileResponse:
    """CLI service: rotate an admin password, stamp ``password_changed_at``, and log it."""
    normalized_email = normalize_email(email)
    validate_password_policy(password)
    current = (now or datetime.now(UTC)).astimezone(UTC)

    try:
        existing = auth_repository.get_admin_by_email(session, normalized_email)
        if existing is None:
            raise NotFoundError(f"Admin not found: {normalized_email}")

        updated = auth_repository.update_admin_password(
            session,
            admin_id=existing.id,
            password_hash=hash_password(password),
            now=current,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="admin.password_set",
                record_type="admin",
                record_id=str(updated.id),
                admin_id=None,
                details={"command": "set-password", "email": updated.email},
            ),
            occurred_at=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return AdminProfileResponse(id=updated.id, full_name=updated.full_name, email=updated.email)
