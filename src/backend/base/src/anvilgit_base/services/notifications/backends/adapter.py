"""notifications.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsBackendsAdapter:
    """Structured adapter record for the notifications backends subsystem."""

    key: str = "notifications.backends.adapter"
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


def build_notifications_backends_adapter(**overrides: object) -> NotificationsBackendsAdapter:
    """Build a NotificationsBackendsAdapter instance with optional metadata overrides."""
    return NotificationsBackendsAdapter(metadata=dict(overrides))
