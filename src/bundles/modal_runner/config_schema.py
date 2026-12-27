"""Typed configuration schema for the Modal Runner bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_MODAL_RUNNER_"


@dataclass(slots=True)
class ModalRunnerConfig:
    """Validated runtime configuration for Modal Runner."""

    endpoint: str = "https://api.modal.com"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "bearer_jwt"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("modal_runner endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("modal_runner timeout_seconds must be positive")
        if self.auth_scheme != "bearer_jwt":
            raise ValueError(f"Unsupported auth_scheme for modal_runner: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "modal_runner",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> ModalRunnerConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "https://api.modal.com").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
