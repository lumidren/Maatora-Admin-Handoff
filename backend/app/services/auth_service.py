"""Layer-3 service for admin sign-in, session verification, lockout, logout, and admin CLI."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.core.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_dummy_password,
    verify_password,
)
from app.core.errors import NotFoundError, SessionExpiredError, UnauthenticatedError
from app.core.settings import get_settings
from app.repositories.protocols import AdminRepository, UnitOfWork
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.auth_schemas import (
    AdminProfileResponse,
    LoginResult,
    VerifiedSession,
    normalize_email,
    validate_full_name,
    validate_password_policy,
)
from app.services.activity_service import ActivityService

MAX_FAILED_ATTEMPTS: int = 5
LOCKOUT_MINUTES: int = 15
INVALID_CREDENTIALS_MESSAGE: str = "Invalid email or password"

# Runs inside logout's transaction with (admin_id, session jti), e.g. clearing live_view_visits.
type SessionLogoutHook = Callable[[int, UUID], None]


class AuthService:
    """Business rules for admin sign-in, sessions and admin accounts (P001, P002)."""

    def __init__(
        self,
        *,
        uow: UnitOfWork,
        admins: AdminRepository,
        activity: ActivityService,
        logout_hooks: Sequence[SessionLogoutHook] = (),
    ) -> None:
        self._uow = uow
        self._admins = admins
        self._activity = activity
        self._logout_hooks = tuple(logout_hooks)

    def login(
        self,
        *,
        email: str,
        password: str,
        now: datetime | None = None,
    ) -> LoginResult:
        """Authenticate an admin with equal-time failures, 5-try/15-min lockout, and audit
        logging."""
        normalized_email = email.strip().lower()
        current = (now or datetime.now(UTC)).astimezone(UTC)

        attempt = self._admins.lock_sign_in_attempt(email=normalized_email, now=current)
        failed_count = attempt.failed_count
        locked_until = attempt.locked_until

        if locked_until is not None and locked_until <= current:
            failed_count = 0
            locked_until = None
            self._admins.update_sign_in_attempt(
                email=normalized_email,
                failed_count=0,
                locked_until=None,
                now=current,
            )

        admin = self._admins.get_admin_by_email(normalized_email)
        known_admin_id = admin.id if admin is not None else None
        record_id = str(admin.id) if admin is not None else normalized_email

        if locked_until is not None and locked_until > current:
            verify_dummy_password(password)
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="auth.sign_in_failed",
                    record_type="admin",
                    record_id=record_id,
                    admin_id=known_admin_id,
                    details={"email": normalized_email, "locked": True},
                ),
                occurred_at=current,
            )
            self._uow.commit()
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
            self._admins.update_sign_in_attempt(
                email=normalized_email,
                failed_count=new_failed_count,
                locked_until=new_locked_until,
                now=current,
            )
            self._activity.record_activity(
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
            self._uow.commit()
            raise UnauthenticatedError(INVALID_CREDENTIALS_MESSAGE)

        assert admin is not None
        self._admins.update_sign_in_attempt(
            email=normalized_email,
            failed_count=0,
            locked_until=None,
            now=current,
        )
        self._admins.prune_expired_revoked_tokens(now=current)
        self._activity.record_activity(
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
        self._uow.commit()

        return LoginResult(
            admin=AdminProfileResponse(id=admin.id, full_name=admin.full_name, email=admin.email),
            token=token,
        )

    def verify_session(
        self,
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

        if self._admins.is_token_revoked(jti=claims.jti):
            raise UnauthenticatedError("Session has been signed out")

        admin = self._admins.get_admin_by_id(claims.admin_id)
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
        self,
        *,
        verified: VerifiedSession,
        now: datetime | None = None,
    ) -> None:
        """Revoke session ``jti`` until its 12-hour hard cap, run hooks, and log
        ``auth.signed_out``."""
        settings = get_settings()
        current = (now or datetime.now(UTC)).astimezone(UTC)
        hard_cap_expires = verified.auth_time + timedelta(hours=settings.jwt_max_session_hours)

        try:
            self._admins.revoke_token(jti=verified.jti, expires_at=hard_cap_expires)
            for hook in self._logout_hooks:
                hook(verified.admin.id, verified.jti)
            self._admins.prune_expired_revoked_tokens(now=current)
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="auth.signed_out",
                    record_type="admin",
                    record_id=str(verified.admin.id),
                    admin_id=verified.admin.id,
                    details={"email": verified.admin.email},
                ),
                occurred_at=current,
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise

    def create_admin(
        self,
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
            admin = self._admins.create_admin(
                full_name=cleaned_name,
                email=normalized_email,
                password_hash=hash_password(password),
            )
            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return AdminProfileResponse(id=admin.id, full_name=admin.full_name, email=admin.email)

    def deactivate_admin(
        self,
        *,
        email: str,
        now: datetime | None = None,
    ) -> AdminProfileResponse:
        """CLI service: deactivate an admin account immediately and log ``admin.deactivated``."""
        normalized_email = normalize_email(email)
        current = (now or datetime.now(UTC)).astimezone(UTC)

        try:
            existing = self._admins.get_admin_by_email(normalized_email)
            if existing is None:
                raise NotFoundError(f"Admin not found: {normalized_email}")

            updated = self._admins.deactivate_admin(admin_id=existing.id, now=current)
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="admin.deactivated",
                    record_type="admin",
                    record_id=str(updated.id),
                    admin_id=None,
                    details={"command": "deactivate-admin", "email": updated.email},
                ),
                occurred_at=current,
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return AdminProfileResponse(id=updated.id, full_name=updated.full_name, email=updated.email)

    def set_password(
        self,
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
            existing = self._admins.get_admin_by_email(normalized_email)
            if existing is None:
                raise NotFoundError(f"Admin not found: {normalized_email}")

            updated = self._admins.update_admin_password(
                admin_id=existing.id,
                password_hash=hash_password(password),
                now=current,
            )
            self._activity.record_activity(
                ActivityEntryCreate(
                    action="admin.password_set",
                    record_type="admin",
                    record_id=str(updated.id),
                    admin_id=None,
                    details={"command": "set-password", "email": updated.email},
                ),
                occurred_at=current,
            )
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return AdminProfileResponse(id=updated.id, full_name=updated.full_name, email=updated.email)
