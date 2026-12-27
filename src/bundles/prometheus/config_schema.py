"""Typed configuration schema for the Prometheus bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_PROMETHEUS_"


@dataclass(slots=True)
class PrometheusConfig:
    """Validated runtime configuration for Prometheus."""

    endpoint: str = "http://127.0.0.1:9090/api/v1"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "none_local"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("prometheus endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("prometheus timeout_seconds must be positive")
        if self.auth_scheme != "none_local":
            raise ValueError(f"Unsupported auth_scheme for prometheus: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "prometheus",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> PrometheusConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "http://127.0.0.1:9090/api/v1").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
