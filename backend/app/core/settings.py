"""Application runtime settings loaded via pydantic-settings.

Deliberately excludes ``MIGRATION_DATABASE_URL`` (and test URLs): Alembic and
pytest test resets read ``MIGRATION_DATABASE_URL`` directly so the runtime API
never accesses the owner database role (tdrs/T008, tdrs/T009).
"""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_SECURITY_LOGGER = logging.getLogger("maatora.security")

_FORBIDDEN_SECRET_SUBSTRINGS = (
    "replace-with",
    "change_me",
    "changeme",
    "placeholder",
    "example-secret",
    "your-secret",
)


class Settings(BaseSettings):
    """Runtime settings for the FastAPI application."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    # "postgres" (default): the real database. "inmemory": RAM-only repositories for fast unit
    # tests and demos without PostgreSQL; then DATABASE_URL may be left out.
    repo_backend: Literal["postgres", "inmemory"] = "postgres"
    database_url: SecretStr | None = None
    jwt_secret_key: SecretStr
    upload_dir: Path = Field(default=Path("./uploads"))
    frontend_origin: str = Field(default="http://localhost:5173")
    device_offline_minutes: int = Field(default=4, ge=1, le=1440)
    jwt_expire_minutes: int = Field(default=120, ge=1, le=1440)
    jwt_max_session_hours: int = Field(default=12, ge=1, le=168)
    cookie_secure: bool = Field(default=False)
    allow_bearer_auth: bool = Field(default=False)
    enable_cleanup_thread: bool = Field(default=True)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if not raw.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must use the postgresql+psycopg:// driver scheme")
        return value

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret_key(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if len(raw.encode("utf-8")) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 bytes")
        lowered = raw.lower()
        if any(marker in lowered for marker in _FORBIDDEN_SECRET_SUBSTRINGS):
            raise ValueError("JWT_SECRET_KEY must not use an example placeholder value")
        return value

    @field_validator("frontend_origin")
    @classmethod
    def validate_frontend_origin(cls, value: str) -> str:
        stripped = value.strip()
        parsed = urlsplit(stripped)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("FRONTEND_ORIGIN must be a valid http(s) origin")
        if parsed.path or parsed.query or parsed.fragment:
            raise ValueError("FRONTEND_ORIGIN must not include a path, query, or fragment")
        return f"{parsed.scheme}://{parsed.netloc}"

    @model_validator(mode="after")
    def require_database_url_for_postgres(self) -> "Settings":
        if self.repo_backend == "postgres" and self.database_url is None:
            raise ValueError("DATABASE_URL is required when REPO_BACKEND=postgres")
        return self

    def require_database_url(self) -> str:
        """Return the runtime database URL; only valid when ``REPO_BACKEND=postgres``."""
        if self.database_url is None:
            raise RuntimeError("DATABASE_URL is not set (REPO_BACKEND=inmemory has no database)")
        return self.database_url.get_secret_value()

    @model_validator(mode="after")
    def warn_if_bearer_auth_enabled(self) -> "Settings":
        if self.allow_bearer_auth:
            _SECURITY_LOGGER.warning(
                "ALLOW_BEARER_AUTH=true is enabled; keep disabled outside automated tests"
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()  # type: ignore[call-arg]
