"""webhooks.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksHandlersQueries:
    """Structured queries record for the webhooks handlers subsystem."""

    key: str = "webhooks.handlers.queries"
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


def build_webhooks_handlers_queries(**overrides: object) -> WebhooksHandlersQueries:
    """Build a WebhooksHandlersQueries instance with optional metadata overrides."""
    return WebhooksHandlersQueries(metadata=dict(overrides))
