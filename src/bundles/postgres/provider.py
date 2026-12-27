"""Typed provider runtime for the AnvilGit PostgreSQL bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import PostgresConfig

BUNDLE_ID = "postgres"
CATEGORY = "data"
PROTOCOLS: tuple[str, ...] = ("sql", "tcp")
SUPPORTED_EVENTS: tuple[str, ...] = ("migration.applied", "pool.saturated")


class PostgresProvider:
    """Integration provider connecting AnvilGit with PostgreSQL."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: PostgresConfig | None = None) -> None:
        self.config = config or PostgresConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "PostgreSQL",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for postgres: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
