"""webhooks.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksSchemasOutputs:
    """Structured outputs record for the webhooks schemas subsystem."""

    key: str = "webhooks.schemas.outputs"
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


def build_webhooks_schemas_outputs(**overrides: object) -> WebhooksSchemasOutputs:
    """Build a WebhooksSchemasOutputs instance with optional metadata overrides."""
    return WebhooksSchemasOutputs(metadata=dict(overrides))
