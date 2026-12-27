"""Typed provider runtime for the AnvilGit Datadog bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import DatadogConfig

BUNDLE_ID = "datadog"
CATEGORY = "obs"
PROTOCOLS: tuple[str, ...] = ("https", "otlp")
SUPPORTED_EVENTS: tuple[str, ...] = ("metric.anomaly", "monitor.alert")


class DatadogProvider:
    """Integration provider connecting AnvilGit with Datadog."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: DatadogConfig | None = None) -> None:
        self.config = config or DatadogConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "Datadog",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for datadog: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
