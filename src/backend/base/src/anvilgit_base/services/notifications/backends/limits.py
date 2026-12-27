"""notifications.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsBackendsLimits:
    """Structured limits record for the notifications backends subsystem."""

    key: str = "notifications.backends.limits"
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


def build_notifications_backends_limits(**overrides: object) -> NotificationsBackendsLimits:
    """Build a NotificationsBackendsLimits instance with optional metadata overrides."""
    return NotificationsBackendsLimits(metadata=dict(overrides))
