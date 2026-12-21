"""In-memory ``AdminRepository``: admins, sign-in attempts and revoked tokens in RAM.

Mirrors ``app.repositories.postgres.auth`` row for row, including the CHECK and UNIQUE
rules from ``alembic/versions/0003_auth.py``. CHECK constraints are evaluated in name
order before UNIQUE indexes, the same order PostgreSQL uses.
"""

from datetime import datetime, timedelta
from uuid import UUID

from app.core.errors import AlreadyExistsError, NotFoundError, ValidationFailedError
from app.repositories.inmemory._helpers import utc_now
from app.repositories.inmemory.store import (
    AdminUserRow,
    InMemoryStore,
    RevokedTokenRow,
    SignInAttemptRow,
)
from app.schemas.auth_schemas import AdminUserRecord, SignInAttemptRecord

_AUTH_UNIQUE_MAP = {
    "admin_users_email_key": ("An admin with this email already exists", {"field": "email"}),
}


def _check_violation(table: str, constraint: str) -> ValueError:
    """The untranslated PostgreSQL error a raw ``text()`` statement would surface (HTTP 500)."""
    return ValueError(f'new row for relation "{table}" violates check constraint "{constraint}"')


def _admin_check_failure(full_name: str, email: str, password_hash: str) -> str | None:
    """Name of the first failing ``admin_users`` CHECK constraint (name order), or None."""
    if not (email == email.lower() and 3 <= len(email) <= 254):
        return "admin_users_email_check"
    if not 1 <= len(full_name) <= 100:
        return "admin_users_full_name_check"
    if password_hash == "":
        return "admin_users_password_hash_check"
    return None


class InMemoryAdminRepository:
    """In-memory implementation of ``AdminRepository``."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _find_admin(self, admin_id: int) -> AdminUserRow | None:
        return self._store.admin_users.get(admin_id)

    def get_admin_by_email(self, email: str) -> AdminUserRecord | None:
        """Lookup an admin account by normalized lowercase email."""
        for row in self._store.admin_users.values():
            if row.email == email:
                return AdminUserRecord.model_validate(row)
        return None

    def get_admin_by_id(self, admin_id: int) -> AdminUserRecord | None:
        """Lookup an admin account by primary key ID."""
        row = self._find_admin(admin_id)
        if row is None:
            return None
        return AdminUserRecord.model_validate(row)

    def create_admin(self, *, full_name: str, email: str, password_hash: str) -> AdminUserRecord:
        """Insert a new active admin account (duplicate email maps to ALREADY_EXISTS)."""
        new_id = self._store.next_id("admin_users")  # IDENTITY is consumed even on failure
        failed = _admin_check_failure(full_name, email, password_hash)
        if failed is not None:
            raise ValidationFailedError(
                "Database validation constraint failed", details={"constraint": failed}
            )
        if any(row.email == email for row in self._store.admin_users.values()):
            message, details = _AUTH_UNIQUE_MAP["admin_users_email_key"]
            raise AlreadyExistsError(message, details=details)
        now = utc_now()
        row = AdminUserRow(
            id=new_id,
            full_name=full_name,
            email=email,
            password_hash=password_hash,
            created_at=now,
            updated_at=now,
            is_active=True,
        )
        self._store.admin_users[new_id] = row
        return AdminUserRecord.model_validate(row)

    def deactivate_admin(self, *, admin_id: int, now: datetime) -> AdminUserRecord:
        """Mark an admin inactive and update ``updated_at``."""
        row = self._find_admin(admin_id)
        if row is None:
            raise NotFoundError("Admin account not found")
        row.is_active = False
        row.updated_at = now
        return AdminUserRecord.model_validate(row)

    def update_admin_password(
        self, *, admin_id: int, password_hash: str, now: datetime
    ) -> AdminUserRecord:
        """Replace an admin's password hash and stamp ``password_changed_at`` + ``updated_at``."""
        row = self._find_admin(admin_id)
        if row is None:
            raise NotFoundError("Admin account not found")
        if password_hash == "":
            # The PostgreSQL flush here is not wrapped in translate_integrity_error.
            raise _check_violation("admin_users", "admin_users_password_hash_check")
        row.password_hash = password_hash
        row.password_changed_at = now
        row.updated_at = now
        return AdminUserRecord.model_validate(row)

    def lock_sign_in_attempt(self, *, email: str, now: datetime) -> SignInAttemptRecord:
        """Ensure a ``sign_in_attempts`` row exists (``INSERT ... ON CONFLICT``) and return it.

        The row lock is a no-op in memory; an existing row is returned unchanged.
        """
        if not (email == email.lower() and email != ""):
            raise _check_violation("sign_in_attempts", "sign_in_attempts_email_check")
        row = self._store.sign_in_attempts.get(email)
        if row is None:
            row = SignInAttemptRow(email=email, updated_at=now, failed_count=0)
            self._store.sign_in_attempts[email] = row
        return SignInAttemptRecord.model_validate(row)

    def update_sign_in_attempt(
        self, *, email: str, failed_count: int, locked_until: datetime | None, now: datetime
    ) -> SignInAttemptRecord:
        """Update the (locked) ``sign_in_attempts`` row."""
        row = self._store.sign_in_attempts.get(email)
        if row is None:
            # ``scalar_one()`` raises NoResultFound in the PostgreSQL implementation.
            raise LookupError("No row was found when one was required")
        if failed_count < 0:
            raise _check_violation("sign_in_attempts", "sign_in_attempts_failed_count_check")
        row.failed_count = failed_count
        row.locked_until = locked_until
        row.updated_at = now
        return SignInAttemptRecord.model_validate(row)

    def prune_stale_sign_in_attempts(self, now: datetime) -> int:
        """Delete unlocked ``sign_in_attempts`` rows untouched for more than 1 day."""
        cutoff = now - timedelta(days=1)
        table = self._store.sign_in_attempts
        doomed = [
            email
            for email, row in table.items()
            if row.updated_at < cutoff and (row.locked_until is None or row.locked_until < now)
        ]
        for email in doomed:
            del table[email]
        return len(doomed)

    def revoke_token(self, *, jti: UUID, expires_at: datetime) -> None:
        """Record a signed-out JWT ``jti`` (``ON CONFLICT DO NOTHING`` keeps the first row)."""
        table = self._store.revoked_tokens
        if jti not in table:
            table[jti] = RevokedTokenRow(jti=jti, expires_at=expires_at)

    def is_token_revoked(self, *, jti: UUID) -> bool:
        """Return True if ``jti`` is present in ``revoked_tokens``."""
        return jti in self._store.revoked_tokens

    def prune_expired_revoked_tokens(self, *, now: datetime) -> int:
        """Delete ``revoked_tokens`` rows whose 12-hour hard cap has already passed."""
        table = self._store.revoked_tokens
        doomed = [jti for jti, row in table.items() if row.expires_at <= now]
        for jti in doomed:
            del table[jti]
        return len(doomed)
