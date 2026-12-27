"""Typed configuration schema for the Kubernetes Runner bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_K8S_RUNNER_"


@dataclass(slots=True)
class K8sRunnerConfig:
    """Validated runtime configuration for Kubernetes Runner."""

    endpoint: str = "https://kubernetes.default.svc"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "service_account"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("k8s_runner endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("k8s_runner timeout_seconds must be positive")
        if self.auth_scheme != "service_account":
            raise ValueError(f"Unsupported auth_scheme for k8s_runner: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "k8s_runner",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> K8sRunnerConfig:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "https://kubernetes.default.svc").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
