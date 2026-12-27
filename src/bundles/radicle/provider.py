"""Typed provider runtime for the AnvilGit Radicle bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import RadicleConfig

BUNDLE_ID = "radicle"
CATEGORY = "vcs"
PROTOCOLS: tuple[str, ...] = ("git", "p2p")
SUPPORTED_EVENTS: tuple[str, ...] = ("cob.updated", "ref.replicated")


class RadicleProvider:
    """Integration provider connecting AnvilGit with Radicle."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: RadicleConfig | None = None) -> None:
        self.config = config or RadicleConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "Radicle",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for radicle: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
