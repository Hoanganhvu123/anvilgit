"""Typed configuration schema for the Claude Code bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_CLAUDE_CODE_"


@dataclass(slots=True)
class ClaudeCodeConfig:
    """Validated runtime configuration for Claude Code."""

    endpoint: str = "https://api.anthropic.com/v1"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "api_key_header"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("claude_code endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("claude_code timeout_seconds must be positive")
        if self.auth_scheme != "api_key_header":
            raise ValueError(f"Unsupported auth_scheme for claude_code: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "claude_code",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> ClaudeCodeConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "https://api.anthropic.com/v1").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
