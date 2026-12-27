"""webhooks.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksHandlersErrors:
    """Structured errors record for the webhooks handlers subsystem."""

    key: str = "webhooks.handlers.errors"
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


def build_webhooks_handlers_errors(**overrides: object) -> WebhooksHandlersErrors:
    """Build a WebhooksHandlersErrors instance with optional metadata overrides."""
    return WebhooksHandlersErrors(metadata=dict(overrides))
