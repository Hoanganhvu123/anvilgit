"""webhooks.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksBackendsRegistry:
    """Structured registry record for the webhooks backends subsystem."""

    key: str = "webhooks.backends.registry"
    layer: str = "integration"
    active: bool = True
    tags: tuple[str, ...] = ("hmac_sha256", "ssrf_guard", "backoff_jitter")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_webhooks_backends_registry(**overrides: object) -> WebhooksBackendsRegistry:
    """Build a WebhooksBackendsRegistry instance with optional metadata overrides."""
    return WebhooksBackendsRegistry(metadata=dict(overrides))
