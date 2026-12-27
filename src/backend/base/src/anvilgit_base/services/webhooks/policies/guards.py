"""webhooks.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksPoliciesGuards:
    """Structured guards record for the webhooks policies subsystem."""

    key: str = "webhooks.policies.guards"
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


def build_webhooks_policies_guards(**overrides: object) -> WebhooksPoliciesGuards:
    """Build a WebhooksPoliciesGuards instance with optional metadata overrides."""
    return WebhooksPoliciesGuards(metadata=dict(overrides))
