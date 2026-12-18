"""Settings read from AINEG_* environment variables (and an optional .env file).

See docs/infra/deployment.md for the list of variables.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import (
    AnyHttpUrl,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_TOKEN_LENGTH = 32
ACCESS_TOKEN_REMOVED = (
    "is removed: each agent now has its own token (docs/decisions/adr-012-accounts.md). "
    "Delete it from the environment and .env"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AINEG_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Removed by ADR-012. Declared only so that a value left in .env stops the start.
    access_token: SecretStr | None = None
    # Optional. Unset: /transcript is closed (404). See docs/decisions/adr-009-room-access.md.
    admin_token: SecretStr | None = None
    public_url: AnyHttpUrl

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    # Proxies whose X-Forwarded-For / -Proto uvicorn trusts: comma-separated IPs
    # or CIDR networks. Behind Docker the host proxy connects from the bridge
    # gateway, not 127.0.0.1 (issue #36; deploy/compose.yaml sets it).
    forwarded_allow_ips: str = "127.0.0.1"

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
    def _access_token_removed(cls, value: SecretStr | None) -> None:
        if value is not None:
            raise ValueError(ACCESS_TOKEN_REMOVED)
        return None

    @staticmethod
    def _token_strong_enough(value: SecretStr) -> SecretStr:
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
    def _admin_token_strong(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        return cls._token_strong_enough(value)

    @field_validator("forwarded_allow_ips")
    @classmethod
    def _proxy_addresses(cls, value: str) -> str:
        items = [item.strip() for item in value.split(",") if item.strip()]
        if not items:
            raise ValueError("must name at least one IP address or network")
        for item in items:
            if item == "*":
                raise ValueError("'*' trusts every client; name the proxy addresses")
            try:
                ipaddress.ip_network(item)
            except ValueError:
                raise ValueError(f"{item!r} is not an IP address or network") from None
        return ",".join(items)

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
