"""Typed configuration schema for the PagerDuty bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_PAGERDUTY_"


@dataclass(slots=True)
class PagerdutyConfig:
    """Validated runtime configuration for PagerDuty."""

    endpoint: str = "https://events.pagerduty.com/v2"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "routing_key"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("pagerduty endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("pagerduty timeout_seconds must be positive")
        if self.auth_scheme != "routing_key":
            raise ValueError(f"Unsupported auth_scheme for pagerduty: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "pagerduty",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> PagerdutyConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "https://events.pagerduty.com/v2").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
