"""webhooks.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksSchemasModels:
    """Structured models record for the webhooks schemas subsystem."""

    key: str = "webhooks.schemas.models"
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


def build_webhooks_schemas_models(**overrides: object) -> WebhooksSchemasModels:
    """Build a WebhooksSchemasModels instance with optional metadata overrides."""
    return WebhooksSchemasModels(metadata=dict(overrides))
