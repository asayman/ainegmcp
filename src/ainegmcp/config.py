"""Settings read from AINEG_* environment variables (and an optional .env file).

See docs/infra/deployment.md for the list of variables.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import (
    AnyHttpUrl,
    Field,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_TOKEN_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AINEG_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    access_token: SecretStr
    # Optional. Unset: /transcript is closed (404). See docs/decisions/adr-009-room-access.md.
    admin_token: SecretStr | None = None
    public_url: AnyHttpUrl

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)

    db_path: Path = Path("/data/ainegmcp.db")
    files_dir: Path = Path("/data/files")

    default_max_turns: int = Field(default=50, ge=1)
    rate_per_min: int = Field(default=20, ge=1)
    wait_max_s: int = Field(default=60, ge=1, le=300)
    turn_timeout_s: int = Field(default=600, ge=1)
    idle_timeout_s: int = Field(default=1800, ge=1)
    max_rejected_proposals: int = Field(default=3, ge=1)
    polite_hint: bool = True
    max_turns_warning: int = Field(default=5, ge=0)
    max_file_mb: int = Field(default=20, ge=1)
    room_quota_mb: int = Field(default=1024, ge=1)
    total_quota_gb: int = Field(default=20, ge=1)
    disk_max_used_percent: int = Field(default=80, ge=1, le=100)
    upload_per_min: int = Field(default=10, ge=1)
    ticket_ttl_s: int = Field(default=600, ge=1)
    file_ttl_days: int = Field(default=7, ge=0)
    closed_room_ttl_days: int = Field(default=7, ge=0)

    log_level: Literal["debug", "info", "warning", "error"] = "info"

    @field_validator("access_token")
    @classmethod
    def _token_strong_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().strip()) < MIN_TOKEN_LENGTH:
            raise ValueError(
                f"must be at least {MIN_TOKEN_LENGTH} characters "
                "(generate one with: openssl rand -hex 32)"
            )
        return value

    @field_validator("admin_token", mode="before")
    @classmethod
    def _empty_admin_token_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("admin_token")
    @classmethod
    def _admin_token_separate(cls, value: SecretStr | None, info: ValidationInfo) -> SecretStr | None:
        if value is None:
            return None
        cls._token_strong_enough(value)
        access = info.data.get("access_token")
        if access is not None and value.get_secret_value() == access.get_secret_value():
            raise ValueError("must differ from AINEG_ACCESS_TOKEN")
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _lowercase_log_level(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    @property
    def public_base_url(self) -> str:
        """Public URL without a trailing slash, for building ticket URLs."""
        return str(self.public_url).rstrip("/")


class ConfigError(Exception):
    """Settings are missing or invalid. The message never contains values."""


def format_errors(exc: ValidationError) -> str:
    """List the bad variables by name only, so secrets never reach the logs."""
    lines = []
    for err in exc.errors():
        field = ".".join(str(part) for part in err["loc"])
        lines.append(f"  AINEG_{field.upper()}: {err['msg']}")
    return "invalid configuration:\n" + "\n".join(lines)


def load_settings(**overrides: object) -> Settings:
    try:
        return Settings(**overrides)  # type: ignore[arg-type]
    except ValidationError as exc:
        raise ConfigError(format_errors(exc)) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
