"""notifications.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsBackendsHealth:
    """Structured health record for the notifications backends subsystem."""

    key: str = "notifications.backends.health"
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


def build_notifications_backends_health(**overrides: object) -> NotificationsBackendsHealth:
    """Build a NotificationsBackendsHealth instance with optional metadata overrides."""
    return NotificationsBackendsHealth(metadata=dict(overrides))
