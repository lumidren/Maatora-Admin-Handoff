"""Password hashing (Argon2id via pwdlib) and HS256 JWT helpers (PyJWT)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.errors import SessionExpiredError, UnauthenticatedError
from app.core.settings import get_settings

_PASSWORD_HASHER = PasswordHash((Argon2Hasher(),))

# Pre-hashed dummy Argon2id digest evaluated on unknown/deactivated/locked logins
# so every failed sign-in takes equal time (P002 rule 3, tdrs/T004).
_DUMMY_PASSWORD_HASH: str = _PASSWORD_HASHER.hash("maatora-equal-time-dummy-password-9999")

_REQUIRED_JWT_CLAIMS: tuple[str, ...] = ("sub", "jti", "iat", "auth_time", "exp")


@dataclass(frozen=True, slots=True)
class TokenClaims:
    """Validated JWT claims extracted from an access token."""

    admin_id: int
    jti: UUID
    iat: datetime
    auth_time: datetime
    exp: datetime


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _PASSWORD_HASHER.verify(password, password_hash)
    except Exception:
        return False


def verify_dummy_password(password: str) -> None:
    """Execute one Argon2id verification against the fixed dummy hash for equal-time failures."""
    verify_password(password, _DUMMY_PASSWORD_HASH)


def create_access_token(
    *,
    admin_id: int,
    jti: UUID | None = None,
    auth_time: datetime | None = None,
    now: datetime | None = None,
) -> tuple[str, UUID, datetime]:
    """Sign an HS256 JWT with microsecond-precision float ``auth_time`` and sliding ``exp``."""
    settings = get_settings()
    current = (now or datetime.now(UTC)).astimezone(UTC)
    token_jti = jti or uuid4()
    origin_auth_time = (auth_time or current).astimezone(UTC)
    hard_cap_dt = origin_auth_time + timedelta(hours=settings.jwt_max_session_hours)
    exp_dt = min(current + timedelta(minutes=settings.jwt_expire_minutes), hard_cap_dt)

    payload = {
        "sub": str(admin_id),
        "jti": str(token_jti),
        "iat": current.timestamp(),
        "auth_time": origin_auth_time.timestamp(),
        "exp": exp_dt.timestamp(),
    }
    encoded = jwt.encode(
        payload,
        settings.jwt_secret_key.get_secret_value(),
        algorithm="HS256",
    )
    return encoded, token_jti, origin_auth_time


def decode_access_token(token: str) -> TokenClaims:
    """Verify HS256 signature, required claims, and expiry of an access token."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=["HS256"],
            options={"require": list(_REQUIRED_JWT_CLAIMS)},
        )
    except jwt.ExpiredSignatureError as exc:
        raise SessionExpiredError() from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthenticatedError() from exc

    try:
        admin_id = int(payload["sub"])
        jti = UUID(str(payload["jti"]))
        iat = datetime.fromtimestamp(float(payload["iat"]), tz=UTC)
        auth_time = datetime.fromtimestamp(float(payload["auth_time"]), tz=UTC)
        exp = datetime.fromtimestamp(float(payload["exp"]), tz=UTC)
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
        raise UnauthenticatedError() from exc

    return TokenClaims(
        admin_id=admin_id,
        jti=jti,
        iat=iat,
        auth_time=auth_time,
        exp=exp,
    )
