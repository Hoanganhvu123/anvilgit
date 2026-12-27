"""Typed provider runtime for the AnvilGit PagerDuty bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import PagerdutyConfig

BUNDLE_ID = "pagerduty"
CATEGORY = "notify"
PROTOCOLS: tuple[str, ...] = ("https", "webhook")
SUPPORTED_EVENTS: tuple[str, ...] = ("incident.triggered", "incident.resolved")


class PagerdutyProvider:
    """Integration provider connecting AnvilGit with PagerDuty."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: PagerdutyConfig | None = None) -> None:
        self.config = config or PagerdutyConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "PagerDuty",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for pagerduty: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
