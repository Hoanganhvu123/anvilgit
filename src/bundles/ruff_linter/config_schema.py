"""Typed configuration schema for the Ruff Linter bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_RUFF_LINTER_"


@dataclass(slots=True)
class RuffLinterConfig:
    """Validated runtime configuration for Ruff Linter."""

    endpoint: str = "http://127.0.0.1:8930/api/v1"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "local_socket"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("ruff_linter endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("ruff_linter timeout_seconds must be positive")
        if self.auth_scheme != "local_socket":
            raise ValueError(f"Unsupported auth_scheme for ruff_linter: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "ruff_linter",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> RuffLinterConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "http://127.0.0.1:8930/api/v1").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
