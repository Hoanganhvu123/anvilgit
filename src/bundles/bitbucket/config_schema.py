"""Typed configuration schema for the Bitbucket bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_BITBUCKET_"


@dataclass(slots=True)
class BitbucketConfig:
    """Validated runtime configuration for Bitbucket."""

    endpoint: str = "https://api.bitbucket.org/2.0"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "oauth2_bearer"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("bitbucket endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("bitbucket timeout_seconds must be positive")
        if self.auth_scheme != "oauth2_bearer":
            raise ValueError(f"Unsupported auth_scheme for bitbucket: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "bitbucket",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> BitbucketConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "https://api.bitbucket.org/2.0").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
