"""Typed configuration schema for the PyPI Registry bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_PYPI_REGISTRY_"


@dataclass(slots=True)
class PypiRegistryConfig:
    """Validated runtime configuration for PyPI Registry."""

    endpoint: str = "https://upload.pypi.org/legacy"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "api_token"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("pypi_registry endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("pypi_registry timeout_seconds must be positive")
        if self.auth_scheme != "api_token":
            raise ValueError(f"Unsupported auth_scheme for pypi_registry: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "pypi_registry",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> PypiRegistryConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "https://upload.pypi.org/legacy").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
