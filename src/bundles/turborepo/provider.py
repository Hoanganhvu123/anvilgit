"""Typed provider runtime for the AnvilGit Turborepo bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import TurborepoConfig

BUNDLE_ID = "turborepo"
CATEGORY = "build"
PROTOCOLS: tuple[str, ...] = ("https", "tar")
SUPPORTED_EVENTS: tuple[str, ...] = ("artifact.hit", "task.finished")


class TurborepoProvider:
    """Integration provider connecting AnvilGit with Turborepo."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: TurborepoConfig | None = None) -> None:
        self.config = config or TurborepoConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "Turborepo",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for turborepo: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
