"""Configuration for the AnvilGit synchronous and asynchronous Python SDK."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

ROOT_PROBE_PATHS: frozenset[str] = frozenset({"/health", "/ready", "/metrics"})


@dataclass(slots=True)
class SDKConfig:
    """Connection, authentication, and retry configuration for AnvilGit APIs."""

    base_url: str = "http://127.0.0.1:8930"
    api_prefix: str = "/api/v1"
    bearer_token: str | None = None
    api_key: str | None = None
    timeout_seconds: float = 30.0
    max_retries: int = 3
    retry_backoff_seconds: float = 0.25
    user_agent: str = "anvilgit-sdk/1.0.0"
    default_headers: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        cleaned = self.base_url.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError(f"base_url must use http or https scheme: {self.base_url!r}")
        self.base_url = cleaned
        prefix = "/" + self.api_prefix.strip("/")
        self.api_prefix = "" if prefix == "/" else prefix
        self.timeout_seconds = max(0.5, float(self.timeout_seconds))
        self.max_retries = max(0, min(10, int(self.max_retries)))

    def full_url(self, path: str) -> str:
        """Resolve an API or root probe path against base_url."""
        raw = path.strip()
        if not raw.startswith("/"):
            raw = "/" + raw
        if raw in ROOT_PROBE_PATHS or raw.split("?", 1)[0].rstrip("/") in ROOT_PROBE_PATHS:
            return f"{self.base_url}{raw}"
        if raw.startswith(("/api/v1/", "/api/v2/", "/git/")) or raw in {"/api/v1", "/api/v2"}:
            return f"{self.base_url}{raw}"
        return f"{self.base_url}{self.api_prefix}{raw}"

    def build_headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """Construct request headers with optional bearer or API key authentication."""
        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": self.user_agent,
            **self.default_headers,
        }
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
        elif self.api_key:
            headers["X-API-Key"] = self.api_key
        if extra:
            headers.update(extra)
        return headers

    def redacted_summary(self) -> dict[str, object]:
        """Return safe diagnostics without exposing bearer tokens or API keys."""
        return {
            "base_url": self.base_url,
            "api_prefix": self.api_prefix,
            "has_bearer_token": bool(self.bearer_token),
            "has_api_key": bool(self.api_key),
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
        }

    @classmethod
    def from_env(cls) -> SDKConfig:
        """Build SDKConfig from ANVILGIT_* environment variables."""
        return cls(
            base_url=os.environ.get("ANVILGIT_BASE_URL", "http://127.0.0.1:8930"),
            api_prefix=os.environ.get("ANVILGIT_API_PREFIX", "/api/v1"),
            bearer_token=os.environ.get("ANVILGIT_TOKEN") or None,
            api_key=os.environ.get("ANVILGIT_API_KEY") or None,
            timeout_seconds=float(os.environ.get("ANVILGIT_TIMEOUT", "30.0")),
            max_retries=int(os.environ.get("ANVILGIT_MAX_RETRIES", "3")),
        )
