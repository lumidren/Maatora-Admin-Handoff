"""Admin authentication service with constructor DI (P002, tdrs/T004)."""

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
from app.repositories.protocols import AdminRepository
from app.schemas.auth_schemas import (
    AdminProfileResponse,
    AdminUserRecord,
    LoginResult,
    VerifiedSession,
    normalize_email,
    validate_full_name,
    validate_password_policy,
)
from app.services.activity_service import ActivityService

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


class AuthService:
    """Admin authentication, lockout, session verification, and CLI admin lifecycle."""

    def __init__(
        self,
        admin_repo: AdminRepository,
        activity_service: ActivityService,
    ) -> None:
        self._admin_repo = admin_repo
        self._activity = activity_service

    def create_admin(self, *, full_name: str, email: str, password: str) -> AdminUserRecord:
        clean_name = validate_full_name(full_name)
        clean_email = normalize_email(email)
        validate_password_policy(password)
        pw_hash = hash_password(password)
        admin = self._admin_repo.create_admin(
            full_name=clean_name,
            email=clean_email,
            password_hash=pw_hash,
        )
        self._activity.log(
            action="admin.created",
            record_type="admin_user",
            record_id=admin.id,
            admin_id=None,
            details={"full_name": admin.full_name, "email": admin.email},
        )
        return admin

    def set_password(self, *, email: str, new_password: str) -> AdminUserRecord:
        clean_email = normalize_email(email)
        validate_password_policy(new_password)
        admin = self._admin_repo.get_by_email(clean_email)
        if admin is None:
            raise NotFoundError(f"Admin '{clean_email}' not found")
        now = datetime.now(UTC)
        updated = self._admin_repo.set_password(
            admin_id=admin.id,
            password_hash=hash_password(new_password),
            changed_at=now,
        )
        self._admin_repo.reset_sign_in_attempts(clean_email)
        self._activity.log(
            action="admin.password_changed",
            record_type="admin_user",
            record_id=updated.id,
            admin_id=None,
            details={"email": updated.email},
        )
        return updated

    def deactivate_admin(self, *, email: str) -> AdminUserRecord:
        clean_email = normalize_email(email)
        admin = self._admin_repo.get_by_email(clean_email)
        if admin is None:
            raise NotFoundError(f"Admin '{clean_email}' not found")
        now = datetime.now(UTC)
        updated = self._admin_repo.deactivate_admin(admin_id=admin.id, updated_at=now)
        self._activity.log(
            action="admin.deactivated",
            record_type="admin_user",
            record_id=updated.id,
            admin_id=None,
            details={"email": updated.email},
        )
        return updated

    def login(self, *, email: str, password: str, now: datetime | None = None) -> LoginResult:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        clean_email = normalize_email(email)
        attempt = self._admin_repo.get_sign_in_attempt(clean_email)

        if (
            attempt is not None
            and attempt.locked_until is not None
            and attempt.locked_until > current
        ):
            verify_dummy_password(password)
            raise UnauthenticatedError("Invalid email or password")

        admin = self._admin_repo.get_by_email(clean_email)
        if admin is None or not admin.is_active:
            verify_dummy_password(password)
            self._record_failure(
                clean_email, attempt_count=attempt.failed_count if attempt else 0, now=current
            )
            raise UnauthenticatedError("Invalid email or password")

        if not verify_password(password, admin.password_hash):
            base_count = (
                0
                if attempt is None
                or (attempt.locked_until is not None and attempt.locked_until <= current)
                else attempt.failed_count
            )
            self._record_failure(clean_email, attempt_count=base_count, now=current)
            raise UnauthenticatedError("Invalid email or password")

        self._admin_repo.reset_sign_in_attempts(clean_email)
        token, _jti, _auth_time = create_access_token(admin_id=admin.id, now=current)
        self._activity.log(
            action="admin.signed_in",
            record_type="admin_user",
            record_id=admin.id,
            admin_id=admin.id,
            details={"email": admin.email},
            occurred_at=current,
        )
        return LoginResult(
            admin=AdminProfileResponse(id=admin.id, full_name=admin.full_name, email=admin.email),
            token=token,
        )

    def _record_failure(self, email: str, *, attempt_count: int, now: datetime) -> None:
        next_count = attempt_count + 1
        locked_until: datetime | None = None
        if next_count >= MAX_FAILED_ATTEMPTS:
            locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        self._admin_repo.record_failed_attempt(
            email=email,
            failed_count=next_count,
            locked_until=locked_until,
            now=now,
        )

    def verify_session(
        self,
        *,
        token: str,
        refresh: bool = True,
        now: datetime | None = None,
    ) -> VerifiedSession:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        claims = decode_access_token(token)
        if self._admin_repo.is_token_revoked(claims.jti):
            raise UnauthenticatedError("Authentication required")

        admin = self._admin_repo.get_by_id(claims.admin_id)
        if admin is None or not admin.is_active:
            raise UnauthenticatedError("Authentication required")

        if admin.password_changed_at is not None and claims.auth_time < admin.password_changed_at:
            raise SessionExpiredError("Session expired. Please sign in again.")

        settings = get_settings()
        hard_cap = claims.auth_time + timedelta(hours=settings.jwt_max_session_hours)
        if current >= hard_cap:
            raise SessionExpiredError("Session expired. Please sign in again.")

        refreshed_token: str | None = None
        if refresh:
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
        self, *, admin_id: int, jti: UUID, auth_time: datetime, now: datetime | None = None
    ) -> None:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        settings = get_settings()
        hard_cap = auth_time + timedelta(hours=settings.jwt_max_session_hours)
        self._admin_repo.revoke_token(jti=jti, expires_at=hard_cap)
        self._activity.log(
            action="admin.signed_out",
            record_type="admin_user",
            record_id=admin_id,
            admin_id=admin_id,
            details={},
            occurred_at=current,
        )
