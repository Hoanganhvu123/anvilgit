"""webhooks.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksBackendsLimits:
    """Structured limits record for the webhooks backends subsystem."""

    key: str = "webhooks.backends.limits"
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


def build_webhooks_backends_limits(**overrides: object) -> WebhooksBackendsLimits:
    """Build a WebhooksBackendsLimits instance with optional metadata overrides."""
    return WebhooksBackendsLimits(metadata=dict(overrides))
