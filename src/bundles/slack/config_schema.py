"""Typed configuration schema for the Slack bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_SLACK_"


@dataclass(slots=True)
class SlackConfig:
    """Validated runtime configuration for Slack."""

    endpoint: str = "https://slack.com/api"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "bot_oauth"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("slack endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("slack timeout_seconds must be positive")
        if self.auth_scheme != "bot_oauth":
            raise ValueError(f"Unsupported auth_scheme for slack: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "slack",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> SlackConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "https://slack.com/api").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
