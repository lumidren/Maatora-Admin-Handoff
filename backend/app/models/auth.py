"""SQLAlchemy ORM models for admin authentication, lockout, and token revocation."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AdminUser(Base):
    """Admin account (P002, tdrs/T004, engineering/database.md)."""

    __tablename__ = "admin_users"
    __table_args__ = (
        CheckConstraint(
            "char_length(full_name) BETWEEN 1 AND 100", name="admin_users_full_name_chk"
        ),
        CheckConstraint(
            "email = lower(email) AND char_length(email) BETWEEN 3 AND 254",
            name="admin_users_email_chk",
        ),
        CheckConstraint("password_hash <> ''", name="admin_users_password_hash_chk"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class SignInAttempt(Base):
    """Per-email sign-in failure counter and 15-minute lockout state (P002 rule 8, tdrs/T004)."""

    __tablename__ = "sign_in_attempts"
    __table_args__ = (
        CheckConstraint("email = lower(email) AND email <> ''", name="sign_in_attempts_email_chk"),
        CheckConstraint("failed_count >= 0", name="sign_in_attempts_failed_count_chk"),
    )

    email: Mapped[str] = mapped_column(Text, primary_key=True)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class RevokedToken(Base):
    """Signed-out JWT identifiers retained until their 12-hour hard cap (tdrs/T004)."""

    __tablename__ = "revoked_tokens"
    __table_args__ = (Index("revoked_tokens_expires_at_idx", "expires_at"),)

    jti: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
