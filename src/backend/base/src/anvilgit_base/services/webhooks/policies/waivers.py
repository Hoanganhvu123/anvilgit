"""webhooks.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksPoliciesWaivers:
    """Structured waivers record for the webhooks policies subsystem."""

    key: str = "webhooks.policies.waivers"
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


def build_webhooks_policies_waivers(**overrides: object) -> WebhooksPoliciesWaivers:
    """Build a WebhooksPoliciesWaivers instance with optional metadata overrides."""
    return WebhooksPoliciesWaivers(metadata=dict(overrides))
