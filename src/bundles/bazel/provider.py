"""Typed provider runtime for the AnvilGit Bazel Remote bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import BazelConfig

BUNDLE_ID = "bazel"
CATEGORY = "build"
PROTOCOLS: tuple[str, ...] = ("grpc", "https")
SUPPORTED_EVENTS: tuple[str, ...] = ("action.cached", "target.built")


class BazelProvider:
    """Integration provider connecting AnvilGit with Bazel Remote."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: BazelConfig | None = None) -> None:
        self.config = config or BazelConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "Bazel Remote",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for bazel: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
