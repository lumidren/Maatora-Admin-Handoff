"""Dedicated SeedSettings loaded strictly by seed/seed.py (never by FastAPI settings)."""

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.schemas.auth_schemas import (
    normalize_email,
    validate_full_name,
    validate_password_policy,
)

_FORBIDDEN_PASSWORD_MARKERS = (
    "change_me",
    "changeme",
    "replace-with",
    "placeholder",
)


class SeedSettings(BaseSettings):
    """Initial demo admin credentials read strictly from backend/.env or environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    seed_admin_email: str
    seed_admin_password: SecretStr
    seed_admin_full_name: str

    @field_validator("seed_admin_email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return normalize_email(value)

    @field_validator("seed_admin_full_name")
    @classmethod
    def _validate_full_name(cls, value: str) -> str:
        return validate_full_name(value)

    @field_validator("seed_admin_password")
    @classmethod
    def _validate_password(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        lowered = raw.lower()
        if any(marker in lowered for marker in _FORBIDDEN_PASSWORD_MARKERS):
            raise ValueError("SEED_ADMIN_PASSWORD must not use an example placeholder value")
        try:
            validate_password_policy(raw)
        except Exception as exc:
            raise ValueError(
                "SEED_ADMIN_PASSWORD must be at least 10 characters with a letter and a number"
            ) from exc
        return value
