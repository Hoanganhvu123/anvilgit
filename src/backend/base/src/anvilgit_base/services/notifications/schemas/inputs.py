"""notifications.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsSchemasInputs:
    """Structured inputs record for the notifications schemas subsystem."""

    key: str = "notifications.schemas.inputs"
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


def build_notifications_schemas_inputs(**overrides: object) -> NotificationsSchemasInputs:
    """Build a NotificationsSchemasInputs instance with optional metadata overrides."""
    return NotificationsSchemasInputs(metadata=dict(overrides))
