"""Layer-4 repository for admin_users, sign_in_attempts, and revoked_tokens."""

from datetime import datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models.auth import AdminUser, RevokedToken, SignInAttempt
from app.repositories.query_utils import translate_integrity_error
from app.schemas.auth_schemas import AdminUserRecord, SignInAttemptRecord

_AUTH_UNIQUE_MAP = {
    "admin_users_email_key": ("An admin with this email already exists", {"field": "email"}),
}


class PostgresAdminRepository:
    """PostgreSQL implementation of ``AdminRepository`` for admins, sign-in attempts and revoked
    tokens."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_admin_by_email(self, email: str) -> AdminUserRecord | None:
        """Lookup an admin account by normalized lowercase email."""
        row = self._session.execute(
            select(AdminUser).where(AdminUser.email == email)
        ).scalar_one_or_none()
        if row is None:
            return None
        return AdminUserRecord.model_validate(row)

    def get_admin_by_id(self, admin_id: int) -> AdminUserRecord | None:
        """Lookup an admin account by primary key ID."""
        row = self._session.execute(
            select(AdminUser).where(AdminUser.id == admin_id)
        ).scalar_one_or_none()
        if row is None:
            return None
        return AdminUserRecord.model_validate(row)

    def create_admin(
        self,
        *,
        full_name: str,
        email: str,
        password_hash: str,
    ) -> AdminUserRecord:
        """Insert a new active admin account via ``session.flush()`` (never commits)."""
        row = AdminUser(
            full_name=full_name,
            email=email,
            password_hash=password_hash,
            is_active=True,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc, unique_map=_AUTH_UNIQUE_MAP)
        return AdminUserRecord.model_validate(row)

    def deactivate_admin(
        self,
        *,
        admin_id: int,
        now: datetime,
    ) -> AdminUserRecord:
        """Mark an admin inactive and update ``updated_at`` via ``session.flush()``."""
        row = self._session.execute(
            select(AdminUser).where(AdminUser.id == admin_id)
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Admin account not found")
        row.is_active = False
        row.updated_at = now
        self._session.flush()
        return AdminUserRecord.model_validate(row)

    def update_admin_password(
        self,
        *,
        admin_id: int,
        password_hash: str,
        now: datetime,
    ) -> AdminUserRecord:
        """Replace an admin's password hash and stamp ``password_changed_at`` + ``updated_at``."""
        row = self._session.execute(
            select(AdminUser).where(AdminUser.id == admin_id)
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Admin account not found")
        row.password_hash = password_hash
        row.password_changed_at = now
        row.updated_at = now
        self._session.flush()
        return AdminUserRecord.model_validate(row)

    def lock_sign_in_attempt(
        self,
        *,
        email: str,
        now: datetime,
    ) -> SignInAttemptRecord:
        """Atomically ensure a ``sign_in_attempts`` row exists and hold a row lock on it."""
        row = self._session.execute(
            text(
                "INSERT INTO sign_in_attempts (email, failed_count, updated_at) "
                "VALUES (:email, 0, :now) "
                "ON CONFLICT (email) DO UPDATE SET email = EXCLUDED.email "
                "RETURNING email, failed_count, locked_until, updated_at"
            ),
            {"email": email, "now": now},
        ).one()
        return SignInAttemptRecord(
            email=str(row[0]),
            failed_count=int(row[1]),
            locked_until=row[2],
            updated_at=row[3],
        )

    def update_sign_in_attempt(
        self,
        *,
        email: str,
        failed_count: int,
        locked_until: datetime | None,
        now: datetime,
    ) -> SignInAttemptRecord:
        """Update the locked ``sign_in_attempts`` row via ``session.flush()``."""
        row = self._session.execute(
            select(SignInAttempt).where(SignInAttempt.email == email)
        ).scalar_one()
        row.failed_count = failed_count
        row.locked_until = locked_until
        row.updated_at = now
        self._session.flush()
        return SignInAttemptRecord.model_validate(row)

    def prune_stale_sign_in_attempts(self, now: datetime) -> int:
        """Delete unlocked ``sign_in_attempts`` rows untouched for more than 1 day."""
        cutoff = now - timedelta(days=1)
        result = cast(
            CursorResult[Any],
            self._session.execute(
                delete(SignInAttempt).where(
                    SignInAttempt.updated_at < cutoff,
                    or_(
                        SignInAttempt.locked_until.is_(None),
                        SignInAttempt.locked_until < now,
                    ),
                )
            ),
        )
        self._session.flush()
        return int(result.rowcount or 0)

    def revoke_token(self, *, jti: UUID, expires_at: datetime) -> None:
        """Record a signed-out JWT ``jti`` until its 12-hour hard cap."""
        stmt = (
            pg_insert(RevokedToken)
            .values(jti=jti, expires_at=expires_at)
            .on_conflict_do_nothing(index_elements=[RevokedToken.jti])
        )
        self._session.execute(stmt)
        self._session.flush()

    def is_token_revoked(self, *, jti: UUID) -> bool:
        """Return True if ``jti`` is present in ``revoked_tokens``."""
        found = self._session.execute(
            select(RevokedToken.jti).where(RevokedToken.jti == jti)
        ).scalar_one_or_none()
        return found is not None

    def prune_expired_revoked_tokens(self, *, now: datetime) -> int:
        """Delete ``revoked_tokens`` rows whose 12-hour hard cap has already passed."""
        result = cast(
            CursorResult[Any],
            self._session.execute(delete(RevokedToken).where(RevokedToken.expires_at <= now)),
        )
        self._session.flush()
        return int(result.rowcount or 0)
