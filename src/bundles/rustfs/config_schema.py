"""Typed configuration schema for the RustFS bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_RUSTFS_"


@dataclass(slots=True)
class RustfsConfig:
    """Validated runtime configuration for RustFS."""

    endpoint: str = "http://127.0.0.1:9000"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "sigv4"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("rustfs endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("rustfs timeout_seconds must be positive")
        if self.auth_scheme != "sigv4":
            raise ValueError(f"Unsupported auth_scheme for rustfs: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "rustfs",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> RustfsConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "http://127.0.0.1:9000").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
