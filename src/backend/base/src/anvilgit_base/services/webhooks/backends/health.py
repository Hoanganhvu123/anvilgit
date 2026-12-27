"""webhooks.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksBackendsHealth:
    """Structured health record for the webhooks backends subsystem."""

    key: str = "webhooks.backends.health"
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


def build_webhooks_backends_health(**overrides: object) -> WebhooksBackendsHealth:
    """Build a WebhooksBackendsHealth instance with optional metadata overrides."""
    return WebhooksBackendsHealth(metadata=dict(overrides))
