"""Typed configuration schema for the PostgreSQL bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_POSTGRES_"


@dataclass(slots=True)
class PostgresConfig:
    """Validated runtime configuration for PostgreSQL."""

    endpoint: str = "postgresql://127.0.0.1:5432/anvilgit"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "db_uri"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("postgres endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("postgres timeout_seconds must be positive")
        if self.auth_scheme != "db_uri":
            raise ValueError(f"Unsupported auth_scheme for postgres: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "postgres",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> PostgresConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "postgresql://127.0.0.1:5432/anvilgit").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
