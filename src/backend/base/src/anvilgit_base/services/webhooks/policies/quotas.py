"""webhooks.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksPoliciesQuotas:
    """Structured quotas record for the webhooks policies subsystem."""

    key: str = "webhooks.policies.quotas"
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


def build_webhooks_policies_quotas(**overrides: object) -> WebhooksPoliciesQuotas:
    """Build a WebhooksPoliciesQuotas instance with optional metadata overrides."""
    return WebhooksPoliciesQuotas(metadata=dict(overrides))
