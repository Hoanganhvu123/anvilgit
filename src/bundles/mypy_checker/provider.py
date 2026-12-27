"""Typed provider runtime for the AnvilGit mypy Checker bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import MypyCheckerConfig

BUNDLE_ID = "mypy_checker"
CATEGORY = "quality"
PROTOCOLS: tuple[str, ...] = ("local", "json")
SUPPORTED_EVENTS: tuple[str, ...] = ("types.clean", "types.failed")


class MypyCheckerProvider:
    """Integration provider connecting AnvilGit with mypy Checker."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: MypyCheckerConfig | None = None) -> None:
        self.config = config or MypyCheckerConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "mypy Checker",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for mypy_checker: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
