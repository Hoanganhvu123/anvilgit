"""notifications.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsSchemasModels:
    """Structured models record for the notifications schemas subsystem."""

    key: str = "notifications.schemas.models"
    layer: str = "integration"
    active: bool = True
    tags: tuple[str, ...] = ("digest_batch", "mention_route", "escalation")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_notifications_schemas_models(**overrides: object) -> NotificationsSchemasModels:
    """Build a NotificationsSchemasModels instance with optional metadata overrides."""
    return NotificationsSchemasModels(metadata=dict(overrides))
