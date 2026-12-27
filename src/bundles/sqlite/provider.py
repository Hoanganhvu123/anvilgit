"""Typed provider runtime for the AnvilGit SQLite WAL bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import SqliteConfig

BUNDLE_ID = "sqlite"
CATEGORY = "data"
PROTOCOLS: tuple[str, ...] = ("sql", "local")
SUPPORTED_EVENTS: tuple[str, ...] = ("checkpoint.wal", "vacuum.done")


class SqliteProvider:
    """Integration provider connecting AnvilGit with SQLite WAL."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: SqliteConfig | None = None) -> None:
        self.config = config or SqliteConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "SQLite WAL",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for sqlite: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
