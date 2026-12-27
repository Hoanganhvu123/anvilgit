"""Typed configuration schema for the AWS S3 bundle."""

from __future__ import annotations

import os
from dataclasses import dataclass

ENV_PREFIX = "ANVILGIT_BUNDLE_AWS_S3_"


@dataclass(slots=True)
class AwsS3Config:
    """Validated runtime configuration for AWS S3."""

    endpoint: str = "https://s3.amazonaws.com"
    enabled: bool = True
    timeout_seconds: float = 15.0
    auth_scheme: str = "sigv4"
    credential_env: str = f"{ENV_PREFIX}CREDENTIAL"

    def validate(self) -> None:
        if not self.endpoint.strip():
            raise ValueError("aws_s3 endpoint must be non-empty")
        if self.timeout_seconds <= 0:
            raise ValueError("aws_s3 timeout_seconds must be positive")
        if self.auth_scheme != "sigv4":
            raise ValueError(f"Unsupported auth_scheme for aws_s3: {self.auth_scheme}")

    def redacted_dict(self) -> dict[str, object]:
        has_cred = bool(os.environ.get(self.credential_env, ""))
        return {
            "bundle": "aws_s3",
            "endpoint": self.endpoint,
            "enabled": self.enabled,
            "timeout_seconds": self.timeout_seconds,
            "auth_scheme": self.auth_scheme,
            "credential_configured": has_cred,
        }

    @classmethod
    def from_env(cls) -> AwsS3Config:
        endpoint = os.environ.get(f"{ENV_PREFIX}ENDPOINT", "https://s3.amazonaws.com").strip()
        raw_enabled = os.environ.get(f"{ENV_PREFIX}ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(f"{ENV_PREFIX}TIMEOUT", "15.0").strip()
        cfg = cls(
            endpoint=endpoint,
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=float(raw_timeout),
        )
        cfg.validate()
        return cfg
